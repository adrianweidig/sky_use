#pragma once
// GPU copy and transform of one explicit monitor surface. This class has no
// desktop access, monitor enumeration, OS input or pixel history.
#include <d3d11.h>
#include <dxgi1_2.h>
#include <winrt/base.h>
#include <display_scale_shader.h>
#include <cstdint>
#include <cstring>
#include <utility>

namespace skyuse::display {
using winrt::com_ptr;
inline void checked(HRESULT hr) { winrt::check_hresult(hr,{}); }
inline void valid(bool ok) { if(!ok)checked(E_INVALIDARG); }

struct FrameSize {
    unsigned width,height;
    bool operator==(FrameSize const&) const = default;
    unsigned bytes() const {
        valid(width && height && width<=16384 && height<=16384 &&
              std::uint64_t(width)*height<=36000000);
        return width*height*4;
    }
    FrameSize rotated(unsigned quarters) const {
        valid(quarters<=3);
        return (quarters&1)?FrameSize{height,width}:*this;
    }
};

inline bool matches(DXGI_OUTPUT_DESC const& desc, HMONITOR monitor, RECT rect) {
    auto p=desc.DesktopCoordinates;
    return monitor && desc.AttachedToDesktop && desc.Monitor==monitor &&
           p.left==rect.left && p.right==rect.right && p.bottom==rect.bottom && p.top==rect.top;
}

class Surface {
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    com_ptr<ID3D11ComputeShader> shader;
    com_ptr<ID3D11SamplerState> sampler;
    com_ptr<ID3D11Buffer> constants;
    com_ptr<ID3D11Texture2D> texture;
    com_ptr<ID3D11ShaderResourceView> source;
    FrameSize original{};
    struct Readback {
        FrameSize size{};
        com_ptr<ID3D11Texture2D> output,cpu;
        com_ptr<ID3D11UnorderedAccessView> dest;
    } area;

    void resize(FrameSize size) {
        if(size==area.size)return;
        Readback next;
        next.size=size;
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width=size.width;desc.Height=size.height;
        desc.Format=DXGI_FORMAT_R32_UINT;
        desc.ArraySize=desc.MipLevels=desc.SampleDesc.Count=1;
        desc.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
        checked(device->CreateTexture2D(&desc,nullptr,next.output.put()));
        checked(device->CreateUnorderedAccessView(next.output.get(),nullptr,next.dest.put()));
        desc.BindFlags=0;desc.Usage=D3D11_USAGE_STAGING;desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        checked(device->CreateTexture2D(&desc,nullptr,next.cpu.put()));
        area=std::move(next);
    }
public:
    bool available() const { return bool(texture); }

    void open(com_ptr<ID3D11Device> const& gpu, com_ptr<ID3D11DeviceContext> const& ctx) {
        valid(gpu && ctx && !device);
        device=gpu;context=ctx;
        checked(device->CreateComputeShader(display_scale_shader,sizeof(display_scale_shader),nullptr,shader.put()));
        D3D11_SAMPLER_DESC sample{};
        sample.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        sample.AddressU=sample.AddressV=sample.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        sample.MaxLOD=D3D11_FLOAT32_MAX;sample.ComparisonFunc=D3D11_COMPARISON_NEVER;
        checked(device->CreateSamplerState(&sample,sampler.put()));
        D3D11_BUFFER_DESC b{};b.ByteWidth=16;b.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        checked(device->CreateBuffer(&b,nullptr,constants.put()));
    }

    void copy(ID3D11Texture2D* incoming, FrameSize expected, unsigned quarters) {
        valid(device && incoming);
        expected.bytes();
        D3D11_TEXTURE2D_DESC d{};incoming->GetDesc(&d);
        FrameSize actual{d.Width,d.Height};
        valid(actual.rotated(quarters)==expected && d.Format==DXGI_FORMAT_B8G8R8A8_UNORM &&
              d.ArraySize==1 && d.MipLevels==1 && d.SampleDesc.Count==1);
        if(!texture) {
            d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;
            d.CPUAccessFlags=d.MiscFlags=0;
            checked(device->CreateTexture2D(&d,nullptr,texture.put()));
            checked(device->CreateShaderResourceView(texture.get(),nullptr,source.put()));
            original=actual;
        }
        valid(original==actual);
        context->CopyResource(texture.get(),incoming);
    }

    void read(FrameSize size, unsigned quarters, void* output, unsigned capacity) {
        auto layout=original.rotated(quarters);
        valid(texture && source && output && size.bytes()<=capacity &&
              size.width<=layout.width && size.height<=layout.height);
        resize(size);
        unsigned p[4]={size.width,size.height,quarters,0};
        auto cb=constants.get();
        context->UpdateSubresource(cb,0,nullptr,p,0,0);
        auto dst=area.dest.get();
        auto src=source.get();
        auto filter=sampler.get();
        context->CSSetConstantBuffers(0,1,&cb);
        context->CSSetSamplers(0,1,&filter);
        context->CSSetShader(shader.get(),nullptr,0);
        context->CSSetShaderResources(0,1,&src);
        context->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
        context->Dispatch((size.width+7)/8,(size.height+7)/8,1);
        src=nullptr;dst=nullptr;
        context->CSSetShaderResources(0,1,&src);
        context->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
        context->CopyResource(area.cpu.get(),area.output.get());
        D3D11_MAPPED_SUBRESOURCE map{};
        checked(context->Map(area.cpu.get(),0,D3D11_MAP_READ,0,&map));
        for(unsigned row=0;row<size.height;++row)
            std::memcpy(static_cast<char*>(output)+size_t(row)*size.width*4,
                        static_cast<char*>(map.pData)+size_t(row)*map.RowPitch,size.width*4);
        context->Unmap(area.cpu.get(),0);
    }
};

// The caller decides which device and indicator are authorized. Do not retain
// resources from AcquireNextFrame after this operation, including on failure.
template<class Source, class Consumer>
bool acquire(Source& source, bool havePrevious, Consumer consume) {
    DXGI_OUTDUPL_FRAME_INFO frame{};
    com_ptr<IDXGIResource> resource;
    HRESULT result=source.AcquireNextFrame(havePrevious?0:250,&frame,resource.put());
    if(result==DXGI_ERROR_WAIT_TIMEOUT)return false;
    checked(result);
    try {
        if(frame.ProtectedContentMaskedOut)checked(E_ACCESSDENIED);
        valid(bool(resource));
        consume(resource,frame);
    } catch(...) {
        source.ReleaseFrame();
        throw;
    }
    checked(source.ReleaseFrame());
    return true;
}
} // namespace skyuse::display
