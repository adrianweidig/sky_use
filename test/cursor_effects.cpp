// Real D3D11 test. The DirectComposition visual has no target window.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <winrt/base.h>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <limits>
#include <vector>
#include "../scripts/cursor_effects.h"
#pragma comment(lib,"windowsapp.lib")

using skyuse::cursor::Renderer;
using skyuse::cursor::Style;
using Clock=std::chrono::steady_clock;

void check(unsigned edge,D3D_DRIVER_TYPE driver){
    const auto pixels=edge*edge;
    std::vector<uint32_t> atlas(pixels*2),result(pixels+2,0xfe010203);
    auto actual=result.data()+1;
    const unsigned center=edge/2*edge+edge/2;
    for(unsigned n=0;n<pixels;n++){
        const auto color=(n&0x7f)*0x10101u;
        atlas[n]=0x80000000u+color;
        atlas[pixels+n]=0xff000000u+color;
    }
    Renderer gpu;
    gpu.open(edge,atlas.data(),pixels*8,driver);
    Style style{};
    style.edge=float(edge);
    style.opacity=1;
    for(unsigned n=0;n<2;n++){
        style.pressed=float(n);
        gpu.draw(style);
        gpu.read(actual,pixels*4);
        assert(std::equal(actual,actual+pixels,atlas.begin()+pixels*n));
    }
    style.pressed=0;
    style.rings=2;
    style.trail[0][0]=float(-int(edge)/4);style.trail[0][2]=1;style.trail[0][3]=.1f;
    style.segments=1;
    for(unsigned n=0;n<20;++n){
        style.phase=float(n)/20;
        style.blue=float(n%2);
        gpu.draw(style);
        gpu.read(actual,pixels*4);
        unsigned changed=0;
        for(unsigned j=0;j<pixels;j++){
            const auto v=actual[j],a=v>>24;
            assert(a>=128 && (v&255)<=a && ((v>>8)&255)<=a && ((v>>16)&255)<=a);
            if(v!=atlas[j])++changed;
        }
        assert(changed>edge && actual[0]==atlas[0]);
        assert(actual[center-edge/8]!=atlas[center-edge/8]);
    }
    style.opacity=0;
    gpu.draw(style);
    gpu.read(actual,pixels*4);
    assert(std::all_of(actual,actual+pixels,[](auto x){return x==0;}));
    assert(result.front()==0xfe010203 && result.back()==0xfe010203);
    bool refused=false;
    try{gpu.read(actual,pixels*4-1);}catch(winrt::hresult_error const&){refused=true;}
    assert(refused);
    style.phase=std::numeric_limits<float>::quiet_NaN();
    assert(!style.valid(edge));
    style.phase=.5f;style.opacity=1;
    gpu.composition(nullptr);
    gpu.draw(style);gpu.publish();gpu.finish();
    constexpr unsigned count=96;
    auto first=Clock::now();
    for(unsigned i=0;i<count;++i){
        style.phase=float(i%20)/20;
        gpu.draw(style);gpu.publish();
    }
    gpu.finish();
    const double publish=std::chrono::duration<double,std::milli>(Clock::now()-first).count()/count;
    first=Clock::now();
    for(unsigned i=0;i<count;++i){
        style.phase=float(i%20)/20;
        gpu.draw(style);gpu.read(actual,pixels*4);
    }
    const double read=std::chrono::duration<double,std::milli>(Clock::now()-first).count()/count;
    std::printf("%s edge=%u atlas=%u phases=20 premultiplied=yes guard=yes composition=%.4fms read=%.4fms\n",
        driver==D3D_DRIVER_TYPE_HARDWARE?"gpu":"warp",edge,pixels*2,publish,read);
}

int main(){
    try{
        winrt::init_apartment();
        for(auto driver:{D3D_DRIVER_TYPE_HARDWARE,D3D_DRIVER_TYPE_WARP})
            for(unsigned edge:{68u,102u,136u,340u})check(edge,driver);
        return 0;
    }catch(winrt::hresult_error const& ex){
        std::printf("Offscreen cursor fixture failed 0x%08x\n",unsigned(ex.code().value));
        return 3;
    }
}
