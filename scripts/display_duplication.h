#pragma once
// Called only by the separately consented, read-only monitor host. This path
// never accepts a window crop and never expands it to a monitor or desktop.
#include "display_surface.h"
#include "display_pointer.h"
#include <memory>
#include <mutex>
#pragma comment(lib,"dxgi.lib")

namespace skyuse::display {
struct Source {
    HMONITOR monitor{};
    HANDLE stop{};
    RECT rect{};
    FrameSize size{};
    unsigned quarters=0;
    unsigned token=0;
    com_ptr<IDXGIFactory1> factory;
    com_ptr<IDXGIOutput1> output;
    com_ptr<IDXGIOutputDuplication> copy;
    com_ptr<ID3D11Device> device;
    Surface surface;
    DisplayPointer pointer;

    void guard() const {
        if(!stop || WaitForSingleObject(stop,0)!=WAIT_TIMEOUT)checked(E_ABORT);
        checkDesktop();
        if(!factory || !factory->IsCurrent())checked(DXGI_ERROR_ACCESS_LOST);
        DXGI_OUTPUT_DESC d{};
        checked(output->GetDesc(&d));
        if(!matches(d,monitor,rect) || unsigned(d.Rotation)!=quarters+1)
            checked(DXGI_ERROR_ACCESS_LOST);
        if(device)checked(device->GetDeviceRemovedReason());
    }

    bool open(HMONITOR handle,HANDLE halt,RECT box) {
        valid(handle && halt && WaitForSingleObject(halt,0)==WAIT_TIMEOUT);
        auto width=std::int64_t(box.right)-box.left;
        auto height=std::int64_t(box.bottom)-box.top;
        valid(width>=8 && width<=16384 && height>=8 && height<=16384 && width*height<=36000000);
        size={unsigned(width),unsigned(height)};
        monitor=handle;rect=box;stop=halt;
        checkDesktop();
        checked(CreateDXGIFactory1(__uuidof(IDXGIFactory1),factory.put_void()));
        com_ptr<IDXGIAdapter1> adapter;
        for(unsigned a=0;;++a) {
            com_ptr<IDXGIAdapter1> candidate;
            HRESULT hr=factory->EnumAdapters1(a,candidate.put());
            if(hr==DXGI_ERROR_NOT_FOUND)break;
            checked(hr);
            for(unsigned n=0;;++n) {
                com_ptr<IDXGIOutput> out;
                hr=candidate->EnumOutputs(n,out.put());
                if(hr==DXGI_ERROR_NOT_FOUND)break;
                checked(hr);
                DXGI_OUTPUT_DESC desc{};
                checked(out->GetDesc(&desc));
                if(!matches(desc,monitor,rect))continue;
                valid(!output && desc.Rotation>=DXGI_MODE_ROTATION_IDENTITY
                      && desc.Rotation<=DXGI_MODE_ROTATION_ROTATE270);
                quarters=unsigned(desc.Rotation)-1;
                adapter=candidate;
                checked(out->QueryInterface(__uuidof(IDXGIOutput1),output.put_void()));
            }
        }
        if(!output || !adapter)checked(DXGI_ERROR_NOT_FOUND);
        guard();
        com_ptr<ID3D11DeviceContext> context;
        D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0;
        HRESULT hr=D3D11CreateDevice(adapter.get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,
                    D3D11_CREATE_DEVICE_BGRA_SUPPORT,&level,1,D3D11_SDK_VERSION,
                    device.put(),nullptr,context.put());
        if(hr==DXGI_ERROR_UNSUPPORTED)return false;
        checked(hr);
        surface.open(device,context);
        guard();
        hr=output->DuplicateOutput(device.get(),copy.put());
        // A missing feature is different from denied access, a busy display,
        // a session switch, lost device or protected content.
        if(hr==DXGI_ERROR_UNSUPPORTED)return false;
        checked(hr);
        DXGI_OUTDUPL_DESC description{};
        copy->GetDesc(&description);
        valid(unsigned(description.Rotation)==quarters+1 &&
              description.ModeDesc.Format==DXGI_FORMAT_B8G8R8A8_UNORM);
        guard();
        return true;
    }

    void read(FrameSize requested,void* pixels,unsigned capacity,bool overview) {
        valid(pixels && requested.bytes()==capacity &&
              requested.width<=size.width && requested.height<=size.height);
        guard();
        bool changed=acquire(*copy.get(),surface.available(),[&](com_ptr<IDXGIResource> const& resource,
                                                                   DXGI_OUTDUPL_FRAME_INFO const& info){
            pointer.update(*copy.get(),info);
            // Mouse-only frames have no new desktop pixels to copy.
            if(surface.available() && !info.LastPresentTime.QuadPart && info.LastMouseUpdateTime.QuadPart)return;
            com_ptr<ID3D11Texture2D> texture;
            checked(resource->QueryInterface(__uuidof(ID3D11Texture2D),texture.put_void()));
            surface.copy(texture.get(),size,quarters);
        });
        if(!changed && !surface.available())checked(DXGI_ERROR_WAIT_TIMEOUT);
        guard();
        surface.read(requested,quarters,pixels,capacity);
        if(overview)pointer.blend(size,requested,pixels,capacity);
        guard();
    }
};

inline std::mutex slot;
inline std::unique_ptr<Source> selection;
inline unsigned serial=0;
} // namespace skyuse::display

extern "C" __declspec(dllexport) int __stdcall sky_display_open(
        HMONITOR monitor,HANDLE stop,const RECT* rect,unsigned* token) noexcept {
    namespace ds=skyuse::display;
    try {
        ds::valid(rect && token);
        *token=0;
        std::lock_guard lock(ds::slot);
        if(ds::selection || ds::serial==UINT_MAX)ds::checked(HRESULT_FROM_WIN32(ERROR_BUSY));
        auto next=std::make_unique<ds::Source>();
        if(!next->open(monitor,stop,*rect))return 0;
        next->token=++ds::serial;
        *token=next->token;
        ds::selection=std::move(next);
        return 1;
    } catch(winrt::hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}

static int readSelectedOutput(unsigned token,unsigned width,unsigned height,void* data,
                              unsigned capacity,bool overview) noexcept {
    namespace ds=skyuse::display;
    try {
        std::lock_guard lock(ds::slot);
        ds::valid(token && ds::selection && ds::selection->token==token);
        ds::FrameSize requested{width,height};
        ds::valid(data && requested.bytes()==capacity);
        try {
            ds::selection->read(requested,data,capacity,overview);
        } catch(...) {
            SecureZeroMemory(data,capacity);
            ds::selection.reset();
            throw;
        }
        return 1;
    } catch(winrt::hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}

extern "C" __declspec(dllexport) int __stdcall sky_display_read(
        unsigned token,unsigned width,unsigned height,void* data,unsigned capacity) noexcept {
    return readSelectedOutput(token,width,height,data,capacity,false);
}

extern "C" __declspec(dllexport) int __stdcall sky_display_overview(
        unsigned token,unsigned width,unsigned height,void* data,unsigned capacity) noexcept {
    return readSelectedOutput(token,width,height,data,capacity,true);
}

extern "C" __declspec(dllexport) void __stdcall sky_display_close(unsigned token) noexcept {
    namespace ds=skyuse::display;
    std::lock_guard lock(ds::slot);
    if(ds::selection && ds::selection->token==token)ds::selection.reset();
}
