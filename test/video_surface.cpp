// No UI, capture, input or network. Generated BGRA patterns only.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdio>
#include <chrono>
#include <cstdlib>
#include "../scripts/graphics_device.h"
#include "../scripts/video_surface.h"
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"windowsapp.lib")
using namespace skyuse::video;

static void expect(bool ok,const char* why) {
    if(!ok){std::printf("FAIL %s\n",why);std::exit(2);}
}
static std::vector<byte> pattern(unsigned w,unsigned h) {
    std::vector<byte> src(4*w*h);
    constexpr byte colors[][3]={{0,0,0},{255,255,255},{0,0,255},{0,255,0},{255,0,0},{128,128,128}};
    for(unsigned y=0;y<h;++y)for(unsigned x=0;x<w;++x){
        auto* p=&src[4*(y*w+x)];
        std::memcpy(p,colors[(x*6)/w],3);p[3]=255;
    }
    return src;
}

static void test_cpu() {
    const unsigned w=192,h=12;
    auto src=pattern(w,h);
    std::vector<byte> result(frame_bytes(w,h)+8,13);
    convert(src.data(),w*4,w,h,result.data(),unsigned(result.size()));
    const int reference[][3]={{16,128,128},{235,128,128},{63,102,240},{173,42,26},{32,240,118},{126,128,128}};
    for(unsigned i=0;i<6;++i) {
        auto uv=w*h+i*32;
        expect(std::abs(result[i*32]-reference[i][0])<=1,"Y");
        expect(std::abs(result[uv]-reference[i][1])<=1,"Cb");
        expect(std::abs(result[uv+1]-reference[i][2])<=1,"Cr");
    }
    expect(result.back()==13,"guard bytes");
    for(auto invalid:{0,3,7,16385}){
        try {frame_bytes(invalid,4); expect(false,"bad size accepted");}catch(winrt::hresult_error const&){}
    }
    try {convert(src.data(),4*w,w,h,result.data(),frame_bytes(w,h)-1);expect(false,"short buffer");}
    catch(winrt::hresult_error const&){}
    std::puts("CPU BT.709 and bounds passed");
}

int main() {
    test_cpu();
    try{
        com_ptr<ID3D11Device> device;
        com_ptr<ID3D11DeviceContext> ctx;
        check_hresult(skyuse::create_device(D3D_DRIVER_TYPE_HARDWARE,device,ctx));
        Processor v;
        for(auto size:{Size{768,432,384,216},Size{1920,1080,1280,720},Size{1920,1080,1920,1080}}){
            const auto [sw,sh,w,h]=size;
            const auto src=pattern(sw,sh);
            std::vector<byte> padded((sw+8)*(sh+8)*4,19);
            for(unsigned row=0;row<sh;++row)
                std::memcpy(padded.data()+((row+4)*(sw+8)+4)*4,src.data()+row*sw*4,sw*4);
            auto tex=texture(device.get(),sw+8,sh+8,DXGI_FORMAT_B8G8R8A8_UNORM,
                             D3D11_BIND_SHADER_RESOURCE,false,padded.data());
            std::vector<byte> gpu(frame_bytes(w,h)+1,13), ref(frame_bytes(w,h));
            auto input=pattern(w,h);
            convert(input.data(),w*4,w,h,ref.data(),unsigned(ref.size()));
            try{v.render(ctx.get(),tex.get(),9,4,size);expect(false,"crop accepted");}
            catch(winrt::hresult_error const&){}
            v.render(ctx.get(),tex.get(),4,4,size);
            v.read(ctx.get(),gpu.data(),unsigned(gpu.size()));
            unsigned peak=0;
            for(unsigned row=0;row<h+h/2;++row)for(unsigned x=0;x<w;++x){
                if((x*6)%w<24 || (x*6)%w>=w-24)continue;
                peak=std::max(peak,unsigned(std::abs(gpu[row*w+x]-ref[row*w+x])));
            }
            std::printf("D3D11 %ux%u to %ux%u peak error %u YUV red=%u,%u,%u\n",sw,sh,w,h,peak,
                        gpu[w*2/6+8],gpu[w*h+w*2/6+8],gpu[w*h+w*2/6+9]);
            expect(peak<=4,"NV12 values");expect(gpu.back()==13,"overrun");
            constexpr unsigned passes=32;
            auto begin=std::chrono::steady_clock::now();
            for(unsigned i=0;i<passes;++i){
                v.render(ctx.get(),tex.get(),4,4,size);
                v.read(ctx.get(),gpu.data(),unsigned(gpu.size()));
            }
            auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin);
            std::printf("GPU crop + scale + NV12 + synchronous readback %.3f ms/frame (%u frames)\n",
                        elapsed.count()/passes,passes);
        }
    } catch(winrt::hresult_error const& e){std::printf("D3D11 HRESULT %08lx\n",long(e.code()));return 3;}
}
