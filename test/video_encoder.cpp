// Neutral color bars and a moving bar. Never opens a window or a media source.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdio>
#include <cstdlib>
#include <chrono>
#include <fstream>
#include "../scripts/video_encoder.h"
#include "../scripts/graphics_device.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")
using namespace skyuse::video;

static void expect(bool ok,const char* why) {
    if(!ok){std::printf("FAIL %s\n",why);std::exit(2);}
}
template<class F> void reject(F attempt,const char* why) {
    try{attempt();expect(false,why);}catch(winrt::hresult_error const&){}
}
static void formats() {
    NalStream stream(Codec::h264);
    const Bytes header{0,0,1,0x67,66,8,0,0,0,1,0x68,44};
    const Bytes idr{0,0,0,2,0x65,13};
    reject([&]{stream.parse(idr);},"missing parameters");
    stream.parse(header,true);
    auto packet=stream.parse(idr);
    expect(packet.key && packet.data.size()==19 && packet.data[4]==0x67,"Annex B parameters");
    const Bytes delta{0,0,1,0x41,19};
    expect(!stream.parse(delta).key,"P frame");
    for(const Bytes& bad:std::array<Bytes,5>{{{}, {0,0,1}, {0,0,0,3,7}, {0,0,1,0xff}, {0,0,1,9}}})
        reject([&]{stream.parse(bad);},"malformed NAL unit");
    NalStream hevc(Codec::hevc);
    const Bytes hevc_sample{0,0,1,64,1,1,0,0,1,66,1,1,0,0,1,68,1,1,0,0,1,38,1,1};
    expect(hevc.parse(hevc_sample).key,"HEVC IDR");
    expect(fatal_video_error(E_ACCESSDENIED) && fatal_video_error(DXGI_ERROR_DEVICE_REMOVED)
           && !fatal_video_error(MF_E_TOPO_CODEC_NOT_FOUND),"safe fallback");
    std::puts("NAL framing, parameter recovery, keyframes and errors passed.");
}

static void encode(Codec codec,InputPath prefer,bool save,bool baseline=false,
                   unsigned w=640,unsigned h=360) {
    constexpr unsigned frames=18;
    Options settings{w,h,30,2000000,30,codec,baseline};
    const char* name=codec==Codec::h264?(baseline?"baseline":"h264"):"hevc";
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> ctx;
    if(prefer==InputPath::direct)
        check_hresult(skyuse::create_device(D3D_DRIVER_TYPE_HARDWARE,device,ctx));
    Encoder encoder(settings,prefer,device.get());
    std::printf("%s requested=%u actual=%u initial_error=%08lx\n",
                name,unsigned(prefer),unsigned(encoder.mode()),encoder.failure());
    std::ofstream file;
    if(save)file.open(std::string("fixture-")+std::to_string(unsigned(prefer))+"."+name,
                      std::ios::binary|std::ios::trunc);
    Bytes pixels(w*h*4,255),nv12(frame_bytes(w,h));
    const byte bars[][3]={{0,0,0},{255,255,255},{0,0,255},{0,255,0},{255,0,0}};
    Processor scaler;
    unsigned bytes=0,keys=0;
    double elapsed=0;
    for(unsigned i=0;i<frames;++i){
        for(unsigned y=0;y<h;++y)for(unsigned x=0;x<w;++x){
            auto ptr=&pixels[4*(y*w+x)];
            std::memcpy(ptr,bars[x*5/w],3);
            if(y>=180 && x>=16+i*28 && x<48+i*28)ptr[0]=ptr[1]=ptr[2]=byte(155);
        }
        com_ptr<ID3D11Texture2D> surface;
        if(prefer==InputPath::direct){
            auto source=texture(device.get(),w,h,DXGI_FORMAT_B8G8R8A8_UNORM,0,false,pixels.data());
            auto* target=scaler.render(ctx.get(),source.get(),0,0,Size{w,h,w,h});
            surface=snapshot(ctx.get(),target);
        }else convert(pixels.data(),4*w,w,h,nv12.data(),unsigned(nv12.size()));
        LONGLONG pts=10000000LL*i/settings.fps;
        if(i==6){
            auto ok=encoder.set_bitrate(1500000);
            expect(encoder.bitrate()==(ok?1500000U:2000000U),"bitrate reporting");
            std::printf("rate change %s\n",ok?"applied":"rejected");
        }
        auto start=std::chrono::steady_clock::now();
        auto packet=encoder.encode(pts,i==9,surface.get(),surface?View{}:View(nv12));
        if(i)elapsed+=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        expect(packet.time==pts,"PTS");
        expect((i!=0 && i!=9) || packet.key,"refresh not honoured");
        if(packet.key)++keys;
        if(save){file.write(reinterpret_cast<const char*>(packet.data.data()),packet.data.size());
                 expect(bool(file),"failed to write fixture");}
        bytes+=unsigned(packet.data.size());
    }
    reject([&]{encoder.encode(0,false,nullptr,nv12);},"time regression");
    reject([&]{encoder.encode(90000000,false,nullptr,View(nv12).first(16));},"partial frame");
    std::printf("%s requested=%u final=%u reason=%08lx frames=%u key=%u bytes=%u mean=%.3f ms\n",
                name,unsigned(prefer),unsigned(encoder.mode()),encoder.failure(),frames,keys,bytes,
                elapsed/(frames-1));
}

int main(int argc,char** argv){
    winrt::init_apartment();
    formats();
    const bool save=argc==2 && !std::strcmp(argv[1],"--fixtures");
    const bool full=argc==2 && !std::strcmp(argv[1],"--full-hd");
    for(auto codec:{Codec::h264,Codec::hevc}){
        for(auto path:{InputPath::direct,InputPath::upload,InputPath::software}){
            try{
                encode(codec,path,save,false,full?1920:640,full?1080:360);
                if(codec==Codec::h264 && !full)encode(codec,path,save,true);
            }catch(winrt::hresult_error const& ex){
                std::printf("codec=%u path=%u HRESULT %08lx\n",unsigned(codec),unsigned(path),long(ex.code()));
                if(codec!=Codec::hevc || ex.code()!=MF_E_TOPO_CODEC_NOT_FOUND)return 3;
            }
        }
    }
}
