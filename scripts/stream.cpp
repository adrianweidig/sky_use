// Skydive Local. Windows 11 / ARM64, C++20. One window, one consumer, latest frame wins.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <wtsapi32.h>
#include <dwmapi.h>
#include <d3d11.h>
#include <downscale.h>
#include <layout_scale.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <uiautomation.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <winrt/Windows.Graphics.Imaging.h>
#include <winrt/Windows.Storage.Streams.h>
#include <winrt/Windows.Security.Cryptography.h>
#include <winrt/Windows.Security.Authorization.AppCapabilityAccess.h>
#include <winrt/Windows.Media.Ocr.h>
#include <winrt/Windows.Data.Json.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <future>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include <memory>
#include <utility>
#include "input_logic.h"
#include "graphics_device.h"
#include "cursor_bridge.h"
#include "edge_compute.h"
#include "npu_probe.h"
#include "layout_boxes.h"
#include "layout_route.h"
#include "motion_grid.h"
#include "video_surface.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"wtsapi32.lib")
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"dwmapi.lib")
#pragma comment(lib,"user32.lib")
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"oleaut32.lib")
#pragma comment(lib,"advapi32.lib")

using namespace winrt;
namespace cap = winrt::Windows::Graphics::Capture;
namespace dx = winrt::Windows::Graphics::DirectX;
namespace img = winrt::Windows::Graphics::Imaging;
namespace streams = winrt::Windows::Storage::Streams;
namespace ocr = winrt::Windows::Media::Ocr;
namespace crypto = winrt::Windows::Security::Cryptography;
using namespace winrt::Windows::Data::Json;
using namespace std::chrono;
using namespace std::chrono_literals;
using std::wstring;
using std::vector;
using IO = JsonObject;
using Arr = JsonArray;
auto val(double v) { return JsonValue::CreateNumberValue(v); }
auto str(std::wstring_view v) { return JsonValue::CreateStringValue(hstring(v)); }
auto flag(bool v) { return JsonValue::CreateBooleanValue(v); }
void require(bool ok, wchar_t const* why) { if (!ok) throw hresult_error(E_FAIL, why); }
double now() {
    // Keep input receipts in the same time base as WGC SystemRelativeTime.
    static const double scale=[]{
        LARGE_INTEGER frequency{};
        QueryPerformanceFrequency(&frequency);
        return 1000.0/double(frequency.QuadPart);
    }();
    LARGE_INTEGER tick{}; QueryPerformanceCounter(&tick);
    return double(tick.QuadPart)*scale;
}
int num(IO const& p, wchar_t const* key, int fallback = 0) { return int(p.GetNamedNumber(key, fallback)); }
struct Box { int x,y,w,h; int cx() const{return x+w/2;} int cy() const{return y+h/2;}
    bool contains(int px,int py) const {return px>=x && px<x+w && py>=y && py<y+h;}
    Arr array() const {Arr a; for (int v:{x,y,w,h}) a.Append(val(v)); return a;}
};
Box bounds(HWND win) {
    RECT r{};
    check_hresult(DwmGetWindowAttribute(win, DWMWA_EXTENDED_FRAME_BOUNDS, &r, sizeof r));
    return {r.left,r.top,r.right-r.left,r.bottom-r.top};
}
DWORD owner(HWND win){ DWORD pid=0; GetWindowThreadProcessId(win,&pid); return pid; }
// Request borderless WGC only through Windows' normal consent mechanism.
// The application indicator must already be visible before using the grant.
wstring borderPermission(){
    static wstring result=[]()->wstring{
        using Access=winrt::Windows::Security::Authorization::AppCapabilityAccess::AppCapabilityAccessStatus;
        try{
            auto status=cap::GraphicsCaptureAccess::RequestAccessAsync(cap::GraphicsCaptureAccessKind::Borderless).get();
            if(status==Access::Allowed)return L"allowed";
            if(status==Access::DeniedByUser)return L"denied_by_user";
            if(status==Access::DeniedBySystem)return L"denied_by_system";
            return L"unavailable";
        }catch(hresult_error const& ex){
            return L"unavailable_"+std::to_wstring(int(ex.code()));
        }
    }();
    return result;
}
std::atomic<bool> cancelled=false;
bool key(int code);
enum class Desktop { Ready, Locked, Unavailable };
bool activeDesktop(){
    // WTS can still say "active" while another desktop owns input, e.g. UAC.
    // Read names only. Do not switch desktops or request write access.
    auto active=OpenInputDesktop(0,FALSE,DESKTOP_READOBJECTS);
    if(!active)return false;
    auto own=GetThreadDesktop(GetCurrentThreadId());
    wchar_t a[256]{},b[256]{}; DWORD size{};
    bool same=own && GetUserObjectInformationW(active,UOI_NAME,a,sizeof(a),&size) &&
        GetUserObjectInformationW(own,UOI_NAME,b,sizeof(b),&size) && *a && _wcsicmp(a,b)==0;
    CloseDesktop(active);
    return same;
}
Desktop desktopState(){
    LPWSTR raw=nullptr; DWORD bytes=0;
    if(!WTSQuerySessionInformationW(WTS_CURRENT_SERVER_HANDLE,WTS_CURRENT_SESSION,WTSSessionInfoEx,&raw,&bytes))
        return Desktop::Unavailable;
    auto info=reinterpret_cast<WTSINFOEXW const*>(raw);
    auto state=Desktop::Unavailable;
    if(bytes>=sizeof(WTSINFOEXW) && info->Level==1){
        auto& current=info->Data.WTSInfoExLevel1;
        if(current.SessionFlags==WTS_SESSIONSTATE_LOCK)state=Desktop::Locked;
        else if(current.SessionState==WTSActive && current.SessionFlags==WTS_SESSIONSTATE_UNLOCK && activeDesktop())
            state=Desktop::Ready;
    }
    WTSFreeMemory(raw);
    return state;
}
void checkDesktop(){
    auto state=desktopState();
    require(state!=Desktop::Locked,L"Windows ist gesperrt. Keine Eingabe. Nach dem Entsperren eine Sitzung starten.");
    require(state==Desktop::Ready,L"Kein aktiver Windows-Desktop. Lokale Anmeldung prüfen.");
}
bool integrity(HANDLE process,DWORD& level){
    HANDLE token{};
    if(!OpenProcessToken(process,TOKEN_QUERY,&token))return false;
    alignas(TOKEN_MANDATORY_LABEL) unsigned char storage[sizeof(TOKEN_MANDATORY_LABEL)+SECURITY_MAX_SID_SIZE]{};
    DWORD size{};
    auto ok=GetTokenInformation(token,TokenIntegrityLevel,storage,sizeof(storage),&size);
    CloseHandle(token);
    if(!ok)return false;
    auto sid=reinterpret_cast<TOKEN_MANDATORY_LABEL*>(storage)->Label.Sid;
    if(!IsValidSid(sid))return false;
    auto count=*GetSidSubAuthorityCount(sid);
    if(!count)return false;
    level=*GetSidSubAuthority(sid,count-1);
    return true;
}
void checkInputAccess(DWORD pid){
    DWORD session{},other{},own{},target{};
    require(pid && ProcessIdToSessionId(GetCurrentProcessId(),&session) &&
        ProcessIdToSessionId(pid,&other) && other==session,L"Das Ziel gehört nicht zur aktiven Windows-Sitzung.");
    HANDLE process=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid);
    bool known=process && integrity(GetCurrentProcess(),own) && integrity(process,target);
    if(process)CloseHandle(process);
    require(known,L"Windows-Berechtigungen des Ziels nicht prüfbar. Keine Eingabe.");
    require(skyuse_input::sameAccess(own,target,session,other),
        L"Das Ziel läuft mit höheren Rechten. Öffne es ohne Administratorrechte. Keine Eingabe.");
}
struct DisplayBinding {
    HMONITOR display{};
    RECT rect{};
    UINT dpi{};
    void bind(HWND window){
        display=MonitorFromWindow(window,MONITOR_DEFAULTTONULL);
        dpi=GetDpiForWindow(window);
        MONITORINFO info{sizeof(MONITORINFO)};
        require(display && dpi && GetMonitorInfoW(display,&info),L"Fenster liegt außerhalb des aktiven Bildschirms.");
        rect=info.rcMonitor;
    }
    bool current(HWND window) const {
        MONITORINFO info{sizeof(MONITORINFO)};
        return display && display==MonitorFromWindow(window,MONITOR_DEFAULTTONULL) &&
            dpi==GetDpiForWindow(window) && GetMonitorInfoW(display,&info) && EqualRect(&rect,&info.rcMonitor);
    }
    static bool visible(POINT point){
        auto screen=MonitorFromPoint(point,MONITOR_DEFAULTTONULL);
        MONITORINFO info{sizeof(MONITORINFO)};
        if(!screen || !GetMonitorInfoW(screen,&info))return false;
        auto r=info.rcMonitor;
        return skyuse_input::onScreen(r.left,r.top,r.right-r.left,r.bottom-r.top,point.x,point.y);
    }
};
struct Image {
    Box b{};
    unsigned long long seq=0;
    double timestamp=0;
    vector<uint8_t> pixels;
    uint8_t const* at(int x,int y) const {return pixels.data()+((y-b.y)*b.w+(x-b.x))*4;}
};
#include "video_state.h"
struct Feed : std::enable_shared_from_this<Feed> {
    HWND win{};
    DWORD pid{};
    Box area{};
    DisplayBinding monitor;
    skyuse_input::FrameClock evidence;
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    com_ptr<ID3D11Texture2D> staging;
    dx::Direct3D11::IDirect3DDevice direct{nullptr};
    cap::GraphicsCaptureItem item{nullptr};
    cap::GraphicsCaptureSession session{nullptr};
    cap::Direct3D11CaptureFramePool pool{nullptr};
    cap::Direct3D11CaptureFrame latest{nullptr};
    event_token frame_token{}, closed_token{};
    std::mutex lock,gpu;
    skyuse::video::Processor videoProcessor;
    skyuse::MotionGrid motionGrid;
    std::mutex codecLock;
    std::unique_ptr<VideoChannel> channel;
    unsigned channelIndex=0;
    com_ptr<ID3D11ComputeShader> scaler,layoutScaler;
    skyuse::edges::LayoutRoute layoutRoute;
    com_ptr<ID3D11SamplerState> sampler;
    struct Output {
        com_ptr<ID3D11Buffer> scaled,cpu;
        com_ptr<ID3D11UnorderedAccessView> dest;
        unsigned count=0;
    } motionOutput,regionOutput;
    com_ptr<ID3D11Buffer> layout;
    com_ptr<ID3D11Texture2D> readable;
    unsigned generation=0;
    wchar_t const* activation=L"none";
    bool warp=false;
    wstring border=L"system";
    std::condition_variable cv;
    unsigned long long seq=0;
    double start=0, stamp=0, first=0;
    std::atomic<bool> ended=false;
    Image pinned;
    IO inputReceipt(){
        std::lock_guard lk(lock);
        evidence.after(now());
        IO r;r.Insert(L"input_frame",val(double(seq)));return r;
    }
    void finish(){ended=true; cv.notify_all();}
    void received(cap::Direct3D11CaptureFramePool const& sender) noexcept {
        try {
            std::lock_guard lk(lock);
            if(ended) return;
            auto f=sender.TryGetNextFrame();
            if(!f) return;
            auto size=f.ContentSize();
            if(size.Width!=area.w || size.Height!=area.h){finish();return;}
            const auto presentation=double(f.SystemRelativeTime().count())/10000.0;
            if(!evidence.acceptPresentation(presentation,now())){f.Close();return;}
            const auto captured=evidence.latest;
            if(latest) latest.Close();
            latest=std::move(f);
            stamp=captured; if(!seq) first=stamp;
            ++seq; cv.notify_all();
        } catch(...){finish();}
    }
    void open(IO const& p){
        checkDesktop();
        win=HWND(uintptr_t(p.GetNamedNumber(L"hwnd"))); pid=DWORD(p.GetNamedNumber(L"pid"));
        require(pid && owner(win)==pid && IsWindowVisible(win) && !IsIconic(win) &&
            GetAncestor(win,GA_ROOT)==win,L"Fenster nicht verfügbar oder minimiert.");
        if(p.GetNamedBoolean(L"activate",false))checkInputAccess(pid);
        if(p.GetNamedBoolean(L"activate",false) && GetForegroundWindow()!=win) {
            HWND original=GetForegroundWindow();
            require(!key(VK_ESCAPE),L"Fensterwechsel angehalten.");
            activation=L"windows";
            if(!SetForegroundWindow(win) && GetForegroundWindow()!=win){
                com_ptr<IUIAutomation> automation;
                com_ptr<IUIAutomationElement> target;
                if(SUCCEEDED(CoCreateInstance(__uuidof(CUIAutomation8),nullptr,CLSCTX_INPROC_SERVER,
                    __uuidof(IUIAutomation),automation.put_void()))){
                    if(auto u2=automation.try_as<IUIAutomation2>()){u2->put_ConnectionTimeout(500);u2->put_TransactionTimeout(500);}
                    if(SUCCEEDED(automation->ElementFromHandle(win,target.put())) && target &&
                        GetForegroundWindow()==original && owner(win)==pid && !cancelled && !key(VK_ESCAPE)){
                        activation=L"uia";target->SetFocus();
                    }
                }
            }
            for(int i=0;i<20 && GetForegroundWindow()!=win;++i) Sleep(6);
            require(GetForegroundWindow()==win && owner(win)==pid,L"Fenster nicht sicher aktivierbar. Keine Eingabe. Ziel in den Vordergrund holen.");
        }
        require(cap::GraphicsCaptureSession::IsSupported(),L"Windows Graphics Capture nicht verfügbar.");
        check_hresult(skyuse::choose_driver([&](auto driver){
            return skyuse::create_device(driver,device,context);
        },warp));
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(device.as<IDXGIDevice>().get(),
            reinterpret_cast<::IInspectable**>(put_abi(direct))));
        auto factory=get_activation_factory<cap::GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
        check_hresult(factory->CreateForWindow(win,guid_of<cap::IGraphicsCaptureItem>(),put_abi(item)));
        area=bounds(win);
        monitor.bind(win);
        auto size=item.Size();
        require(area.w==size.Width && area.h==size.Height && area.w>4 && area.h>4 &&
            int64_t(area.w)*area.h<=36000000,L"Fenstergröße und Livebild stimmen nicht überein.");
        pool=cap::Direct3D11CaptureFramePool::CreateFreeThreaded(direct,
            dx::DirectXPixelFormat::B8G8R8A8UIntNormalized,3,size);
        auto self=weak_from_this();
        closed_token=item.Closed([self](auto&&,auto&&){if(auto s=self.lock()) s->finish();});
        frame_token=pool.FrameArrived([self](auto&& p,auto&&){if(auto s=self.lock()) s->received(p);});
        session=pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled(false);
        if(p.GetNamedBoolean(L"indicator",false)){
            border=borderPermission();
            if(border==L"allowed"){
                try{
                    session.IsBorderRequired(false);
                    border=session.IsBorderRequired()?L"system":L"off";
                }catch(...){border=L"system";}
            }
        }
        start=now(); session.StartCapture();
        wait(0,3000);
    }
    void close() noexcept {
        finish();
        try {
            if(pool && frame_token.value) pool.FrameArrived(frame_token);
            if(item && closed_token.value) item.Closed(closed_token);
            { std::lock_guard lk(lock); if(latest){latest.Close();latest=nullptr;} }
            if(session) session.Close();
            if(pool) pool.Close();
            {std::lock_guard lk(codecLock);channel.reset();}
        }catch(...){}
    }
    void check() const {
        require(!ended && owner(win)==pid && IsWindowVisible(win) && !IsIconic(win),
            L"Stream beendet, Fenster verändert oder minimiert.");
        auto r=bounds(win);
        require(area.x==r.x && area.y==r.y && area.w==r.w && area.h==r.h,
            L"Fenster verschoben oder skaliert. Sitzung neu starten.");
        require(monitor.current(win),L"Monitor oder DPI-Skalierung geändert. Fenster und Ausschnitt neu wählen.");
    }
    void initScaler(){
        check_hresult(device->CreateComputeShader(scaled_shader,sizeof(scaled_shader),nullptr,scaler.put()));
        D3D11_SAMPLER_DESC settings{};
        settings.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        settings.AddressU=settings.AddressV=settings.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        settings.MaxLOD=D3D11_FLOAT32_MAX;settings.ComparisonFunc=D3D11_COMPARISON_NEVER;
        check_hresult(device->CreateSamplerState(&settings,sampler.put()));
        D3D11_BUFFER_DESC b{};b.ByteWidth=32;b.Usage=D3D11_USAGE_DEFAULT;
        b.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        check_hresult(device->CreateBuffer(&b,nullptr,layout.put()));
    }
    void sizeOutput(Output& out, unsigned count){
        if(out.count==count)return;
        Output next;
        D3D11_BUFFER_DESC b{};b.ByteWidth=count*4;b.Usage=D3D11_USAGE_DEFAULT;
        b.BindFlags=D3D11_BIND_UNORDERED_ACCESS;b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
        b.StructureByteStride=4;
        check_hresult(device->CreateBuffer(&b,nullptr,next.scaled.put()));
        D3D11_UNORDERED_ACCESS_VIEW_DESC view{};
        view.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;view.Buffer.NumElements=count;
        check_hresult(device->CreateUnorderedAccessView(next.scaled.get(),&view,next.dest.put()));
        b.Usage=D3D11_USAGE_STAGING;b.BindFlags=0;b.MiscFlags=0;b.StructureByteStride=0;
        b.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        check_hresult(device->CreateBuffer(&b,nullptr,next.cpu.put()));
        next.count=count;
        out=std::move(next);
    }
    unsigned scaleFrame(unsigned last,void* pixels,Box const* roi=nullptr,
                        unsigned w=320,unsigned h=192,double* timestamp=nullptr,unsigned* grid=nullptr,
                        BYTE* edgeMask=nullptr,unsigned* path=nullptr){
        std::lock_guard gl(gpu);
        if(edgeMask && (!path || !pixels || !roi || grid || w*h>skyuse::edges::limit))
            check_hresult(E_INVALIDARG);
        if(!scaler)initScaler();
        Output& out=roi?regionOutput:motionOutput;
        sizeOutput(out,w*h);
        Box b=roi?*roi:Box{0,0,area.w,area.h};
        bool fused=edgeMask && layoutRoute.choose(b.w,b.h,w,h,warp);
        if(fused && !layoutScaler){
            auto hr=device->CreateComputeShader(layout_shader,sizeof(layout_shader),nullptr,layoutScaler.put());
            if(hr==E_INVALIDARG || hr==E_NOTIMPL || hr==DXGI_ERROR_UNSUPPORTED){
                layoutRoute.disable();
                fused=false;
            }else check_hresult(hr);
        }
        struct Layout {float x,y,rw,rh;unsigned w,h,bgra,reserved;};
        Layout args{float(b.x),float(b.y),float(b.w),float(b.h),w,h,roi?1u:0u,0};
        context->UpdateSubresource(layout.get(),0,nullptr,&args,0,0);
        auto params=layout.get();
        context->CSSetConstantBuffers(0,1,&params);
        const auto started=edgeMask?now():0.;
        unsigned id;
        {
            std::lock_guard lk(lock);
            if(ended || !latest || seq<=last)return 0;
            auto access=latest.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
            com_ptr<ID3D11Texture2D> tex;
            check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),tex.put_void()));
            D3D11_TEXTURE2D_DESC desc{};
            tex->GetDesc(&desc);
            if(!(desc.BindFlags&D3D11_BIND_SHADER_RESOURCE)){
                if(!readable){
                    desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;desc.MiscFlags=0;
                    check_hresult(device->CreateTexture2D(&desc,nullptr,readable.put()));
                }
                context->CopyResource(readable.get(),tex.get());tex=readable;
            }
            com_ptr<ID3D11ShaderResourceView> source;
            check_hresult(device->CreateShaderResourceView(tex.get(),nullptr,source.put()));
            auto srv=source.get();auto sm=sampler.get();auto dst=out.dest.get();
            context->CSSetShader(fused?layoutScaler.get():scaler.get(),nullptr,0);
            context->CSSetShaderResources(0,1,&srv);context->CSSetSamplers(0,1,&sm);
            context->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
            context->Dispatch((w+7)/8,(h+7)/8,1);
            srv=nullptr;dst=nullptr;
            context->CSSetShaderResources(0,1,&srv);
            context->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
            if(!grid)context->CopyResource(out.cpu.get(),out.scaled.get());
            id=unsigned(seq);
            if(timestamp)*timestamp=stamp;
        }
        if(grid){
            motionGrid.compare(context.get(),out.scaled.get(),out.dest.get(),last,id,grid);
            return id;
        }
        D3D11_MAPPED_SUBRESOURCE mapped{};
        check_hresult(context->Map(out.cpu.get(),0,D3D11_MAP_READ,0,&mapped));
        memcpy(pixels,mapped.pData,size_t(w)*h*4);
        context->Unmap(out.cpu.get(),0);
        if(edgeMask){
            auto data=static_cast<BYTE const*>(pixels);
            if(fused){
                skyuse::edges::unpack(w*h,data,edgeMask);
                if(layoutRoute.checkMask()){
                    vector<BYTE> expected(w*h);
                    skyuse::edges::cpu(w,h,data,expected.data());
                    if(!std::equal(expected.begin(),expected.end(),edgeMask)){
                        std::memcpy(edgeMask,expected.data(),w*h);
                        layoutRoute.disable();
                        fused=false;
                    }
                }
            }else skyuse::edges::cpu(w,h,data,edgeMask);
            layoutRoute.note(fused,now()-started);
            *path=fused?1u:2u;
        }
        return id;
    }
    Box region(IO const& p) const {
        if(!p.HasKey(L"region")) return {0,0,area.w,area.h};
        auto a=p.GetNamedArray(L"region");
        Box b{int(a.GetNumberAt(0)),int(a.GetNumberAt(1)),int(a.GetNumberAt(2)),int(a.GetNumberAt(3))};
        require(b.x>=0 && b.y>=0 && b.w>=4 && b.h>=4 && b.x<=area.w-b.w && b.y<=area.h-b.h,
            L"Ausschnitt liegt außerhalb des Fensters.");
        return b;
    }
    void wait(int after, int timeout){
        std::unique_lock lk(lock);
        cv.wait_for(lk,milliseconds(timeout),[&]{return ended || seq>after;});
        require(!ended,L"Videostream beendet.");
        require(seq,L"Windows lieferte kein aktuelles Videobild. Sichtbarkeit und Bildzeit prüfen.");
    }
    IO stats(bool afterMove=false){
        check();
        std::lock_guard lk(lock); IO r;
        if(afterMove){
            // Only the completed movement fences capture, never its intermediate samples.
            evidence.after(now());
            r.Insert(L"input_frame",val(double(seq)));
        }
        r.Insert(L"generation",val(generation));
        r.Insert(L"timed_pointer",flag(true));
        r.Insert(L"motion_samples",flag(true));
        r.Insert(L"motion_grid",flag(true));
        r.Insert(L"nv12_region",flag(true));
        r.Insert(L"encoded_region",flag(true));
        r.Insert(L"activation",str(activation));
        r.Insert(L"driver_request",str(warp?L"warp":L"hardware"));
        r.Insert(L"capture_border",str(border));
        r.Insert(L"presentation_lead_ms",val(round(evidence.maxLead*1000)/1000));
        r.Insert(L"window",str(std::to_wstring(uintptr_t(win))+L"."+std::to_wstring(pid)));
        r.Insert(L"frames",val(double(seq))); r.Insert(L"age_ms",val(round((now()-stamp)*10)/10));
        r.Insert(L"fps",val(seq>1 && stamp>first ? round((seq-1)*10000/(stamp-first))/10 : 0));
        r.Insert(L"first_ms",val(std::max(0.,round((first-start)*10)/10))); r.Insert(L"bounds",area.array());
        r.Insert(L"dpi",val(monitor.dpi));
        r.Insert(L"foreground",flag(GetForegroundWindow()==win)); return r;
    }
    Image read(Box b,uint8_t* external=nullptr){
        check();
        std::lock_guard gl(gpu);
        Image out; out.b=b;
        D3D11_TEXTURE2D_DESC desc{};
        if(staging) staging->GetDesc(&desc);
        if(desc.Width!=b.w || desc.Height!=b.h){
            staging=nullptr; desc={};
            desc.Width=b.w;desc.Height=b.h;desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
            desc.MipLevels=desc.ArraySize=desc.SampleDesc.Count=1;
            desc.Usage=D3D11_USAGE_STAGING;desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
            check_hresult(device->CreateTexture2D(&desc,nullptr,staging.put()));
        }
        {
            std::lock_guard lk(lock);
            require(latest && !ended,L"Kein aktueller Frame.");
            auto access=latest.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
            com_ptr<ID3D11Texture2D> tex;
            check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),tex.put_void()));
            D3D11_BOX src{UINT(b.x),UINT(b.y),0,UINT(b.x+b.w),UINT(b.y+b.h),1};
            context->CopySubresourceRegion(staging.get(),0,0,0,0,tex.get(),0,&src);
            out.seq=seq;out.timestamp=stamp;
        }
        if(!external)out.pixels.resize(size_t(b.w)*b.h*4);
        uint8_t* pixels=external?external:out.pixels.data();
        D3D11_MAPPED_SUBRESOURCE mapped{};
        check_hresult(context->Map(staging.get(),0,D3D11_MAP_READ,0,&mapped));
        for(int i=0;i<b.h;i++) memcpy(pixels+size_t(i)*b.w*4,
            static_cast<uint8_t*>(mapped.pData)+i*mapped.RowPitch,b.w*4);
        context->Unmap(staging.get(),0);
        return out;
    }
};

// UIA is a label source only. Never fetch editable values, password fields or document bodies.
wstring role(int type){
    switch(type){
        case UIA_ButtonControlTypeId:return L"button";
        case UIA_CheckBoxControlTypeId:return L"check";
        case UIA_RadioButtonControlTypeId:return L"radio";
        case UIA_TabItemControlTypeId:return L"tab";
        case UIA_ListItemControlTypeId:return L"item";
        case UIA_MenuItemControlTypeId:return L"menu";
        case UIA_ComboBoxControlTypeId:return L"combo";
        case UIA_TreeItemControlTypeId:return L"tree";
        case UIA_HyperlinkControlTypeId:return L"link";
        case UIA_EditControlTypeId:return L"input";
        case UIA_DocumentControlTypeId:return L"multiline";
        case UIA_SplitButtonControlTypeId:return L"split";
        default:return {};
    }
}
// A provider may block even when COM transaction timeouts are set. Only one
// read-only request may be outstanding. Results arriving late are discarded.
// The worker never owns a Feed, image, live session or input handle.
struct UiScan {
    HWND win;
    DWORD pid;
    Box area;
    double deadline;
    std::atomic<bool> abandoned=false;
    bool stopped() const { return abandoned || cancelled || now()>deadline || owner(win)!=pid; }
    UiScan(Feed const& f,double end):win(f.win),pid(f.pid),area(f.area),deadline(end){}
};

IO scanControls(UiScan const& f, Box b) {
    double started=now();
    bool scoped=b.w<f.area.w || b.h<f.area.h;
    com_ptr<IUIAutomation> u;
    check_hresult(CoCreateInstance(__uuidof(CUIAutomation8),nullptr,CLSCTX_INPROC_SERVER,
        __uuidof(IUIAutomation),u.put_void()));
    if(auto u2=u.try_as<IUIAutomation2>()){u2->put_ConnectionTimeout(450);u2->put_TransactionTimeout(600);}
    require(!f.stopped(),L"Windows-Suche abgebrochen.");
    com_ptr<IUIAutomationElement> root;
    check_hresult(u->ElementFromHandle(f.win,root.put()));
    com_ptr<IUIAutomationCacheRequest> cache;
    check_hresult(u->CreateCacheRequest(cache.put()));
    for(auto id:{UIA_NamePropertyId,UIA_ControlTypePropertyId,UIA_BoundingRectanglePropertyId,
        UIA_IsOffscreenPropertyId,UIA_IsEnabledPropertyId,UIA_IsPasswordPropertyId,UIA_IsControlElementPropertyId,
        UIA_IsValuePatternAvailablePropertyId,UIA_ValueIsReadOnlyPropertyId,UIA_IsKeyboardFocusablePropertyId})
        check_hresult(cache->AddProperty(id));
    // A window-wide call can use snapshots with no live automation references.
    // A bounded call walks direct children only and prunes unrelated subtrees.
    com_ptr<IUIAutomationCondition> cond;
    if(scoped)check_hresult(u->CreateTrueCondition(cond.put()));
    else{
        check_hresult(cache->put_AutomationElementMode(AutomationElementMode_None));
        check_hresult(u->get_ControlViewCondition(cond.put()));
    }
    vector<com_ptr<IUIAutomationElement>> pending;
    pending.push_back(root);
    Arr list;
    unsigned visited=0,queries=0;
    bool incomplete=false;
    while(!pending.empty() && !incomplete){
        if(f.stopped() || (scoped && queries>=480)){
            incomplete=true;
            break;
        }
        auto parent=std::move(pending.back());pending.pop_back();
        com_ptr<IUIAutomationElementArray> found;
        ++queries;
        check_hresult(parent->FindAllBuildCache(scoped?TreeScope_Children:TreeScope_Descendants,
                                                cond.get(),cache.get(),found.put()));
        int n=0; check_hresult(found->get_Length(&n));
        for(int i=0;i<n;++i){
            if(!(i%32) && f.stopped()){incomplete=true;break;}
            com_ptr<IUIAutomationElement> e;
            if(FAILED(found->GetElement(i,e.put())) || !e){incomplete=true;break;}
            ++visited;
            RECT rc{};
            bool located=SUCCEEDED(e->get_CachedBoundingRectangle(&rc)) &&
                         rc.right>rc.left && rc.bottom>rc.top;
            Box box{rc.left-f.area.x,rc.top-f.area.y,rc.right-rc.left,rc.bottom-rc.top};
            if(scoped){
                // Empty layout wrappers can still have visible descendants.
                if(located && (box.x>=b.x+b.w || box.y>=b.y+b.h ||
                               box.x+box.w<=b.x || box.y+box.h<=b.y))continue;
                pending.push_back(e);
            }
            if(!located || box.w<4 || box.h<4 || !b.contains(box.cx(),box.cy()))continue;
            CONTROLTYPEID type{}; BOOL hidden=TRUE,password=TRUE,enabled=FALSE,control=FALSE;
            if(FAILED(e->get_CachedControlType(&type)) || role(type).empty() ||
               FAILED(e->get_CachedIsControlElement(&control)) || !control ||
               FAILED(e->get_CachedIsOffscreen(&hidden)) || hidden ||
               FAILED(e->get_CachedIsPassword(&password)) || password ||
               FAILED(e->get_CachedIsEnabled(&enabled)) || !enabled)continue;
            if(type==UIA_DocumentControlTypeId){
                // Win32 multiline EDITs use Document. Expose a label only when the
                // provider advertises a writable value. Never request its content here.
                auto property=[&](PROPERTYID id,bool expected){
                    VARIANT v{};
                    bool ok=SUCCEEDED(e->GetCachedPropertyValueEx(id,TRUE,&v)) && v.vt==VT_BOOL &&
                            bool(v.boolVal)==expected;
                    VariantClear(&v);return ok;
                };
                if(!property(UIA_IsValuePatternAvailablePropertyId,true) ||
                   !property(UIA_ValueIsReadOnlyPropertyId,false) ||
                   !property(UIA_IsKeyboardFocusablePropertyId,true))continue;
            }
            BSTR name=nullptr;
            if(FAILED(e->get_CachedName(&name)) || !name) continue;
            wstring s(name,std::min<UINT>(SysStringLen(name),200)); SysFreeString(name);
            if(s.empty())continue;
            if(list.Size()>=400){incomplete=true;break;}
            IO c; c.Insert(L"label",str(s)); c.Insert(L"role",str(role(type))); c.Insert(L"box",box.array());
            list.Append(c);
        }
    }
    if(f.stopped())incomplete=true;
    IO out;out.Insert(L"targets",list);out.Insert(L"incomplete",flag(incomplete));
    out.Insert(L"visited",val(visited));out.Insert(L"queries",val(queries));
    out.Insert(L"uia_ms",val(round((now()-started)*10)/10));
    return out;
}

IO controls(Feed& f,Box b){
    // No unbounded retries or orphan pool. A lingering provider disables
    // further UIA requests in this session until the current read returns.
    static std::atomic<bool> busy=false;
    double budget=(b.w<f.area.w || b.h<f.area.h)?900:1600;
    auto scan=std::make_shared<UiScan>(f,now()+budget);
    std::promise<wstring> completed;
    auto result=completed.get_future();
    require(!busy.exchange(true),L"Windows-Suche noch belegt. OCR verwenden.");
    std::thread worker;
    try{
        worker=std::thread([scan,b,reply=std::move(completed)]() mutable {
            wstring response;
            try{
                SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
                init_apartment(apartment_type::multi_threaded);
                try{ response=scanControls(*scan,b).Stringify().c_str(); } catch(...){}
                uninit_apartment();
            }catch(...){}
            busy=false;
            reply.set_value(std::move(response));
        });
    }catch(...){busy=false;throw;}
    while(result.wait_for(10ms)!=std::future_status::ready){
        if(scan->stopped()){
            // Only a provider still pending past its deadline can signal a
            // timeout. Stop, window loss and COM errors are not recoverable.
            const bool expired=!cancelled && owner(scan->win)==scan->pid && now()>scan->deadline;
            scan->abandoned=true;
            worker.detach();
            require(expired,L"Windows-Suche abgebrochen.");
            f.check();
            require(!cancelled && desktopState()==Desktop::Ready,L"Windows-Suche abgebrochen.");
            IO out;
            out.Insert(L"error",str(L"Zeitlimit der Windows-Suche erreicht. OCR verwenden."));
            out.Insert(L"uia_timeout",flag(true));
            return out;
        }
    }
    worker.join();
    auto response=result.get();
    f.check();
    require(!scan->stopped() && !response.empty(),L"Windows-Suche unvollständig. Ausschnitt verkleinern oder OCR verwenden.");
    return IO::Parse(response);
}
streams::IBuffer pixelBuffer(Image const& im){
    return crypto::CryptographicBuffer::CreateFromByteArray(im.pixels);
}
IO recognize(Image const& im){
    auto engine=ocr::OcrEngine::TryCreateFromUserProfileLanguages();
    require(bool(engine),L"Keine Windows-OCR-Sprache installiert.");
    auto b=im.b;
    require(UINT(std::max(b.w,b.h))<=ocr::OcrEngine::MaxImageDimension(),L"Bitte kleineren OCR-Ausschnitt wählen.");
    auto bitmap=img::SoftwareBitmap::CreateCopyFromBuffer(pixelBuffer(im),img::BitmapPixelFormat::Bgra8,
        b.w,b.h,img::BitmapAlphaMode::Ignore);
    auto result=engine.RecognizeAsync(bitmap).get();
    Arr targets;
    for(auto const& line:result.Lines()){
        Box box{b.w,b.h,0,0}; int x2=0,y2=0;
        for(auto const& word:line.Words()){
            auto rc=word.BoundingRect();
            box.x=std::min(box.x,int(rc.X));box.y=std::min(box.y,int(rc.Y));
            x2=std::max(x2,int(rc.X+rc.Width));y2=std::max(y2,int(rc.Y+rc.Height));
        }
        box.w=x2-box.x;box.h=y2-box.y;box.x+=b.x;box.y+=b.y;
        if(box.w<2 || box.h<2 || targets.Size()>=400)continue;
        IO c;c.Insert(L"box",box.array());c.Insert(L"role",str(L"text"));
        c.Insert(L"label",str(wstring(line.Text()).substr(0,120)));targets.Append(c);
    }
    IO r; r.Insert(L"targets",targets);return r;
}
// Encoded in memory only for the loopback VLM. GPU capture continues during inference.
IO encode(Image const& im,int limit){
    auto b=im.b;
    auto stream=streams::InMemoryRandomAccessStream();
    auto encoder=img::BitmapEncoder::CreateAsync(img::BitmapEncoder::JpegEncoderId(),stream).get();
    encoder.SetPixelData(img::BitmapPixelFormat::Bgra8,img::BitmapAlphaMode::Ignore,b.w,b.h,96,96,im.pixels);
    double scale=std::min(1.0,double(limit)/std::max(b.w,b.h));
    if(scale<1){
        auto t=encoder.BitmapTransform();
        t.ScaledWidth(UINT(std::max(1.,round(b.w*scale)))); t.ScaledHeight(UINT(std::max(1.,round(b.h*scale))));
        t.InterpolationMode(img::BitmapInterpolationMode::Fant);
    }
    encoder.FlushAsync().get(); stream.Seek(0);
    uint32_t n=uint32_t(stream.Size());
    auto data=stream.ReadAsync(streams::Buffer(n),n,streams::InputStreamOptions::None).get();
    IO out;out.Insert(L"jpeg",str(crypto::CryptographicBuffer::EncodeToBase64String(data)));
    out.Insert(L"box",b.array());return out;
}
// Find a compact, unique block of a requested colour. Reject separated hits or a hole at its centre.
IO color(Image const& im,int rgb,int tol,bool reticle=false){
    Box b=im.b;
    int x0=b.w,y0=b.h,x1=-1,y1=-1,hits=0;
    int red=rgb>>16,green=(rgb>>8)&255,blue=rgb&255;
    auto match=[&](uint8_t const* p){
        return abs(p[0]-blue)<=tol && abs(p[1]-green)<=tol && abs(p[2]-red)<=tol && p[3]>64;};
    // At a locked game reticle a 4x4 sample would only probe four pixels
    // at stride two. Keep the minimum of eight matches and test every pixel.
    int step=reticle?1:(b.w*b.h>1800000?3:2);
    for(int y=0;y<b.h;y+=step){
        auto p=im.at(b.x,b.y+y);
        for(int x=0;x<b.w;x+=step,p+=4*step) if(match(p)){
            ++hits;x0=std::min(x,x0);x1=std::max(x,x1);y0=std::min(y,y0);y1=std::max(y,y1);
        }
    }
    Box box{b.x+x0,b.y+y0,x1-x0+1,y1-y0+1};IO r;
    if(hits>=8 && hits*step*step>=box.w*box.h*.53 && match(im.at(box.cx(),box.cy())))
        r.Insert(L"box",box.array());
    return r;
}
// Validate the patch around the target against the retained inference frame.
IO compare(Feed& f,int x,int y,int radius){
    auto& old=f.pinned;
    require(old.b.contains(x,y),L"Kein Referenzbild für das Ziel.");
    Box b{std::max(x-radius,old.b.x),std::max(y-radius,old.b.y),0,0};
    b.w=std::min(old.b.x+old.b.w,x+radius+1)-b.x;
    b.h=std::min(old.b.y+old.b.h,y+radius+1)-b.y;
    auto fresh=f.read(b);
    int changed=0, minL=255,maxL=0;
    for(int j=b.y;j<b.y+b.h;++j)for(int i=b.x;i<b.x+b.w;++i) {
        auto a=old.at(i,j),z=fresh.at(i,j);
        int l=(z[0]+2*z[1]+z[2])/4; minL=std::min(l,minL);maxL=std::max(l,maxL);
        if(abs(a[0]-z[0])+abs(a[1]-z[1])+abs(a[2]-z[2])>54) changed++;
    }
    IO r;r.Insert(L"change",val(double(changed)/(b.w*b.h)));
    r.Insert(L"contrast",val(maxL-minL));r.Insert(L"frame",val(double(fresh.seq)));return r;
}

// Match a distinctive 61px patch retained from vision. First search the entire crop, then
// a small motion window. Never change the reference (no accumulated template drift).
IO matchPatch(Feed& f,IO const& p){
    auto& seed=f.pinned;
    int sx=num(p,L"x"),sy=num(p,L"y");
    auto b=seed.b;
    require(b.contains(sx-30,sy-30) && b.contains(sx+30,sy+30),L"Mehr Rand um das Symbol nötig.");
    if(p.HasKey(L"lastX")){
        int x=num(p,L"lastX"),y=num(p,L"lastY");
        int r=106;
        int l=std::max(b.x,x-r),t=std::max(b.y,y-r);
        b={l,t,std::min(b.x+b.w,x+r+1)-l,std::min(b.y+b.h,y+r+1)-t};
    }
    require(b.w>=61 && b.h>=61 && b.w*b.h<=4300000,L"Bitte für Nachführung einen engeren Ausschnitt wählen.");
    auto image=f.read(b);
    struct Mark { int offset; int r,g,b; };
    vector<Mark> marks;
    int low=255,high=0;
    for(int j=-30;j<=30;j+=6)for(int i=-30;i<=30;i+=6){
        auto c=seed.at(sx+i,sy+j);
        marks.push_back({(j*b.w+i)*4,c[2],c[1],c[0]});
        int l=(c[0]+2*c[1]+c[2])/4;
        low=std::min(low,l); high=std::max(high,l);
    }
    require(high-low>=35,L"Ziel hat zu wenig Kontrast für Nachführung.");
    std::stable_sort(marks.begin(),marks.end(),[](auto& a,auto& b){
        return a.r+a.g+a.b>b.r+b.g+b.b;});
    auto score=[&](int x,int y,int ceiling){
        auto z=image.at(x,y);int sum=0;
        for(auto& m:marks){
            auto c=z+m.offset;
            sum+=abs(m.b-c[0])+abs(m.g-c[1])+abs(m.r-c[2]);
            if(sum>=ceiling)return ceiling;
        }
        return sum;
    };
    int x0=b.x+30,y0=b.y+30,x1=b.x+b.w-31,y1=b.y+b.h-31;
    int unit=int(marks.size())*3,limit=unit*23;
    int best=limit,bx=0,by=0;
    for(int y=y0;y<=y1;y+=4)for(int x=x0;x<=x1;x+=4){
        int v=score(x,y,best);
        if(v<best){best=v;bx=x;by=y;}
    }
    require(best<limit,L"Symbol im Stream verloren.");
    int rx=bx,ry=by;
    for(int y=std::max(y0,ry-4);y<=std::min(y1,ry+4);++y)
        for(int x=std::max(x0,rx-4);x<=std::min(x1,rx+4);++x){
            int v=score(x,y,best);
            if(v<best){best=v;bx=x;by=y;}
        }
    require(best<unit*10,L"Symbol hat sich verändert.");
    int cutoff=best+unit*10;
    for(int y=y0;y<=y1;y+=4)for(int x=x0;x<=x1;x+=4){
        if(abs(x-bx)<=20 && abs(y-by)<=20)continue;
        require(score(x,y,cutoff)>=cutoff,L"Mehrere ähnliche Symbole. Ausschnitt eingrenzen.");
    }
    IO result;result.Insert(L"box",Box{bx-30,by-30,61,61}.array());
    result.Insert(L"frame",val(double(image.seq)));result.Insert(L"timestamp",val(image.timestamp));return result;
}

// Only allow a small lead along a continuous, similarly coloured part of the current target.
IO safeLead(Feed& f,IO const& p){
    int x=num(p,L"x"),y=num(p,L"y"),dx=num(p,L"dx"),dy=num(p,L"dy");
    int n=std::max(abs(dx),abs(dy));
    require(n>0 && n<=16,L"Bewegungskorrektur außerhalb der Zielgrenze.");
    Box b{std::min(x,x+dx),std::min(y,y+dy),abs(dx)+1,abs(dy)+1};
    require(b.x>=0 && b.y>=0 && b.x+b.w<=f.area.w && b.y+b.h<=f.area.h,L"Ziel am Fensterrand.");
    auto im=f.read(b);
    require(now()-im.timestamp<90,L"Keine aktuelle Bewegung im Stream.");
    auto origin=im.at(x,y);
    int k=0;
    for(int i=1;i<=n;++i){
        auto z=im.at(x+dx*i/n,y+dy*i/n);
        if(abs(z[0]-origin[0])+abs(z[1]-origin[1])+abs(z[2]-origin[2])>40)break;
        k=i;
    }
    IO result;result.Insert(L"x",val(x+dx*k/n));result.Insert(L"y",val(y+dy*k/n));
    result.Insert(L"frame",val(double(im.seq)));return result;
}

// The only input path. No hooks or keyboard logging. All coordinates are physical window pixels.
std::shared_ptr<Feed> feed;
unsigned generations=0;
std::mutex gate;
std::atomic<wchar_t const*> reason=L"Manuell angehalten. Neue Sitzung erforderlich.";
bool armed=false,dragging=false,dragRight=false;
double dragUntil=0;
// Only our own key downs are tracked. The watchdog can release them even
// while the caller is still processing the next frame.
struct HeldKey { WORD vk; INPUT up; };
vector<HeldKey> heldKeys;
double heldUntil=0;
HWND heldField=nullptr;
HKL heldLayout=nullptr;
bool heldGame=false;
POINT expected{};
bool key(int code){return (GetAsyncKeyState(code)&0x8000)!=0;}
bool interrupted(Feed& f){
    POINT pt{};
    if(cancelled)return true;
    if(f.ended)reason=L"Videostream beendet.";
    else if(key(VK_ESCAPE))reason=L"Esc gedrückt.";
    else if(!armed)return false;
    else if(dragging && now()>=dragUntil)reason=L"Zeitlimit für Ziehbewegung überschritten.";
    else if(GetForegroundWindow()!=f.win)reason=L"Fokuswechsel. Eingabe angehalten.";
    else if(!GetPhysicalCursorPos(&pt))reason=L"Mausposition nicht prüfbar. Eingabe angehalten.";
    else if(pt.x!=expected.x || pt.y!=expected.y)
        reason=L"Maus übernommen. Eingabe angehalten.";
    else if(key(VK_CONTROL)||key(VK_MENU)||key(VK_SHIFT)||key(VK_LWIN)||key(VK_RWIN)||
            key(VK_MBUTTON)||key(VK_XBUTTON1)||key(VK_XBUTTON2)||
            skyuse_input::foreignPress(key(VK_LBUTTON),key(VK_RBUTTON),dragging,dragRight))
        reason=L"Maustaste oder Modifikatortaste gedrückt.";
    else return false;
    return true;
}
INPUT mouse(DWORD flags,int wheel=0){
    INPUT data{};data.type=INPUT_MOUSE; data.mi.dwFlags=flags; data.mi.mouseData=DWORD(wheel);return data;
}
void releaseKeys(){
    for(auto it=heldKeys.rbegin();it!=heldKeys.rend();++it)SendInput(1,&it->up,sizeof(INPUT));
    heldKeys.clear();heldUntil=0;heldField=nullptr;heldLayout=nullptr;heldGame=false;
}
void release(){
    releaseKeys();
    if(dragging){
        auto up=mouse(dragRight?MOUSEEVENTF_RIGHTUP:MOUSEEVENTF_LEFTUP);
        SendInput(1,&up,sizeof(INPUT));dragging=false;
    }
    armed=false;
}
void abortInput(){cancelled=true;release();}
void guard(Feed& f){
    if(interrupted(f)){abortInput();require(false,reason.load());}
    f.check();
}
bool unityFocus(HWND win);
POINT sendAt(Feed& f,hstring const& kind,int x,int y,double ticks=0,unsigned generation=0){
    std::lock_guard lk(gate);
    require(feed.get()==&f && (!generation || generation==f.generation),L"Fensteraufnahme gewechselt.");
    require(armed,L"Eingabe ist nicht freigegeben.");guard(f);
    require(x>=0 && y>=0 && x<f.area.w && y<f.area.h,L"Ziel außerhalb des Fensters.");
    POINT pt{x+f.area.x,y+f.area.y};
    RECT clip{};
    auto pinnedClick=[&]{
        return kind==L"click" && !dragging &&
            skyuse_input::pinnedAxis(clip.left,clip.right,f.area.cx(),expected.x,pt.x) &&
            skyuse_input::pinnedAxis(clip.top,clip.bottom,f.area.cy(),expected.y,pt.y) &&
            unityFocus(f.win);
    };
    require(DisplayBinding::visible(pt) && GetClipCursor(&clip) && (PtInRect(&clip,pt) || pinnedClick()),
        L"Mausziel außerhalb der aktiven Monitore oder des erlaubten Zeigerbereichs.");
    const bool pinned=!PtInRect(&clip,pt);
    auto visible=[&]{return GetAncestor(WindowFromPoint(pt),GA_ROOT)==f.win;};
    require(visible(),L"Ziel ist verdeckt.");
    if(expected.x!=pt.x || expected.y!=pt.y){
        require(SetPhysicalCursorPos(pt.x,pt.y)!=0,L"Mausbewegung abgelehnt.");expected=pt;
    }
    guard(f);
    if(kind==L"move")return pt;
    require(visible(),L"Ziel nach Mausbewegung verdeckt.");
    bool right=skyuse_input::physicalRight(kind==L"right",GetSystemMetrics(SM_SWAPBUTTON)!=0,
                                          kind==L"up" && dragging,dragRight);
    auto press=right?MOUSEEVENTF_RIGHTDOWN:MOUSEEVENTF_LEFTDOWN;
    auto lift=right?MOUSEEVENTF_RIGHTUP:MOUSEEVENTF_LEFTUP;
    if(kind==L"middle"){press=MOUSEEVENTF_MIDDLEDOWN;lift=MOUSEEVENTF_MIDDLEUP;}
    INPUT data[4]{}; UINT n=0;
    if(kind==L"click" || kind==L"double" || kind==L"right" || kind==L"middle"){
        data[0]=data[2]=mouse(press);data[1]=data[3]=mouse(lift);
        n=kind==L"double"?4:2;
    }else if(kind==L"wheel" || kind==L"hwheel"){
        require(ticks>=-12 && ticks<=12 && ticks && ticks==int(ticks),L"Ungültige Scrollweite.");
        data[0]=mouse(kind==L"wheel"?MOUSEEVENTF_WHEEL:MOUSEEVENTF_HWHEEL,int(ticks)*WHEEL_DELTA);n=1;
    }else if(kind==L"down" && !dragging){
        data[0]=mouse(press);n=1;
    }else if(kind==L"up" && dragging){
        data[0]=mouse(lift);n=1;
    }
    require(n>0,L"Ungültige Eingabe.");
    guard(f);
    if(pinned)require(GetClipCursor(&clip) && pinnedClick() && visible(),L"Mausbindung im Spiel hat sich verändert.");
    auto sent=SendInput(n,data,sizeof(INPUT));
    if(sent!=n){
        if(sent%2){auto up=mouse(lift);SendInput(1,&up,sizeof(INPUT));}
        abortInput();require(false,L"Windows hat die Eingabe blockiert oder unvollständig ausgeführt.");
    }
    if(kind==L"down"){dragging=true;dragRight=right;dragUntil=now()+2580.;}
    if(kind==L"up")dragging=false;
    return pt;
}
HWND focusOf(Feed& f){
    GUITHREADINFO info{sizeof(GUITHREADINFO)};
    DWORD tid=GetWindowThreadProcessId(f.win,nullptr);
    require(tid && GetGUIThreadInfo(tid,&info) && info.hwndFocus &&
        GetAncestor(info.hwndFocus,GA_ROOT)==f.win,L"Kein Tastaturfokus im Zielfenster.");
    wchar_t kind[128]{};
    GetClassNameW(info.hwndFocus,kind,128);
    if(!_wcsicmp(kind,L"edit") || !_wcsnicmp(kind,L"richedit",8))
        require(!(GetWindowLongPtrW(info.hwndFocus,GWL_STYLE)&ES_PASSWORD),L"Geschütztes Eingabefeld.");
    return info.hwndFocus;
}
wstring keyRecipient(Feed& f,HWND field){
    DWORD pid=0;
    const auto tid=GetWindowThreadProcessId(field,&pid);
    require(tid && pid==f.pid && GetForegroundWindow()==f.win &&
            GetAncestor(field,GA_ROOT)==f.win,L"Tastaturempfänger nicht eindeutig.");
    auto layout=GetKeyboardLayout(tid);
    require(layout!=nullptr,L"Tastaturlayout nicht verfügbar.");
    const skyuse_input::Recipient value{f.generation,uintptr_t(f.win),uintptr_t(field),pid,tid,uintptr_t(layout)};
    return value.binding();
}
void checkRecipient(Feed& f,HWND field,IO const& request){
    if(request.HasKey(L"reviewed_field")){
        const auto binding=keyRecipient(f,field);
        require(!binding.empty() && request.GetNamedString(L"reviewed_field")==std::wstring_view(binding),
                L"Tastaturziel seit Freigabe gewechselt.");
    }
}
bool unityFocus(HWND win){
    GUITHREADINFO info{sizeof(info)};
    DWORD tid=GetWindowThreadProcessId(win,nullptr);
    wchar_t kind[64]{};
    return tid && GetForegroundWindow()==win && GetGUIThreadInfo(tid,&info) &&
        info.hwndActive==win && info.hwndFocus==win && !info.hwndCaret &&
        !info.hwndMenuOwner && !info.hwndMoveSize && !info.flags &&
        (!info.hwndCapture || info.hwndCapture==win) && !GetWindow(win,GW_CHILD) &&
        IsWindowEnabled(win) && GetClassNameW(win,kind,64) && !wcscmp(kind,L"UnityWndClass");
}
// A game with a pinned cursor consumes relative motion. No pointer warp,
// mouse button or keyboard event is part of this local camera operation.
void look(Feed& f,IO const& p){
    auto dx=p.GetNamedNumber(L"dx"),dy=p.GetNamedNumber(L"dy");
    require(std::abs(dx)<=500 && std::abs(dy)<=500 && (dx || dy) && dx==int(dx) && dy==int(dy),
            L"Ungültige Kamerabewegung.");
    std::lock_guard lk(gate);
    bool walking=heldGame && heldKeys.size()==1 &&
        (heldKeys.front().vk=='W' || heldKeys.front().vk=='A' ||
         heldKeys.front().vk=='S' || heldKeys.front().vk=='D');
    require(armed && !dragging && (heldKeys.empty() || walking),L"Keine freie Kamerasteuerung.");
    guard(f);
    RECT clip{};
    require(unityFocus(f.win) && GetClipCursor(&clip) &&
        skyuse_input::pinnedAxis(clip.left,clip.right,f.area.cx(),expected.x,expected.x) &&
        skyuse_input::pinnedAxis(clip.top,clip.bottom,f.area.cy(),expected.y,expected.y) &&
        GetAncestor(WindowFromPoint(expected),GA_ROOT)==f.win,L"Kein fixiertes Spielfadenkreuz.");
    auto input=mouse(MOUSEEVENTF_MOVE|MOUSEEVENTF_MOVE_NOCOALESCE);
    input.mi.dx=LONG(dx);input.mi.dy=LONG(dy);
    guard(f);
    require(SendInput(1,&input,sizeof(INPUT))==1,L"Kamerabewegung abgelehnt.");
    // ClipCursor can quantize our own relative event onto the other edge of
    // the same zero-sized rectangle. Account only for that immediate result.
    POINT landed{};
    RECT after{};
    if(GetPhysicalCursorPos(&landed) && GetClipCursor(&after) && EqualRect(&clip,&after) &&
       skyuse_input::pinnedAxis(clip.left,clip.right,f.area.cx(),landed.x,landed.x) &&
       skyuse_input::pinnedAxis(clip.top,clip.bottom,f.area.cy(),landed.y,landed.y))
        expected=landed;
    guard(f);
}
// Some Unity players expose a focused pane by HWND while global focus
// lookup returns E_FAIL. Verify the pane itself, including raw UIA children.
// Never cache a focus decision across inputs or read the control's contents.
bool focusedGamePane(IUIAutomation* u, Feed const& f){
    if(!unityFocus(f.win))return false;
    com_ptr<IUIAutomationCacheRequest> request;
    com_ptr<IUIAutomationCondition> raw;
    check_hresult(u->CreateCacheRequest(request.put()));
    check_hresult(u->get_RawViewCondition(raw.put()));
    check_hresult(request->put_TreeFilter(raw.get()));
    check_hresult(request->put_TreeScope(TreeScope(TreeScope_Element|TreeScope_Children)));
    check_hresult(request->put_AutomationElementMode(AutomationElementMode_None));
    for(auto id:{UIA_NativeWindowHandlePropertyId,UIA_ProcessIdPropertyId,UIA_ControlTypePropertyId,
        UIA_HasKeyboardFocusPropertyId,UIA_IsEnabledPropertyId,UIA_IsPasswordPropertyId,
        UIA_IsValuePatternAvailablePropertyId,UIA_IsTextPatternAvailablePropertyId})
        check_hresult(request->AddProperty(id));
    com_ptr<IUIAutomationElement> root;
    com_ptr<IUIAutomationElementArray> children;
    UIA_HWND hwnd{}; int pid=0, count=0; CONTROLTYPEID type{};
    BOOL focused=FALSE, enabled=FALSE, password=TRUE;
    if(u->ElementFromHandleBuildCache(f.win,request.get(),root.put())!=S_OK || !root ||
       root->get_CachedNativeWindowHandle(&hwnd)!=S_OK || root->get_CachedProcessId(&pid)!=S_OK ||
       root->get_CachedControlType(&type)!=S_OK || root->get_CachedHasKeyboardFocus(&focused)!=S_OK ||
       root->get_CachedIsEnabled(&enabled)!=S_OK || root->get_CachedIsPassword(&password)!=S_OK ||
       root->GetCachedChildren(children.put())!=S_OK || (children && children->get_Length(&count)!=S_OK))
        return false;
    auto present=[&](PROPERTYID id){
        VARIANT v{};
        bool block=root->GetCachedPropertyValue(id,&v)!=S_OK || v.vt!=VT_BOOL || v.boolVal!=VARIANT_FALSE;
        VariantClear(&v);
        return block;
    };
    return skyuse_input::GamePane{hwnd==f.win,DWORD(pid)==f.pid,type==UIA_PaneControlTypeId,
        !!focused,!!enabled,!!password,present(UIA_IsValuePatternAvailablePropertyId),
        present(UIA_IsTextPatternAvailablePropertyId),count!=0}.acceptsControl();
}
// Return true only if the stricter native game focus must be rechecked at dispatch.
bool checkEditable(bool surfaceKey, Feed const* game=nullptr){
    static thread_local com_ptr<IUIAutomation> u;
    static thread_local com_ptr<IUIAutomationCacheRequest> cache;
    if(!u){
        check_hresult(CoCreateInstance(__uuidof(CUIAutomation8),nullptr,CLSCTX_INPROC_SERVER,
            __uuidof(IUIAutomation),u.put_void()));
        if(auto u2=u.try_as<IUIAutomation2>()){u2->put_ConnectionTimeout(600);u2->put_TransactionTimeout(650);}
    }
    if(!cache){
        com_ptr<IUIAutomationCacheRequest> next;
        check_hresult(u->CreateCacheRequest(next.put()));
        check_hresult(next->put_TreeScope(TreeScope_Element));
        check_hresult(next->put_AutomationElementMode(AutomationElementMode_None));
        check_hresult(next->AddProperty(UIA_ControlTypePropertyId));
        check_hresult(next->AddProperty(UIA_IsPasswordPropertyId));
        cache=std::move(next);
    }
    com_ptr<IUIAutomationElement> e;
    BOOL password=TRUE;
    auto hr=u->GetFocusedElementBuildCache(cache.get(),e.put());
    if(hr==E_FAIL && !e && game && focusedGamePane(u.get(),*game))return true;
    require(SUCCEEDED(hr) && e && SUCCEEDED(e->get_CachedIsPassword(&password)) && !password,
        L"Passwortfeld oder Fokus nicht prüfbar. Eingabe gestoppt.");
    if(surfaceKey){
        CONTROLTYPEID type{};
        require(SUCCEEDED(e->get_CachedControlType(&type)) && type,
                L"Tastaturziel nicht prüfbar. Eingabe angehalten.");
        require(type!=UIA_EditControlTypeId && type!=UIA_ComboBoxControlTypeId,
                L"Textfeld hat Fokus. Steuertaste zurückgehalten.");
    }
    return false;
}
HKL fieldLayout(HWND field) {
    auto thread=GetWindowThreadProcessId(field,nullptr);
    auto layout=thread?GetKeyboardLayout(thread):nullptr;
    require(layout!=nullptr,L"Tastaturlayout nicht verfügbar.");
    return layout;
}
INPUT keyPacket(HKL layout,WORD code,bool physical){
    INPUT in{};in.type=INPUT_KEYBOARD;
    UINT scan=MapVirtualKeyExW(code,MAPVK_VK_TO_VSC_EX,layout);
    // Include physical location for browsers that use KeyboardEvent.code.
    in.ki.wScan=WORD(scan&255);
    if(physical){
        require(in.ki.wScan!=0,L"Diese Taste hat keinen Scan-Code.");
        in.ki.dwFlags=KEYEVENTF_SCANCODE;
    }else in.ki.wVk=code;
    if((scan&0xff00)==0xe000 || (code>=VK_PRIOR && code<=VK_DOWN)||code==VK_DELETE || code==VK_INSERT)
        in.ki.dwFlags|=KEYEVENTF_EXTENDEDKEY;
    return in;
}
void chord(Feed& f,IO const& p){
    auto codes=p.GetNamedArray(L"codes");
    int ttl=num(p,L"ttl_ms",300);
    require(codes.Size()<=6 && ttl>=16 && ttl<=2600,L"Ungültige Haltezeit oder Anzahl an Tasten.");
    if(!codes.Size()){std::lock_guard lk(gate);releaseKeys();return;}
    vector<WORD> wanted;
    for(uint32_t i=0;i<codes.Size();i++){
        auto raw=codes.GetNumberAt(i);
        require(raw>=32 && raw<=90 && raw==int(raw),L"Ungültige Taste.");
        WORD k=WORD(raw);
        require((k==VK_SPACE || (k>=VK_LEFT && k<=VK_DOWN) || (k>='0' && k<='9') || (k>='A' && k<='Z')) &&
            std::find(wanted.begin(),wanted.end(),k)==wanted.end(),L"Unzulässige oder doppelte Halte-Taste.");
        wanted.push_back(k);
    }
    checkDesktop();
    {std::lock_guard lk(gate);require(armed,L"Eingabe ist nicht freigegeben.");guard(f);}
    HWND field=focusOf(f);
    checkRecipient(f,field,p);
    bool game=checkEditable(true,field==f.win && skyuse_input::gameControl(codes.Size(),wanted.front(),ttl)?&f:nullptr);
    auto layout=fieldLayout(field);
    std::lock_guard lk(gate);
    guard(f);
    require(armed && focusOf(f)==field && (!heldField || heldField==field) &&
        (!heldLayout || heldLayout==layout) &&
        (!game || unityFocus(f.win)),L"Tastaturfokus gewechselt.");
    try{
        heldKeys.reserve(6);
        for(auto it=heldKeys.begin();it!=heldKeys.end();){
            if(std::find(wanted.begin(),wanted.end(),it->vk)!=wanted.end()){++it;continue;}
            require(SendInput(1,&it->up,sizeof(INPUT))==1,L"Windows hat die Tastenfreigabe blockiert.");
            it=heldKeys.erase(it);
        }
        for(auto k:wanted){
            if(std::any_of(heldKeys.begin(),heldKeys.end(),[&](auto& h){return h.vk==k;}))continue;
            if(p.HasKey(L"reviewed_field"))checkRecipient(f,focusOf(f),p);
            require(!key(k),L"Taste bereits von Hand gedrückt.");
            require(fieldLayout(field)==layout,L"Tastaturlayout gewechselt.");
            INPUT down=keyPacket(layout,k,true);
            require(SendInput(1,&down,sizeof(INPUT))==1,L"Windows hat die Tastatureingabe blockiert.");
            down.ki.dwFlags|=KEYEVENTF_KEYUP;
            heldKeys.push_back({k,down});
        }
        heldUntil=now()+ttl;heldField=field;heldLayout=layout;heldGame=game;
    }catch(...){abortInput();throw;}
}
void keyboard(Feed& f,IO const& p){
    checkDesktop();
    {std::lock_guard lk(gate);require(armed,L"Eingabe ist nicht freigegeben.");guard(f);}
    HWND field=focusOf(f);
    checkRecipient(f,field,p);
    HANDLE reviewStop=nullptr;
    if(p.HasKey(L"review_stop")){
        const auto raw=p.GetNamedNumber(L"review_stop");
        require(p.HasKey(L"reviewed_field") && p.HasKey(L"text") && raw>0 && raw<=UINT32_MAX &&
                raw==static_cast<uint32_t>(raw),L"Ungültige Eingabefreigabe.");
        reviewStop=reinterpret_cast<HANDLE>(static_cast<uintptr_t>(raw));
    }
    bool surfaceKey=false, gameKey=false;
    if(!p.HasKey(L"text")){
        auto codes=p.GetNamedArray(L"codes");
        if(codes.Size()==1){
            auto k=codes.GetNumberAt(0);
            surfaceKey=(k==VK_SPACE || (k>='0' && k<='9') || (k>='A' && k<='Z'));
            gameKey=field==f.win && skyuse_input::gameControl(codes.Size(),k,0);
        }
    }
    bool game=checkEditable(surfaceKey,gameKey?&f:nullptr);
    const bool literal=p.HasKey(L"text");
    const HKL layout=literal?nullptr:fieldLayout(field);
    auto packet=[&](WORD code,bool up,bool unicodeKey){
        INPUT in{};in.type=INPUT_KEYBOARD;
        if(unicodeKey){in.ki.wScan=code;in.ki.dwFlags=KEYEVENTF_UNICODE;}
        else in=keyPacket(layout,code,false);
        if(up)in.ki.dwFlags|=KEYEVENTF_KEYUP;
        return in;
    };
    auto write=[&](vector<INPUT>& batch){
        std::lock_guard lk(gate);guard(f);
        require(armed && focusOf(f)==field && (!game || unityFocus(f.win)),L"Eingabefeld gewechselt.");
        require(literal || fieldLayout(field)==layout,L"Tastaturlayout gewechselt.");
        checkRecipient(f,field,p);
        require(!reviewStop || WaitForSingleObject(reviewStop,0)==WAIT_TIMEOUT,
                L"Lokale Texteingabe abgebrochen.");
        UINT n=SendInput(UINT(batch.size()),batch.data(),sizeof(INPUT));
        if(n!=batch.size()){
            skyuse_input::releaseOutstanding(batch.size(),n,literal,[&](size_t i){
                auto up=batch[i];up.ki.dwFlags|=KEYEVENTF_KEYUP;SendInput(1,&up,sizeof(INPUT));
            });
            abortInput();require(false,L"Windows hat die Tastatureingabe blockiert. Ziel auf gleicher Berechtigungsstufe öffnen.");
        }
        batch.clear();
    };
    vector<INPUT> batch;
    if(p.HasKey(L"text")){
        auto text=p.GetNamedString(L"text");
        std::wstring_view units(text.c_str(),text.size());
        require(skyuse_input::validText(units),L"Ungültiger Text. Nur druckbare Zeichen und vollständige Unicode-Paare.");
        wchar_t fieldClass[128]{};
        GetClassNameW(field,fieldClass,128);
        const bool richEdit=!_wcsnicmp(fieldClass,L"richedit",8);
        skyuse_input::LiteralCadence cadence;
        const auto targetThread=GetWindowThreadProcessId(field,nullptr);
        const bool reviewed=p.HasKey(L"reviewed_field");
        double recheck=now()+100;
        batch.reserve(4);
        for(size_t i=0;i<units.size();){
            // A scalar is indivisible, even for supplementary Unicode characters.
            const auto count=skyuse_input::unitSize(units,i);
            for(size_t j=0;j<count;++j){
                auto c=units[i++];
                batch.push_back(packet(c,false,true));batch.push_back(packet(c,true,true));
            }
            if(now()>=recheck){checkEditable(false);recheck=now()+100;}
            write(batch); // Every scalar is gated against the original foreground and focused HWND.
            if(i<units.size()){
                // Modern Notepad's RichEdit can lose characters from fast Unicode packets.
                // Never hold the input guard while the editor catches up.
                GUITHREADINFO info{sizeof(info)};
                const bool caret=reviewed && targetThread && GetGUIThreadInfo(targetThread,&info)
                    && info.hwndFocus==field && info.hwndCaret==field;
                const auto pause=reviewed?cadence.delay(richEdit,caret,info.rcCaret.left,info.rcCaret.top)
                                          :(richEdit?15u:0u);
                if(pause && reviewStop)
                    require(WaitForSingleObject(reviewStop,pause)==WAIT_TIMEOUT,L"Lokale Texteingabe abgebrochen.");
                else if(pause)Sleep(pause);
                else SwitchToThread();
            }
        }
    }else{
        auto codes=p.GetNamedArray(L"codes");
        require(codes.Size() && codes.Size()<=3,L"Ungültige Tastenkombination.");
        for(uint32_t i=0;i<codes.Size();i++)batch.push_back(packet(WORD(codes.GetNumberAt(i)),false,false));
        for(uint32_t i=codes.Size();i;i--)batch.push_back(packet(WORD(codes.GetNumberAt(i-1)),true,false));
    }
    if(!batch.empty())write(batch);
}
void init(){
    static thread_local bool ready=false;
    if(!ready){SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        init_apartment(apartment_type::multi_threaded);ready=true;}
}
#include "hosted_view.h"
#include "draft_access.h"
extern "C" __declspec(dllexport) int __stdcall sky_watch(int stop){
    // Watchdog and observer threads can poll before their first sky_frame().
    // A DPI-virtualized GetPhysicalCursorPos would look like manual takeover.
    struct PhysicalCoordinates {
        DPI_AWARENESS_CONTEXT previous=SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        ~PhysicalCoordinates(){if(previous)SetThreadDpiAwarenessContext(previous);}
    } coordinates;
    static thread_local double nextDesktopCheck=0;
    bool blocked=false;
    if(!stop && now()>=nextDesktopCheck){
        blocked=desktopState()!=Desktop::Ready;
        nextDesktopCheck=now()+180;
    }
    std::lock_guard lk(gate);
    if(blocked)reason=L"Windows gesperrt oder Desktop inaktiv. Sitzung gestoppt.";
    if(stop || blocked || (feed && interrupted(*feed))) abortInput();
    if(!heldKeys.empty()){
        if(now()>=heldUntil)releaseKeys();
        else {
            GUITHREADINFO info{sizeof(GUITHREADINFO)};
            auto fieldThread=heldField?GetWindowThreadProcessId(heldField,nullptr):0;
            if(!feed || !fieldThread || GetKeyboardLayout(fieldThread)!=heldLayout ||
               !GetGUIThreadInfo(GetWindowThreadProcessId(feed->win,nullptr),&info) ||
               info.hwndFocus!=heldField || (heldGame && !unityFocus(feed->win))){
                reason=L"Tastaturfokus gewechselt.";abortInput();
            }
        }
    }
    return cancelled;
}
extern "C" __declspec(dllexport) int __stdcall sky_frame(unsigned gen,unsigned last,unsigned* packet) noexcept {
    try {
        init();
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);s=feed;}
        if(!s || cancelled)return 0;
        if(s->generation!=gen)last=0;
        {
            std::unique_lock lk(s->lock);
            s->cv.wait_for(lk,70ms,[&]{return s->ended || s->seq>last;});
            if(s->ended || s->seq<=last)return 0;
        }
        unsigned seq=s->scaleFrame(last,packet+2);
        if(!seq || s->ended || cancelled)return 0;
        packet[0]=s->generation;packet[1]=seq;return 1;
    }catch(hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}
// One subscriber to the change grid. The full RGB frame stays on the device.
extern "C" __declspec(dllexport) int __stdcall sky_motion_grid(
        unsigned generation,unsigned after,unsigned* packet,unsigned words) noexcept {
    try {
        init();
        if(!packet || words!=64)return -1;
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);s=feed;}
        if(!s || cancelled)return -1;
        if(s->generation!=generation)after=0;
        {
            std::unique_lock lk(s->lock);
            s->cv.wait_for(lk,70ms,[&]{return s->ended || s->seq>after;});
            if(s->ended || s->seq<=after)return 0;
        }
        const auto started=now();
        unsigned local[64]{};
        auto seq=s->scaleFrame(after,nullptr,nullptr,320,192,nullptr,local+4);
        if(!seq)return 0;
        local[0]=s->generation;local[1]=seq;local[2]=s->warp?2:1;
        local[3]=unsigned(std::clamp((now()-started)*1000.,0.,double(UINT_MAX)));
        std::lock_guard lk(gate);
        if(cancelled)return -1;
        if(s->ended || feed!=s)return 0;
        std::memcpy(packet,local,sizeof(local));
        return 1;
    }catch(hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}
// Timed movement uses the same ownership, clipping, focus and takeover checks
// as dispatch. No JSON allocation per sample and no implicit arm or click.
extern "C" __declspec(dllexport) int __stdcall sky_move_sample(
        unsigned generation,int x,int y,int* physical) noexcept {
    try {
        init();
        if(!generation || !physical)return -1;
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);s=feed;}
        if(!s || cancelled)return -1;
        static const hstring moveKind{L"move"};
        auto pt=sendAt(*s,moveKind,x,y,0,generation);
        physical[0]=pt.x;physical[1]=pt.y;
        return 1;
    }catch(hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}
// In-process CV consumers can reuse a BGRA buffer. The capture, focus checks
// and stop signal are the same as for the normal window stream.
static int readRegion(unsigned generation,unsigned after,int x,int y,int w,int h,int dw,int dh,
        uint8_t* pixels,unsigned capacity,double* age,BYTE* mask,unsigned length,unsigned* path) noexcept {
    try {
        init();
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);s=feed;}
        if(!s || cancelled || generation!=s->generation || !pixels || !age ||
           x<0 || y<0 || w<4 || h<4 || w>s->area.w || h>s->area.h ||
           x>s->area.w-w || y>s->area.h-h || dw<4 || dh<4 || dw>w || dh>h ||
           size_t(dw)*dh*4>capacity || size_t(dw)*dh>36000000)return -1;
        if(mask && (!path || size_t(dw)*dh>skyuse::edges::limit || size_t(dw)*dh!=length ||
           (w==dw && h==dh)))return -1;
        {
            std::unique_lock lk(s->lock);
            s->cv.wait_for(lk,40ms,[&]{return s->ended || s->seq>after;});
            if(s->ended || cancelled)return -1;
            if(s->seq<=after)return 0;
        }
        Box roi{x,y,w,h};
        unsigned id;
        double stamp;
        if(dw==w && dh==h){
            auto im=s->read(roi,pixels);
            id=unsigned(im.seq);stamp=im.timestamp;
        }else{
            s->check();
            id=s->scaleFrame(after,pixels,&roi,dw,dh,&stamp,nullptr,mask,path);
            if(!id)return 0;
            if(mask)s->check();
        }
        {std::lock_guard lk(gate);if(cancelled || feed!=s || s->ended)return -1;}
        *age=now()-stamp;
        return int(id);
    }catch(...){return -1;}
}
extern "C" __declspec(dllexport) int __stdcall sky_region_scaled(unsigned generation,unsigned after,
        int x,int y,int w,int h,int dw,int dh,uint8_t* pixels,unsigned capacity,double* age) noexcept {
    return readRegion(generation,after,x,y,w,h,dw,dh,pixels,capacity,age,nullptr,0,nullptr);
}
extern "C" __declspec(dllexport) int __stdcall sky_region_layout(unsigned generation,unsigned after,
        int x,int y,int w,int h,int dw,int dh,uint8_t* pixels,unsigned capacity,double* age,
        BYTE* mask,unsigned length,unsigned* path) noexcept {
    if(!mask || !path || !pixels || !age)return -1;
    *path=0;
    return readRegion(generation,after,x,y,w,h,dw,dh,pixels,capacity,age,mask,length,path);
}
// No new capture permission. Only consume an existing feed with matching generation.
extern "C" __declspec(dllexport) int __stdcall sky_region_nv12(unsigned generation,unsigned after,
        int x,int y,int w,int h,int dw,int dh,uint8_t* pixels,unsigned capacity,double* age,
        unsigned* path) noexcept {
    try {
        init();
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);s=feed;}
        if(!s || cancelled || generation!=s->generation || !pixels || !age || !path ||
           x<0 || y<0 || w<4 || h<4 || w>s->area.w || h>s->area.h ||
           x>s->area.w-w || y>s->area.h-h || dw<4 || dh<4 || dw>w || dh>h ||
           skyuse::video::frame_bytes(dw,dh)>capacity)return -1;
        *path=0;
        s->check();
        unsigned id=0;
        double stamp=0;
        if(!s->warp){
            std::lock_guard gl(s->gpu);
            try{
                {
                    std::lock_guard lk(s->lock);
                    if(s->ended || cancelled)return -1;
                    if(!s->latest || s->seq<=after)return 0;
                    auto access=s->latest.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
                    com_ptr<ID3D11Texture2D> texture;
                    check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),texture.put_void()));
                    s->videoProcessor.render(s->context.get(),texture.get(),x,y,
                        {unsigned(w),unsigned(h),unsigned(dw),unsigned(dh)});
                    stamp=s->stamp;id=unsigned(s->seq);
                }
                s->videoProcessor.read(s->context.get(),pixels,capacity);
                *path=1;
            }catch(hresult_error const& ex){
                if(ex.code()!=DXGI_ERROR_UNSUPPORTED && ex.code()!=E_NOINTERFACE && ex.code()!=E_NOTIMPL)throw;
                id=0;
            }
        }
        if(!id){
            // Only a missing video feature can fall back. Never retry a denied or lost device.
            vector<uint8_t> bgra(size_t(dw)*dh*4);
            Box roi{x,y,w,h};
            id=s->scaleFrame(after,bgra.data(),&roi,dw,dh,&stamp);
            if(!id)return 0;
            skyuse::video::convert(bgra.data(),dw*4,dw,dh,pixels,capacity);
            *path=s->warp?3:2;
        }
        s->check();
        {std::lock_guard lk(gate);if(cancelled || feed!=s || s->ended)return -1;}
        *age=now()-stamp;
        return int(id);
    }catch(hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}
extern "C" __declspec(dllexport) int __stdcall sky_region(unsigned generation,unsigned after,
        int x,int y,int w,int h,uint8_t* pixels,unsigned capacity,double* age) noexcept {
    return sky_region_scaled(generation,after,x,y,w,h,w,h,pixels,capacity,age);
}
#include "video_channel.h"
#include "display_duplication.h"
IO dispatch(IO const& p){
    auto cmd=p.GetNamedString(L"cmd");
    if(cmd==L"border_access"){
        IO r;r.Insert(L"permission",str(borderPermission()));return r;
    }
    if(cmd==L"desktop"){
        IO r;auto state=desktopState();
        r.Insert(L"desktop",str(state==Desktop::Ready?L"interactive":state==Desktop::Locked?L"locked":L"unavailable"));
        return r;
    }
    if(cmd==L"hosted_labels")return hosted_view::query(p);
    if(cmd==L"access_check"){
        auto win=reinterpret_cast<HWND>(uintptr_t(p.GetNamedNumber(L"hwnd")));
        DWORD pid=DWORD(p.GetNamedNumber(L"pid"));
        require(owner(win)==pid && desktopState()==Desktop::Ready,L"Fenster nicht bereit.");
        checkInputAccess(pid);
        IO r;r.Insert(L"allowed",flag(true));return r;
    }
    if(cmd==L"open"){
        require(!feed,L"Es läuft bereits ein Stream.");
        auto s=std::make_shared<Feed>();
        try{s->open(p);} catch(...){s->close();throw;}
        std::lock_guard lk(gate);s->generation=++generations;feed=s;cancelled=false;reason=L"Sitzung angehalten.";return s->stats();
    }
    if(cmd==L"close"){
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);release();s=std::exchange(feed,nullptr);}
        if(s)s->close();return IO{};
    }
    if(cmd==L"stats" && p.GetNamedBoolean(L"after_move",false)){
        std::lock_guard lk(gate);
        require(feed && feed->generation==p.GetNamedNumber(L"generation"),L"Fensteraufnahme gewechselt.");
        require(armed && !dragging,L"Zeigerbewegung nicht freigegeben.");
        guard(*feed);
        require(expected.x-feed->area.x==p.GetNamedNumber(L"x") &&
                expected.y-feed->area.y==p.GetNamedNumber(L"y"),L"Zeigerziel nicht bestätigt.");
        return feed->stats(true);
    }
    require(bool(feed),L"Kein Stream.");auto& f=*feed;
    if(cmd==L"disarm"){std::lock_guard lk(gate);release();return IO{};}
    require(!cancelled,reason.load());
    if(cmd==L"stats")return f.stats();
    if(cmd==L"key_recipient"){
        // A private, process-local equality check. Never returned via MCP.
        checkDesktop();
        std::lock_guard lk(gate);
        guard(f);
        require(!armed && GetForegroundWindow()==f.win,L"Tastaturziel ist nicht aktiv.");
        IO r;r.Insert(L"binding",str(keyRecipient(f,focusOf(f))));return r;
    }
    if(cmd==L"switch"){
        bool apply=p.GetNamedBoolean(L"activate",false);
        POINT old{};
        {
            std::lock_guard lk(gate);
            guard(f);require(!dragging && GetPhysicalCursorPos(&old),L"Fensterwechsel derzeit nicht möglich.");
            release();
        }
        auto next=std::make_shared<Feed>();
        try{
            next->open(p);
            std::lock_guard lk(gate);
            require(!cancelled,L"Fensterwechsel abgebrochen.");
            if(apply){
                expected=old;armed=true;
                guard(*next);
            }
            next->generation=++generations;
            std::swap(next,feed);
        }catch(...){next->close();throw;}
        next->close();
        return feed->stats();
    }
    if(cmd==L"wait"){f.wait(num(p,L"after"),num(p,L"ms"));return f.stats();}
    if(cmd==L"arm"){
        checkDesktop();
        checkInputAccess(f.pid);
        std::lock_guard lk(gate);
        require(GetForegroundWindow()==f.win && GetPhysicalCursorPos(&expected),L"Zielfenster ist nicht im Vordergrund.");
        armed=true;guard(f);return IO{};
    }
    if(cmd==L"motion_origin"){
        // Private to the running controller. Never expose a position outside this target.
        std::lock_guard lk(gate);
        require(armed && !dragging,L"Zeigerbewegung nicht freigegeben.");
        guard(f);
        IO r;
        RECT clip{};
        int x=expected.x-f.area.x,y=expected.y-f.area.y;
        if(x>=0 && y>=0 && x<f.area.w && y<f.area.h &&
           GetAncestor(WindowFromPoint(expected),GA_ROOT)==f.win &&
           GetClipCursor(&clip) && clip.right-clip.left>1 && clip.bottom-clip.top>1){
            Arr at; at.Append(val(x));at.Append(val(y));r.Insert(L"local",at);
        }
        return r;
    }
    if(cmd==L"send"){
        // Only the in-process indicator consumes these verified physical pixels.
        auto pt=sendAt(f,p.GetNamedString(L"kind"),num(p,L"x",-1),num(p,L"y",-1),p.GetNamedNumber(L"ticks",0));
        Arr at; at.Append(val(pt.x)); at.Append(val(pt.y));
        IO r=p.GetNamedString(L"kind")==L"move"?IO{}:f.inputReceipt();
        r.Insert(L"pointer",at); return r;
    }
    if(cmd==L"keyboard"){keyboard(f,p);return f.inputReceipt();}
    if(cmd==L"look"){look(f,p);return f.inputReceipt();}
    if(cmd==L"chord"){chord(f,p);return f.inputReceipt();}
    if(cmd==L"match")return matchPatch(f,p);
    if(cmd==L"lead")return safeLead(f,p);
    if(cmd==L"compare")return compare(f,num(p,L"x"),num(p,L"y"),num(p,L"radius",38));
    auto b=f.region(p);
    if(cmd==L"controls"){f.check();return controls(f,b);}
    if(cmd==L"color"){
        RECT clip{};POINT cursor{};
        bool reticle=b.w==4 && b.h==4 && GetClipCursor(&clip) && GetPhysicalCursorPos(&cursor) &&
            skyuse_input::pinnedAxis(clip.left,clip.right,f.area.cx(),cursor.x,b.cx()+f.area.x) &&
            skyuse_input::pinnedAxis(clip.top,clip.bottom,f.area.cy(),cursor.y,b.cy()+f.area.y) &&
            unityFocus(f.win);
        auto im=f.read(b);auto r=color(im,num(p,L"rgb"),num(p,L"tolerance",16),reticle);
        r.Insert(L"frame",val(double(im.seq)));r.Insert(L"timestamp",val(im.timestamp));return r;
    }
    if(cmd==L"forget"){f.pinned={};return IO{};}
    if(cmd==L"vision" && p.GetNamedBoolean(L"marks",false)){
        require(p.HasKey(L"region") && b.w>=8 && b.h>=8 && size_t(b.w)*b.h<=4000000 &&
                (b.w!=f.area.w || b.h!=f.area.h),L"Markierungen benötigen einen Teilausschnitt.");
        require(GetForegroundWindow()==f.win,L"Vorschau nur im aktiven Zielfenster.");
        // One private, immutable crop. OCR must never read a newer frame or
        // contribute an image to the comparison pin used for input.
        auto const im=f.read(b);
        auto r=encode(im,1024);
        auto text=recognize(im);
        f.check();
        require(!cancelled && GetForegroundWindow()==f.win,L"Vorschau unterbrochen.");
        r.Insert(L"mark_targets",text.GetNamedArray(L"targets"));
        r.Insert(L"frame",val(double(im.seq)));return r;
    }
    if(cmd==L"pin"||cmd==L"ocr"||cmd==L"vision"){
        f.pinned=f.read(b);IO r;
        if(cmd==L"ocr")r=recognize(f.pinned);
        if(cmd==L"vision")r=encode(f.pinned,num(p,L"size",960));
        r.Insert(L"frame",val(double(f.pinned.seq)));return r;
    }
    throw hresult_invalid_argument(L"Unbekannter Befehl.");
}
extern "C" __declspec(dllexport) wchar_t const* __stdcall sky_call(wchar_t const* json) noexcept {
    thread_local wstring result;
    try{init();result=dispatch(IO::Parse(json)).Stringify().c_str();}
    catch(hresult_error const& ex){
        IO err;err.Insert(L"error",str(ex.message()));err.Insert(L"hresult",val(int(ex.code())));
        result=err.Stringify().c_str();
    }catch(...){result=LR"({"error":"Native Liveverarbeitung fehlgeschlagen."})";}
    return result.c_str();
}
