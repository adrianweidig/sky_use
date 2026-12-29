// Single-thread, offscreen D3D11 scene benchmark. The caller supplies two
// packed previews. Reuse downscale.h, layout_scale.h and edge_mask_shader.h
// from the stream build. No upload or source generation in the read loop.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <vector>
#include <downscale.h>
#include <layout_scale.h>
#include "../scripts/edge_compute.h"
#include "../scripts/graphics_device.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"oleaut32.lib")

namespace {
using winrt::com_ptr;
using skyuse::edges::check;
struct Layout {
    float x,y,sourceW,sourceH;
    UINT width,height,bgra,reserved;
};
static_assert(sizeof(Layout)==32);

struct Scene {
    const UINT w,h,n;
    Scene(UINT width,UINT height):w(width),h(height),n(w*h) {}
    DWORD owner=GetCurrentThreadId();
    LUID adapterId{};
    bool pending=false;
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> ctx;
    com_ptr<ID3D11Buffer> output,staging;
    com_ptr<ID3D11UnorderedAccessView> writer;

    com_ptr<ID3D11ShaderResourceView> source[2];
    com_ptr<ID3D11ComputeShader> scale,fused;

    // Duplicate the source exactly at the four sample locations. The view
    // retains the immutable texture. Nothing retains the caller's memory.
    void upload(UINT index,const BYTE* preview) {
        std::vector<UINT> src(4*n);
        for(UINT y=0;y<h;++y)for(UINT x=0;x<w;++x) {
            const BYTE* p=preview+4*(y*w+x);
            const UINT color=UINT(p[0])|(UINT(p[1])<<8)|(UINT(p[2])<<16)|0xff000000u;
            const UINT i=4*y*w+2*x;
            src[i]=src[i+1]=src[i+2*w]=src[i+2*w+1]=color;
        }
        D3D11_TEXTURE2D_DESC t{};
        t.Width=2*w;t.Height=2*h;t.MipLevels=t.ArraySize=t.SampleDesc.Count=1;
        t.Format=DXGI_FORMAT_B8G8R8A8_UNORM;t.Usage=D3D11_USAGE_IMMUTABLE;
        t.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA pixels{src.data(),8*w,0};
        com_ptr<ID3D11Texture2D> texture;
        check(device->CreateTexture2D(&t,&pixels,texture.put()));
        check(device->CreateShaderResourceView(texture.get(),nullptr,source[index].put()));
    }

    void open(const BYTE* start,const BYTE* proof) {
        check(skyuse::create_device(D3D_DRIVER_TYPE_HARDWARE,device,ctx));
        com_ptr<IDXGIAdapter> adapter;
        check(device.as<IDXGIDevice>()->GetAdapter(adapter.put()));
        DXGI_ADAPTER_DESC1 desc{};
        check(adapter.as<IDXGIAdapter1>()->GetDesc1(&desc));
        check(skyuse::edges::suitable(desc)?S_OK:DXGI_ERROR_UNSUPPORTED);
        adapterId=desc.AdapterLuid;

        upload(0,start);
        upload(1,proof);

        D3D11_SAMPLER_DESC settings{};
        settings.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        settings.AddressU=settings.AddressV=settings.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        settings.MaxLOD=D3D11_FLOAT32_MAX;settings.ComparisonFunc=D3D11_COMPARISON_NEVER;
        com_ptr<ID3D11SamplerState> sampler;
        check(device->CreateSamplerState(&settings,sampler.put()));
        check(device->CreateComputeShader(scaled_shader,sizeof(scaled_shader),nullptr,scale.put()));
        check(device->CreateComputeShader(layout_shader,sizeof(layout_shader),nullptr,fused.put()));

        const Layout layout{0,0,float(2*w),float(2*h),w,h,1,0};
        D3D11_BUFFER_DESC b{};
        b.ByteWidth=sizeof(Layout);b.Usage=D3D11_USAGE_IMMUTABLE;b.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        D3D11_SUBRESOURCE_DATA params{&layout,0,0};
        com_ptr<ID3D11Buffer> constants;
        check(device->CreateBuffer(&b,&params,constants.put()));
        b.ByteWidth=n*4;b.Usage=D3D11_USAGE_DEFAULT;b.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
        b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;b.StructureByteStride=4;
        check(device->CreateBuffer(&b,nullptr,output.put()));
        D3D11_UNORDERED_ACCESS_VIEW_DESC view{};
        view.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;view.Buffer.NumElements=n;
        check(device->CreateUnorderedAccessView(output.get(),&view,writer.put()));
        b.Usage=D3D11_USAGE_STAGING;b.BindFlags=0;b.MiscFlags=0;b.StructureByteStride=0;
        b.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        check(device->CreateBuffer(&b,nullptr,staging.put()));

        // The immediate context retains the sampler and constant buffer.
        auto sm=sampler.get();auto cb=constants.get();
        ctx->CSSetSamplers(0,1,&sm);
        ctx->CSSetConstantBuffers(0,1,&cb);
    }

    void dispatch(UINT index,UINT path) {
        auto srv=source[index].get();
        ctx->CSSetShader(path==2?fused.get():scale.get(),nullptr,0);
        ctx->CSSetShaderResources(0,1,&srv);
        auto dst=writer.get();
        ctx->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
        ctx->Dispatch((w+7)/8,(h+7)/8,1);
        dst=nullptr;
        ctx->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
        ctx->CopyResource(staging.get(),output.get());
    }

    void receive(BYTE* pixels) {
        D3D11_MAPPED_SUBRESOURCE mapped{};
        check(ctx->Map(staging.get(),0,D3D11_MAP_READ,0,&mapped));
        std::memcpy(pixels,mapped.pData,4*n);
        ctx->Unmap(staging.get(),0);
    }

    void read(UINT index,UINT path,BYTE* pixels,BYTE* mask) {
        dispatch(index,path);
        receive(pixels);
        if(path==1)skyuse::edges::cpu(w,h,pixels,mask);
        // Keep the original fourth byte in the fused readback.
        if(path==2)skyuse::edges::unpack(n,pixels,mask);
    }
};

// Call close on the opening thread before unloading the DLL.
Scene* active=nullptr;
}

extern "C" __declspec(dllexport) int __cdecl sky_scene_open(
        UINT w,UINT h,const BYTE* start,const BYTE* proof) noexcept try {
    if(active)return 1;
    if(!start || !proof || !((w==640 && h==384) || (w==1024 && h==640)))return 2;
    auto candidate=std::make_unique<Scene>(w,h);
    candidate->open(start,proof);
    active=candidate.release();
    return 0;
} catch(const winrt::hresult_error& e) {return int(e.code());}
  catch(...) {return 3;}

// Provide 4*w*h bytes for pixels and a separate w*h bytes for mask (paths 1,2).
extern "C" __declspec(dllexport) int __cdecl sky_scene_read(
        UINT index,UINT path,BYTE* pixels,BYTE* mask) noexcept try {
    if(!active || active->owner!=GetCurrentThreadId())return 1;
    if(active->pending || index>1 || path>2 || !pixels || (path==0)!=(mask==nullptr))return 2;
    active->read(index,path,pixels,mask);
    return 0;
} catch(const winrt::hresult_error& e) {return int(e.code());}
  catch(...) {return 3;}

// Test-only interop. Borrow the offscreen output for registration on the
// matching CUDA adapter. Unregister it before closing this synthetic scene.
extern "C" __declspec(dllexport) void* __cdecl sky_scene_buffer(const LUID* id) noexcept {
    if(!active || active->owner!=GetCurrentThreadId() || !id || active->pending ||
       (!id->LowPart && !id->HighPart) || id->LowPart!=active->adapterId.LowPart ||
       id->HighPart!=active->adapterId.HighPart)return nullptr;
    return active->output.get();
}

extern "C" __declspec(dllexport) int __cdecl sky_scene_begin(UINT index) noexcept try {
    if(!active || active->owner!=GetCurrentThreadId() || active->pending || index>1)return 1;
    active->dispatch(index,0);
    active->pending=true;
    return 0;
} catch(...) {return 2;}

extern "C" __declspec(dllexport) int __cdecl sky_scene_receive(BYTE* pixels,UINT bytes) noexcept try {
    if(!active || active->owner!=GetCurrentThreadId() || !active->pending ||
       !pixels || bytes!=4*active->n)return 1;
    active->receive(pixels);
    active->pending=false;
    return 0;
} catch(...) {return 2;}

extern "C" __declspec(dllexport) void __cdecl sky_scene_close() noexcept {
    if(active && active->owner==GetCurrentThreadId()) {
        delete active;
        active=nullptr;
    }
}
