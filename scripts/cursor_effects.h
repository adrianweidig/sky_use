// An isolated D3D11 cursor sprite. Nothing here opens a capture or posts input.
#pragma once
#include <dcomp.h>
#include <dxgi.h>
#include <winrt/base.h>
#include <cursor_vertex.h>
#include <cursor_pixel.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include "graphics_device.h"

#pragma comment(lib,"dcomp.lib")
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"user32.lib")

namespace skyuse::cursor {
using winrt::com_ptr;
// WinRT's default diagnostic otherwise embeds the build directory.
inline void check_hresult(HRESULT result){winrt::check_hresult(result,{});}

struct alignas(16) Style {
    float edge, phase, pressed, opacity;
    float blue, rings, segments, reserved;
    float trail[5][4]; // x, y, start strength, end strength

    bool valid(unsigned size) const noexcept {
        auto unit=[](float v){return v>=0 && v<=1;};
        auto whole=[](float v,float hi){return v>=0 && v<=hi && std::floor(v)==v;};
        if(edge!=static_cast<float>(size) || !unit(phase) || !whole(pressed,1) || !unit(opacity)
            || !whole(blue,1) || !whole(rings,2) || !whole(segments,5) || reserved!=0)return false;
        for(auto const& line:trail){
            if(!(std::abs(line[0])<=edge && std::abs(line[1])<=edge && unit(line[2]) && unit(line[3])))return false;
        }
        return true;
    }
};
static_assert(sizeof(Style)==112);

inline void demand(bool ok,HRESULT error=E_INVALIDARG){
    if(!ok)check_hresult(error);
}

inline bool ownedSurface(HWND window) noexcept {
    DWORD pid=0;
    const auto thread=GetWindowThreadProcessId(window,&pid);
    constexpr LONG_PTR required=WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW;
    return pid==GetCurrentProcessId() && thread==GetCurrentThreadId()
        && (GetWindowLongPtrW(window,GWL_EXSTYLE)&required)==required;
}

class Renderer {
    unsigned edge_{};
    com_ptr<ID3D11Device> device_;
    com_ptr<ID3D11DeviceContext> context_;
    com_ptr<ID3D11VertexShader> vertex_;
    com_ptr<ID3D11PixelShader> pixel_;
    com_ptr<ID3D11Buffer> constants_;
    com_ptr<ID3D11ShaderResourceView> atlas_;
    com_ptr<ID3D11Texture2D> texture_,staging_;
    com_ptr<ID3D11RenderTargetView> view_;
    com_ptr<IDCompositionDevice> compositor_;
    com_ptr<IDCompositionVisual> visual_;
    com_ptr<IDCompositionSurface> surface_;
    com_ptr<IDCompositionTarget> target_;
    HWND window_{};
public:
    void open(unsigned edge,const void* bytes,unsigned capacity,D3D_DRIVER_TYPE driver){
        demand(!device_ && edge>=32 && edge<=512 && !(edge%2) && bytes && capacity==edge*edge*8);
        edge_=edge;
        check_hresult(skyuse::create_device(driver,device_,context_));
        check_hresult(device_->CreateVertexShader(cursor_vertex,sizeof(cursor_vertex),nullptr,vertex_.put()));
        check_hresult(device_->CreatePixelShader(cursor_pixel,sizeof(cursor_pixel),nullptr,pixel_.put()));
        D3D11_BUFFER_DESC cb{};
        cb.ByteWidth=sizeof(Style);cb.Usage=D3D11_USAGE_DEFAULT;cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        check_hresult(device_->CreateBuffer(&cb,nullptr,constants_.put()));
        D3D11_TEXTURE2D_DESC td{};
        td.Width=edge;td.Height=edge*2;td.MipLevels=td.ArraySize=1;
        td.Format=DXGI_FORMAT_B8G8R8A8_UNORM;td.SampleDesc.Count=1;
        td.Usage=D3D11_USAGE_IMMUTABLE;td.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA init{bytes,edge*4,0};
        com_ptr<ID3D11Texture2D> atlas;
        check_hresult(device_->CreateTexture2D(&td,&init,atlas.put()));
        check_hresult(device_->CreateShaderResourceView(atlas.get(),nullptr,atlas_.put()));
        td.Height=edge;td.Usage=D3D11_USAGE_DEFAULT;td.BindFlags=D3D11_BIND_RENDER_TARGET;
        check_hresult(device_->CreateTexture2D(&td,nullptr,texture_.put()));
        check_hresult(device_->CreateRenderTargetView(texture_.get(),nullptr,view_.put()));
        auto srv=atlas_.get();
        auto constants=constants_.get();
        context_->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        context_->VSSetShader(vertex_.get(),nullptr,0);
        context_->PSSetShader(pixel_.get(),nullptr,0);
        context_->PSSetShaderResources(0,1,&srv);
        context_->PSSetConstantBuffers(0,1,&constants);
        D3D11_VIEWPORT viewport{0,0,float(edge),float(edge),0,1};
        context_->RSSetViewports(1,&viewport);
    }

    // A null target is valid only for the off-screen compositor fixture.
    void composition(HWND window){
        demand(device_ && !compositor_);
        if(window)demand(ownedSurface(window),E_ACCESSDENIED);
        auto dxgi=device_.as<IDXGIDevice>();
        check_hresult(DCompositionCreateDevice(dxgi.get(),__uuidof(IDCompositionDevice),compositor_.put_void()));
        check_hresult(compositor_->CreateSurface(edge_,edge_,DXGI_FORMAT_B8G8R8A8_UNORM,
                                                  DXGI_ALPHA_MODE_PREMULTIPLIED,surface_.put()));
        check_hresult(compositor_->CreateVisual(visual_.put()));
        check_hresult(visual_->SetContent(surface_.get()));
        if(window){
            check_hresult(compositor_->CreateTargetForHwnd(window,TRUE,target_.put()));
            check_hresult(target_->SetRoot(visual_.get()));
        }
        window_=window;
    }

    void draw(Style const& values){
        demand(device_ && values.valid(edge_));
        context_->UpdateSubresource(constants_.get(),0,nullptr,&values,0,0);
        auto target=view_.get();
        context_->OMSetRenderTargets(1,&target,nullptr);
        context_->Draw(3,0);
        context_->OMSetRenderTargets(0,nullptr,nullptr);
        check_hresult(device_->GetDeviceRemovedReason());
    }

    void read(void* output,unsigned capacity){
        demand(device_ && output && capacity==edge_*edge_*4);
        if(!staging_){
            D3D11_TEXTURE2D_DESC td{};
            texture_->GetDesc(&td);td.Usage=D3D11_USAGE_STAGING;td.BindFlags=0;
            td.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
            check_hresult(device_->CreateTexture2D(&td,nullptr,staging_.put()));
        }
        context_->CopyResource(staging_.get(),texture_.get());
        D3D11_MAPPED_SUBRESOURCE mapped{};
        check_hresult(context_->Map(staging_.get(),0,D3D11_MAP_READ,0,&mapped));
        const auto row=edge_*4;
        for(unsigned y=0;y<edge_;++y){
            std::memcpy(static_cast<uint8_t*>(output)+y*row,
                        static_cast<const uint8_t*>(mapped.pData)+y*mapped.RowPitch,row);
        }
        context_->Unmap(staging_.get(),0);
    }

    bool bound() const noexcept {return window_!=nullptr;}

    void publish(){
        demand(surface_ && compositor_);
        if(window_)demand(ownedSurface(window_),E_ACCESSDENIED);
        POINT offset{};
        com_ptr<IDXGISurface> surface;
        check_hresult(surface_->BeginDraw(nullptr,__uuidof(IDXGISurface),surface.put_void(),&offset));
        try{
            auto out=surface.as<ID3D11Texture2D>();
            D3D11_TEXTURE2D_DESC desc{};
            out->GetDesc(&desc);
            demand(offset.x>=0 && offset.y>=0 && desc.Width>=edge_ && desc.Height>=edge_
                   && unsigned(offset.x)<=desc.Width-edge_ && unsigned(offset.y)<=desc.Height-edge_
                   && desc.Format==DXGI_FORMAT_B8G8R8A8_UNORM,E_BOUNDS);
            context_->CopySubresourceRegion(out.get(),0,UINT(offset.x),UINT(offset.y),0,
                                            texture_.get(),0,nullptr);
            check_hresult(device_->GetDeviceRemovedReason());
        }catch(...){
            surface=nullptr;
            surface_->EndDraw();
            throw;
        }
        surface=nullptr;
        check_hresult(surface_->EndDraw());
        check_hresult(compositor_->Commit());
    }

    void finish(){
        if(compositor_)check_hresult(compositor_->WaitForCommitCompletion());
        check_hresult(device_->GetDeviceRemovedReason());
    }

    ~Renderer(){
        if(target_){
            target_->SetRoot(nullptr);
            compositor_->Commit();
        }
    }
};
}
