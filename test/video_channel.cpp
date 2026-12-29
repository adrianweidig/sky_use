// Production channel ABI with a synthetic, memory-only feed. No real window.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <condition_variable>
#include <cmath>
#include "../scripts/graphics_device.h"
struct Box {int x,y,w,h;};
#include "../scripts/video_state.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")
using namespace winrt;
using namespace std::chrono_literals;
using skyuse::video::Bytes;
using SurfaceType=winrt::Windows::Graphics::DirectX::Direct3D11::IDirect3DSurface;
void init(){}
double now(){return 2000.;}
std::mutex gate;
std::atomic<bool> cancelled=false;
struct FakeFrame {
    SurfaceType image{nullptr};
    SurfaceType Surface(){return image;}
    explicit operator bool() const {return bool(image);}
};
struct Feed {
    Box area{0,0,648,368};
    unsigned generation=7,channelIndex=0,seq=8,checks=0,revoke=0;
    bool ended=false,warp=false;
    std::mutex codecLock,lock,gpu;
    std::condition_variable cv;
    FakeFrame latest;
    double stamp=1000.;
    std::unique_ptr<VideoChannel> channel;
    skyuse::video::Processor videoProcessor;
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    Feed(){
        check_hresult(skyuse::create_device(D3D_DRIVER_TYPE_HARDWARE,device,context));
        Bytes pixels(648*368*4,170);
        auto tex=skyuse::video::texture(device.get(),648,368,DXGI_FORMAT_B8G8R8A8_UNORM,0,false,pixels.data());
        check_hresult(CreateDirect3D11SurfaceFromDXGISurface(tex.as<IDXGISurface>().get(),
                      reinterpret_cast<::IInspectable**>(put_abi(latest.image))));
    }
    void check(){
        if(++checks==revoke)cancelled=true;
        if(ended)check_hresult(E_ABORT);
    }
    unsigned scaleFrame(unsigned last,void* pixels,Box const* box,unsigned w,unsigned h,double* time){
        if(!box || last>=seq || box->x!=4 || box->y!=4)return 0;
        std::memset(pixels,130,size_t(w)*h*4);
        *time=stamp;
        return seq;
    }
};
std::shared_ptr<Feed> feed;
#include "../scripts/video_channel.h"

void expect(bool ok,const char* why) {
    if(!ok){std::printf("FAIL %s\n",why);std::exit(2);}
}
int main(){
    winrt::init_apartment();
    unsigned ticket=0;
    auto open=[&](unsigned generation,int x,unsigned path,unsigned* token){
        return sky_codec_open(generation,x,4,640,360,640,360,30,2000000,30,1,path,token);
    };
    expect(open(7,4,1,&ticket)<0,"no existing feed");
    feed=std::make_shared<Feed>();
    expect(open(6,4,1,&ticket)<0,"stale identity");
    expect(open(7,9,1,&ticket)<0,"invalid crop");
    expect(open(7,4,4,&ticket)<0,"invalid method");
    Bytes out(1<<20,0xa5);
    video_channel::Result result{};
    for(unsigned path:{1u,2u,3u}){
        feed->stamp=1000.;feed->seq=8;
        expect(open(7,4,path,&ticket)==1 && ticket==path,"open generation");
        unsigned other=0;
        expect(open(7,4,path,&other)<0 && !other,"duplicate channel");
        auto next=[&](unsigned after,bool key=false){
            return sky_codec_next(7,ticket,after,key,2000000,out.data(),unsigned(out.size()),&result);
        };
        expect(next(0)==8 && result.key && !result.pts && result.bytes && result.age==1000.,"first picture");
        expect((result.path==path || (result.path==3 && result.failure<0)) && out[3]==1,
               "actual mode and Annex B");
        expect(next(8)==0,"no replays");
        feed->stamp=1010.;feed->seq=10;
        expect(next(8)==0,"cadence");
        feed->stamp=1040.;feed->seq=16;
        expect(next(8,true)==16 && result.key && result.pts==400000 && result.age==960.,
               "skip and request key");
        sky_codec_close(8,ticket);sky_codec_close(7,ticket+1);
        expect(bool(feed->channel),"different channel or generation");
        feed->stamp=1080.;feed->seq=17;
        expect(next(9)<0,"regressed consumer");
        feed->revoke=feed->checks+2;
        std::fill(out.begin(),out.end(),skyuse::video::byte(0xa5));
        expect(next(16)<0 && cancelled && !result.bytes && out[0]==0xa5,"stop after encoding");
        expect(next(16)<0,"aborted");
        sky_codec_close(7,ticket);
        cancelled=false;
        expect(!feed->channel && next(0)<0,"no read after close");
        std::printf("Path %u accepted, refresh, loss, consent and generation checks passed.\n",path);
    }
    feed.reset();
}
