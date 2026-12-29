#pragma once
#include <d3d11.h>
#include <winrt/base.h>
#include <motion_grid_shader.h>
#include <algorithm>
#include <cstring>

namespace skyuse {
class MotionGrid {
    using Buffer=winrt::com_ptr<ID3D11Buffer>;
    using View=winrt::com_ptr<ID3D11UnorderedAccessView>;
    winrt::com_ptr<ID3D11ComputeShader> shader;
    Buffer previous, scores, staging;
    View prior, result;
    unsigned seen=0;

    static void check(HRESULT hr) {winrt::check_hresult(hr,{});}

    void configure(ID3D11Device* device) {
        auto make=[&](UINT count,Buffer& buffer,View& view){
            D3D11_BUFFER_DESC b{};
            b.ByteWidth=count*4;b.Usage=D3D11_USAGE_DEFAULT;
            b.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
            b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;b.StructureByteStride=4;
            check(device->CreateBuffer(&b,nullptr,buffer.put()));
            D3D11_UNORDERED_ACCESS_VIEW_DESC desc{};
            desc.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;desc.Buffer.NumElements=count;
            check(device->CreateUnorderedAccessView(buffer.get(),&desc,view.put()));
        };
        make(320*192,previous,prior);
        make(60,scores,result);
        D3D11_BUFFER_DESC b{};
        b.Usage=D3D11_USAGE_STAGING;b.CPUAccessFlags=D3D11_CPU_ACCESS_READ;b.ByteWidth=60*4;
        check(device->CreateBuffer(&b,nullptr,staging.put()));
        check(device->CreateComputeShader(motion_grid_shader,sizeof(motion_grid_shader),nullptr,shader.put()));
    }
public:
    // Only the feed's owner calls this under its GPU mutex. Never compare with
    // a frame from another generation or a consumer that missed a reset.
    void compare(ID3D11DeviceContext* ctx,ID3D11Buffer* frame,ID3D11UnorderedAccessView* input,
                 unsigned after,unsigned serial,unsigned* dst) {
        if(!ctx || !frame || !input || !dst || !serial || after>=serial)check(E_INVALIDARG);
        D3D11_BUFFER_DESC d{};frame->GetDesc(&d);
        if(d.ByteWidth!=320*192*4 || d.StructureByteStride!=4)check(E_INVALIDARG);
        if(!shader){
            winrt::com_ptr<ID3D11Device> device;
            ctx->GetDevice(device.put());
            MotionGrid ready;
            ready.configure(device.get());
            *this=std::move(ready);
        }
        if(!seen || !after || after!=seen){
            ctx->CopyResource(previous.get(),frame);
            std::fill_n(dst,60,0u);
        }else{
            constexpr UINT zero[4]={};
            ctx->ClearUnorderedAccessViewUint(result.get(),zero);
            ID3D11UnorderedAccessView* views[]{input,prior.get(),result.get()};
            ctx->CSSetShader(shader.get(),nullptr,0);
            ctx->CSSetUnorderedAccessViews(0,3,views,nullptr);
            ctx->Dispatch(40,24,1);
            ID3D11UnorderedAccessView* none[3]{};
            ctx->CSSetUnorderedAccessViews(0,3,none,nullptr);
            ctx->CopyResource(staging.get(),scores.get());
            D3D11_MAPPED_SUBRESOURCE map{};
            check(ctx->Map(staging.get(),0,D3D11_MAP_READ,0,&map));
            std::memcpy(dst,map.pData,60*4);
            ctx->Unmap(staging.get(),0);
        }
        seen=serial;
    }
};
}
