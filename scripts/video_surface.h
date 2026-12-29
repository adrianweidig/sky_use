#pragma once
// Convert a caller-selected BGRA crop to BT.709 studio-range NV12.
// No desktop acquisition, global device selection or I/O belongs in this layer.
#include <d3d11_1.h>
#include <winrt/base.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <vector>

namespace skyuse::video {
using winrt::com_ptr;
using byte = std::uint8_t;

// Use a path-free WinRT diagnostic for calls originating in this header.
inline void check_hresult(HRESULT result) { winrt::check_hresult(result, {}); }

inline void verify(bool ok) {
    if (!ok) check_hresult(E_INVALIDARG);
}

inline unsigned frame_bytes(unsigned w, unsigned h) {
    verify(w >= 4 && h >= 4 && !(w & 1) && !(h & 1) && w <= 16384 && h <= 16384
           && std::uint64_t(w) * h <= 36000000);
    return w * h * 3 / 2;
}

inline void convert(const byte* bgra, unsigned stride, unsigned w, unsigned h,
                    byte* dst, unsigned capacity) {
    verify(bgra && dst && capacity >= frame_bytes(w,h) && stride >= 4*w);
    byte* uv = dst + w*h;
    for (unsigned y=0; y<h; y+=2) {
        const auto* top = bgra + size_t(y)*stride;
        const auto* bottom = top + stride;
        for (unsigned x=0; x<w; x+=2) {
            int b=0,g=0,r=0;
            auto luma = [&](const byte* src, unsigned index) {
                b+=src[0]; g+=src[1]; r+=src[2];
                dst[index] = byte(16 + ((1016*src[0]+10064*src[1]+2991*src[2]+8192)>>14));
            };
            luma(top+4*x, y*w+x); luma(top+4*x+4, y*w+x+1);
            luma(bottom+4*x, (y+1)*w+x); luma(bottom+4*x+4, (y+1)*w+x+1);
            *uv++ = byte(128 + ((7196*b-5547*g-1649*r+32768)>>16));
            *uv++ = byte(128 + ((7196*r-6536*g-660*b+32768)>>16));
        }
    }
}

inline com_ptr<ID3D11Texture2D> texture(ID3D11Device* device, unsigned w, unsigned h,
                                     DXGI_FORMAT format, UINT bind, bool staging=false,
                                     const byte* initial=nullptr) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width=w;desc.Height=h;desc.Format=format;
    desc.ArraySize=desc.MipLevels=desc.SampleDesc.Count=1;
    desc.BindFlags=bind;
    if(staging){desc.Usage=D3D11_USAGE_STAGING;desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;}
    D3D11_SUBRESOURCE_DATA data{initial,w*(format==DXGI_FORMAT_NV12?1U:4U),0};
    com_ptr<ID3D11Texture2D> tex;
    check_hresult(device->CreateTexture2D(&desc, initial?&data:nullptr, tex.put()));
    return tex;
}

struct Size {
    unsigned src_w, src_h, w, h;
    bool operator==(const Size&) const = default;
};

class Processor {
    Size size{};
    com_ptr<ID3D11Device> owner;
    com_ptr<ID3D11VideoContext> context;
    com_ptr<ID3D11VideoProcessorEnumerator> formats;
    com_ptr<ID3D11VideoProcessor> processor;
    com_ptr<ID3D11Texture2D> input, output, staging;
    com_ptr<ID3D11VideoProcessorInputView> source;
    com_ptr<ID3D11VideoProcessorOutputView> destination;

    void configure(ID3D11Device* dev, ID3D11DeviceContext* ctx, Size request) {
        auto [sw,sh,w,h] = request;
        com_ptr<ID3D11VideoDevice> video;
        check_hresult(dev->QueryInterface(__uuidof(ID3D11VideoDevice),video.put_void()));
        check_hresult(ctx->QueryInterface(__uuidof(ID3D11VideoContext),context.put_void()));
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC info{};
        info.InputFrameFormat=D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        info.InputFrameRate=info.OutputFrameRate={60,1};
        info.InputWidth=sw;info.InputHeight=sh;info.OutputWidth=w;info.OutputHeight=h;
        info.Usage=D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        check_hresult(video->CreateVideoProcessorEnumerator(&info,formats.put()));
        UINT flags=0;
        check_hresult(formats->CheckVideoProcessorFormat(DXGI_FORMAT_B8G8R8A8_UNORM,&flags));
        if(!(flags&D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT))check_hresult(DXGI_ERROR_UNSUPPORTED);
        check_hresult(formats->CheckVideoProcessorFormat(DXGI_FORMAT_NV12,&flags));
        if(!(flags&D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT))check_hresult(DXGI_ERROR_UNSUPPORTED);
        check_hresult(video->CreateVideoProcessor(formats.get(),0,processor.put()));
        input=texture(dev,sw,sh,DXGI_FORMAT_B8G8R8A8_UNORM,0);
        output=texture(dev,w,h,DXGI_FORMAT_NV12,D3D11_BIND_RENDER_TARGET);
        D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC in{};
        in.ViewDimension=D3D11_VPIV_DIMENSION_TEXTURE2D;
        check_hresult(video->CreateVideoProcessorInputView(input.get(),formats.get(),&in,source.put()));
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC out{};
        out.ViewDimension=D3D11_VPOV_DIMENSION_TEXTURE2D;
        check_hresult(video->CreateVideoProcessorOutputView(output.get(),formats.get(),&out,destination.put()));
        RECT from{0,0,LONG(sw),LONG(sh)},to{0,0,LONG(w),LONG(h)};
        auto p=processor.get();
        context->VideoProcessorSetStreamFrameFormat(p,0,D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
        context->VideoProcessorSetStreamAutoProcessingMode(p,0,FALSE);
        context->VideoProcessorSetStreamSourceRect(p,0,TRUE,&from);
        context->VideoProcessorSetStreamDestRect(p,0,TRUE,&to);
        context->VideoProcessorSetOutputTargetRect(p,TRUE,&to);
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE rgb{}, yuv{};
        rgb.Nominal_Range=D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255;
        yuv.YCbCr_Matrix=1;
        yuv.Nominal_Range=D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
        context->VideoProcessorSetStreamColorSpace(p,0,&rgb);
        context->VideoProcessorSetOutputColorSpace(p,&yuv);
        owner.copy_from(dev);
        size=request;
    }
public:
    // The returned texture is reused on the next call. Copy before asynchronous submission.
    ID3D11Texture2D* render(ID3D11DeviceContext* ctx, ID3D11Texture2D* frame,
                           unsigned x, unsigned y, Size request) {
        auto [sw,sh,w,h]=request;
        frame_bytes(w,h);
        D3D11_TEXTURE2D_DESC d{}; frame->GetDesc(&d);
        verify(d.Format==DXGI_FORMAT_B8G8R8A8_UNORM && d.SampleDesc.Count==1 &&
               w<=sw && h<=sh && sw<=d.Width && sh<=d.Height && x<=d.Width-sw && y<=d.Height-sh);
        com_ptr<ID3D11Device> dev, src;
        ctx->GetDevice(dev.put());frame->GetDevice(src.put());
        verify(src.get()==dev.get());
        if(size!=request || dev.get()!=owner.get()){
            Processor next;
            next.configure(dev.get(),ctx,request);
            *this=std::move(next);
        }
        // Copy exactly the selected pixels so a scaler cannot sample an adjacent window area.
        D3D11_BOX crop{x,y,0,x+sw,y+sh,1};
        ctx->CopySubresourceRegion(input.get(),0,0,0,0,frame,0,&crop);
        D3D11_VIDEO_PROCESSOR_STREAM stream{};
        stream.Enable=TRUE;stream.pInputSurface=source.get();
        check_hresult(context->VideoProcessorBlt(processor.get(),destination.get(),0,1,&stream));
        return output.get();
    }

    void read(ID3D11DeviceContext* ctx, byte* dst, unsigned capacity) {
        verify(output && dst && capacity>=frame_bytes(size.w,size.h));
        com_ptr<ID3D11Device> dev;
        ctx->GetDevice(dev.put());verify(dev.get()==owner.get());
        if(!staging)staging=texture(owner.get(),size.w,size.h,DXGI_FORMAT_NV12,0,true);
        ctx->CopyResource(staging.get(),output.get());
        D3D11_MAPPED_SUBRESOURCE map{};
        check_hresult(ctx->Map(staging.get(),0,D3D11_MAP_READ,0,&map));
        for(unsigned row=0;row<size.h+size.h/2;++row)
            std::memcpy(dst+size_t(row)*size.w,static_cast<byte*>(map.pData)+size_t(row)*map.RowPitch,size.w);
        ctx->Unmap(staging.get(),0);
    }
};
}
