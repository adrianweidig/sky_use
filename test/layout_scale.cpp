// Match the existing downscale shader and CPU edge reference using only
// generated colored textures. No output, monitor or capture object is opened.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <array>
#include <chrono>
#include <cstdio>
#include <vector>
#include <downscale.h>
#include <layout_scale.h>
#include "../scripts/edge_compute.h"
#include "../scripts/layout_route.h"
#include "../scripts/graphics_device.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"oleaut32.lib")

using winrt::com_ptr;
using skyuse::edges::check;

struct Layout {
    float x,y,sourceW,sourceH;
    unsigned w,h,bgra,reserved;
};

struct Test {
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> ctx;
    com_ptr<ID3D11ComputeShader> reference,layout;
    com_ptr<ID3D11SamplerState> sampler;
    com_ptr<ID3D11Buffer> constants;

    explicit Test(D3D_DRIVER_TYPE driver) {
        check(skyuse::create_device(driver,device,ctx));
        check(device->CreateComputeShader(scaled_shader,sizeof(scaled_shader),nullptr,reference.put()));
        check(device->CreateComputeShader(layout_shader,sizeof(layout_shader),nullptr,layout.put()));
        D3D11_SAMPLER_DESC settings{};
        settings.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        settings.AddressU=settings.AddressV=settings.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        settings.MaxLOD=D3D11_FLOAT32_MAX;settings.ComparisonFunc=D3D11_COMPARISON_NEVER;
        check(device->CreateSamplerState(&settings,sampler.put()));
        D3D11_BUFFER_DESC b{};b.ByteWidth=32;b.Usage=D3D11_USAGE_DEFAULT;
        b.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        check(device->CreateBuffer(&b,nullptr,constants.put()));
    }

    bool verify(UINT sw,UINT sh,UINT w,UINT h,const char* mode,unsigned runs) {
        constexpr UINT left=7,top=9;
        const UINT tw=sw+left+13,th=sh+top+7,n=w*h;
        std::vector<unsigned> source(tw*th);
        unsigned seed=77;
        for(unsigned y=0;y<th;++y)for(unsigned x=0;x<tw;++x){
            unsigned px=0xff000000;
            if(x>=left && x<sw+left && y>=top && y<sh+top){
                for(unsigned channel=0;channel<3;++channel) {
                    seed=seed*1664525u+1013904223u;
                    px|=((seed>>24)%(x%17==0?200u:48u))<<(8*channel);
                }
            }else px=0xffffffff;
            source[y*tw+x]=px;
        }
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width=tw;desc.Height=th;desc.MipLevels=desc.ArraySize=1;
        desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;desc.SampleDesc.Count=1;
        desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA init{source.data(),tw*4,0};
        com_ptr<ID3D11Texture2D> texture;
        check(device->CreateTexture2D(&desc,&init,texture.put()));
        com_ptr<ID3D11ShaderResourceView> resource;
        check(device->CreateShaderResourceView(texture.get(),nullptr,resource.put()));
        D3D11_BUFFER_DESC b{};b.ByteWidth=n*4;b.Usage=D3D11_USAGE_DEFAULT;
        b.BindFlags=D3D11_BIND_UNORDERED_ACCESS;b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
        b.StructureByteStride=4;
        com_ptr<ID3D11Buffer> dest,staging;
        check(device->CreateBuffer(&b,nullptr,dest.put()));
        D3D11_UNORDERED_ACCESS_VIEW_DESC view{};
        view.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;view.Buffer.NumElements=n;
        com_ptr<ID3D11UnorderedAccessView> writer;
        check(device->CreateUnorderedAccessView(dest.get(),&view,writer.put()));
        b.Usage=D3D11_USAGE_STAGING;b.BindFlags=0;b.MiscFlags=0;b.StructureByteStride=0;
        b.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        check(device->CreateBuffer(&b,nullptr,staging.put()));
        Layout args{float(left),float(top),float(sw),float(sh),w,h,1,0};
        ctx->UpdateSubresource(constants.get(),0,nullptr,&args,0,0);
        auto params=constants.get();
        ctx->CSSetConstantBuffers(0,1,&params);
        auto srv=resource.get();auto sm=sampler.get();auto dst=writer.get();
        ctx->CSSetShaderResources(0,1,&srv);ctx->CSSetSamplers(0,1,&sm);
        std::vector<BYTE> expected(n*4),image(n*4),mask(n+1,19),actual(n+1,19);
        auto execute=[&](bool fused) {
            ctx->CSSetShader(fused?layout.get():reference.get(),nullptr,0);
            ctx->CSSetUnorderedAccessViews(0,1,&dst,nullptr);
            ctx->Dispatch((w+7)/8,(h+7)/8,1);
            ID3D11UnorderedAccessView* clear=nullptr;
            ctx->CSSetUnorderedAccessViews(0,1,&clear,nullptr);
            ctx->CopyResource(staging.get(),dest.get());
            D3D11_MAPPED_SUBRESOURCE mapped{};
            check(ctx->Map(staging.get(),0,D3D11_MAP_READ,0,&mapped));
            BYTE* pixels=fused?image.data():expected.data();
            std::memcpy(pixels,mapped.pData,n*4);
            ctx->Unmap(staging.get(),0);
            if(fused)skyuse::edges::unpack(n,pixels,actual.data());
            else skyuse::edges::cpu(w,h,pixels,mask.data());
        };
        execute(false);execute(true);
        for(unsigned j=0;j<n;++j)
            if(std::memcmp(&expected[4*j],&image[4*j],3) || expected[4*j+3]!=255 ||
               mask[j]!=actual[j])return false;
        if(mask[n]!=19 || actual[n]!=19)return false;
        for(unsigned y=0;y<th;++y)for(unsigned x=0;x<tw;++x)
            if(x<left || x>=sw+left || y<top || y>=sh+top)source[y*tw+x]=0;
        ctx->UpdateSubresource(texture.get(),0,nullptr,source.data(),tw*4,0);
        execute(true);
        for(unsigned j=0;j<n;++j)
            if(std::memcmp(&expected[4*j],&image[4*j],3) || mask[j]!=actual[j])return false;
        using Clock=std::chrono::steady_clock;
        std::vector<double> timings[2];
        for(unsigned k=0;k<runs;k++)for(unsigned side=0;side<2;side++) {
            bool fused=(side+k)%2!=0;
            auto t=Clock::now();
            execute(fused);
            timings[fused].push_back(std::chrono::duration<double,std::milli>(Clock::now()-t).count());
        }
        for(auto& row:timings)std::sort(row.begin(),row.end());
        std::printf("{\"driver\":\"%s\",\"size\":[%u,%u],\"pixels\":%u,\"outside_isolated\":true,"
                    "\"samples\":%u,\"separate_ms\":%.5f,\"fused_ms\":%.5f}\n",
                    mode,w,h,n,runs,timings[0][runs/2],timings[1][runs/2]);
        return true;
    }
};

int main() try {
    for(bool accelerated:{false,true}){
        skyuse::edges::LayoutRoute route;
        if(route.choose(960,720,640,480,true) || route.choose(31,32,8,8,false))return 5;
        for(unsigned n=0;n<8;++n){
            bool fused=route.choose(960,720,640,480,false);
            if(fused!=(n%2==0) || route.checkMask()!=(n==0))return 6;
            route.note(fused,n==4?90.0:((fused==accelerated)?.4:.8));
        }
        if(route.choose(960,720,640,480,false)!=accelerated)return 7;
        if(!route.choose(962,720,640,480,false) || !route.checkMask())return 8;
        route.disable();
        if(route.choose(962,722,640,480,false))return 9;
    }
    for(auto type:{D3D_DRIVER_TYPE_HARDWARE,D3D_DRIVER_TYPE_WARP}) {
        Test test(type);
        const bool warp=type==D3D_DRIVER_TYPE_WARP;
        const char* mode=warp?"warp":"d3d11";
        const unsigned runs=warp?3:31;
        for(auto shape:{std::array<UINT,4>{13,19,4,4},{64,41,17,11},{417,395,319,183},
                        {1141,993,640,640},{2560,1800,1280,900}}) {
            if(!test.verify(shape[0],shape[1],shape[2],shape[3],mode,runs))return 2;
        }
    }
    return 0;
} catch(winrt::hresult_error const& e) {
    std::printf("HRESULT %08lx\n",long(e.code()));
    return 3;
}
