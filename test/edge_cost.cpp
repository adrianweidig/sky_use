// Compare equal work on one CPU. Do not compare emulated process timings
// with physical processors. No desktop, WSI, audio, input or capture calls.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <array>
#include <chrono>
#include <cstdio>
#include <vector>
#include "../scripts/edge_compute.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"oleaut32.lib")

__declspec(noinline) void scalar(UINT width,UINT height,BYTE const* pixels,BYTE* out) {
    std::memset(out,0,width);
    for(UINT y=1;y<height;++y) {
        auto row=pixels+4*width*y;
        auto top=row-4*width;
        out[width*y]=0;
#pragma loop(no_vector)
        for(UINT x=1;x<width;++x) {
            int edge=0;
            for(UINT k=4*x;k<4*x+3;++k) {
                int a=row[k];
                edge|=(std::abs(a-row[k-4])>=24)|(std::abs(a-top[k])>=24);
            }
            out[width*y+x]=BYTE(-edge);
        }
    }
}

using Clock=std::chrono::steady_clock;
template<class Op>
double timeMs(Op operation,unsigned iterations) {
    const auto start=Clock::now();
    for(unsigned n=0;n<iterations;++n)operation();
    return std::chrono::duration<double,std::milli>(Clock::now()-start).count()/iterations;
}

void memoryModel() {
    using namespace skyuse::edges;
    Direct12 dx;
    if(!dx.create)return;
    for(UINT index=0;index<32;index++) {
        Adapter a{};
        if(describe(index,a)!=S_OK)break;
        if(!(a.flags&2))continue;
        winrt::com_ptr<ID3D12Device> device;
        if(FAILED(dx.create(match(a.low,a.high).get(),D3D_FEATURE_LEVEL_11_0,
            __uuidof(ID3D12Device),device.put_void())))continue;
        D3D12_FEATURE_DATA_ARCHITECTURE1 arch{};
        if(SUCCEEDED(device->CheckFeatureSupport(D3D12_FEATURE_ARCHITECTURE1,&arch,sizeof(arch))))
            std::printf("{\"adapter\":%u,\"uma\":%s,\"cache_coherent_uma\":%s}\n",
                        index,arch.UMA?"true":"false",arch.CacheCoherentUMA?"true":"false");
    }
}

int main() {
    try {memoryModel();} catch(...) {return 1;}
    unsigned seed=7645;
    for(auto size:{std::pair{128u,64u},std::pair{320u,192u},std::pair{640u,640u},std::pair{1280u,900u}}) {
        auto [w,h]=size;
        std::vector<BYTE> pixels(w*h*4),ref(w*h),out(w*h);
        for(unsigned j=0;j<pixels.size();++j) {
            seed=1664525u*seed+1013904223u;
            pixels[j]=BYTE((seed>>24)%(j%4==3?256u:37u));
        }
        auto one=[&]{scalar(w,h,pixels.data(),ref.data());};
        auto native=[&]{skyuse::edges::cpu(w,h,pixels.data(),out.data());};
        one(); native();
        if(ref!=out)return 2;
        std::array<double,21> base{},accel{};
        const unsigned loops=std::max(3u,600000u/(w*h));
        for(unsigned i=0;i<base.size();++i) {
            if(i%2==0)base[i]=timeMs(one,loops);
            accel[i]=timeMs(native,loops);
            if(i%2==1)base[i]=timeMs(one,loops);
            if(ref!=out)return 3;
        }
        std::sort(base.begin(),base.end());
        std::sort(accel.begin(),accel.end());
        std::printf("{\"size\":[%u,%u],\"samples\":21,\"per_sample\":%u,\"equal\":true,"
                    "\"scalar_ms\":%.6f,\"vector_ms\":%.6f,\"ratio\":%.2f}\n",
                    w,h,loops,base[10],accel[10],base[10]/accel[10]);
    }
    return 0;
}
