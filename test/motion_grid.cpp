// Compare one synthetic 320 x 192 stream on hardware and on WARP.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdio>
#include <array>
#include <chrono>
#include <vector>
#include "../scripts/graphics_device.h"
#include "../scripts/motion_grid.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")

static unsigned pixel(unsigned x,unsigned y,unsigned n){
    if(n==1 || n==4)return 0;
    if(n==2)return 0xffffff;
    if(n==3)return (x>=32 && x<40 && y>=32 && y<40)?0x00ff00:0;
    if(n==5)return (x==319 && y==191) || (x%13==7 && y%9==8)?0xff0000:0;
    if(n==6)return ((x+y)&1)?0xf0f0f0:0x124834;
    return ((x*13+y+53*n)&255)|(((y*15+x*x+27*n)&255)<<8)|(((x*y+n*3)&255)<<16);
}

int main() try {
    using namespace winrt;
    init_apartment();
    for(auto driver:{D3D_DRIVER_TYPE_HARDWARE,D3D_DRIVER_TYPE_WARP}){
        com_ptr<ID3D11Device> device;
        com_ptr<ID3D11DeviceContext> ctx;
        check_hresult(skyuse::create_device(driver,device,ctx));
        D3D11_BUFFER_DESC b{};
        b.ByteWidth=320*192*4;b.Usage=D3D11_USAGE_DEFAULT;
        b.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
        b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;b.StructureByteStride=4;
        com_ptr<ID3D11Buffer> buffer;
        check_hresult(device->CreateBuffer(&b,nullptr,buffer.put()));
        D3D11_UNORDERED_ACCESS_VIEW_DESC view{};
        view.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;view.Buffer.NumElements=320*192;
        com_ptr<ID3D11UnorderedAccessView> dest;
        check_hresult(device->CreateUnorderedAccessView(buffer.get(),&view,dest.put()));
        skyuse::MotionGrid grid;
        std::vector<unsigned> pixels(320*192);
        std::array<unsigned,61> values{};
        values.back()=0xdeadbeef;
        for(unsigned n=1;n<=12;++n){
            for(unsigned y=0;y<192;++y)for(unsigned x=0;x<320;++x)
                pixels[320*y+x]=pixel(x,y,n)|(n<<24);
            ctx->UpdateSubresource(buffer.get(),0,nullptr,pixels.data(),0,0);
            unsigned last=n==7?0:n==9?6:n-1;
            grid.compare(ctx.get(),buffer.get(),dest.get(),last,n,values.data());
            if(values.back()!=0xdeadbeef)return 2;
            std::printf("GRID %u %u",unsigned(driver),n);
            for(unsigned i=0;i<60;++i){
                if(values[i]>255 || ((!last || n==9) && values[i]) || (n==2 && values[i]!=255))return 3;
                std::printf(" %u",values[i]);
            }
            std::printf("\n");
        }
        auto start=std::chrono::steady_clock::now();
        for(unsigned n=13;n<77;++n)grid.compare(ctx.get(),buffer.get(),dest.get(),n-1,n,values.data());
        double ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        std::printf("GPU %u grid, synchronous readback %.4f ms/frame\n",unsigned(driver),ms/64);
    }
    return 0;
}catch(winrt::hresult_error const& ex){std::printf("HRESULT %08lx\n",long(ex.code()));return 4;}
