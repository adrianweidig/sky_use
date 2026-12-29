// Load only the staged SkyUse library in a fresh test process. No window,
// capture, pointer, hotkey, model or system audio APIs are invoked here.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <array>
#include <cstdio>
#include <cstring>
#include <vector>
#include <cstdlib>

#if defined(_M_IX86)
#define SYMBOL(name,stack) "_" #name "@" #stack
#else
#define SYMBOL(name,stack) #name
#endif

int wmain(int argc,wchar_t** argv){
    if(argc!=2)return 2;
    HMODULE library=LoadLibraryExW(argv[1],nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32|LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR);
    if(!library){
        std::printf("Load failed %lu\n",GetLastError());
        return 3;
    }
    for(auto name:{SYMBOL(sky_call,4),SYMBOL(sky_watch,4),SYMBOL(sky_frame,12),
                   SYMBOL(sky_region,36),SYMBOL(sky_region_scaled,44),SYMBOL(sky_region_nv12,48),
                   SYMBOL(sky_move_sample,16),SYMBOL(sky_motion_grid,16),SYMBOL(sky_codec_open,52),
                   SYMBOL(sky_codec_next,32),SYMBOL(sky_codec_close,8),SYMBOL(sky_draft,32),
                   SYMBOL(sky_hosted_draft,36),SYMBOL(sky_display_open,16),
                   SYMBOL(sky_display_read,20),SYMBOL(sky_display_overview,20),SYMBOL(sky_display_close,4),
                   SYMBOL(sky_cursor_open,16),SYMBOL(sky_cursor_paint,16),SYMBOL(sky_cursor_close,0),
                   SYMBOL(sky_gpu_info,12),SYMBOL(sky_edges_open,8),SYMBOL(sky_edges_apply,28),
                   SYMBOL(sky_edges_close,0),SYMBOL(sky_region_layout,56),
                   SYMBOL(sky_layout_boxes,24),SYMBOL(sky_npu_probe,8)}){
        if(!GetProcAddress(library,name)){
            std::printf("Missing %s\n",name);return 4;
        }
    }
    using Grid=int (__stdcall*)(unsigned,unsigned,unsigned*,unsigned);
    using Codec=int (__stdcall*)(unsigned,int,int,int,int,unsigned,unsigned,unsigned,
                                 unsigned,unsigned,unsigned,unsigned,unsigned*);
    auto symbol=[&]<class T>(const char* name){
        auto address=GetProcAddress(library,name);
        static_assert(sizeof(T)==sizeof(address));
        T typed{};
        std::memcpy(&typed,&address,sizeof(T));
        return typed;
    };
    auto grid=symbol.operator()<Grid>(SYMBOL(sky_motion_grid,16));
    auto codec=symbol.operator()<Codec>(SYMBOL(sky_codec_open,52));
    std::array<unsigned,64> values{};
    unsigned channel=0;
    if(grid(4,0,values.data(),64)>=0 || codec(4,0,0,640,360,640,360,30,2000000,60,1,1,&channel)>=0)
        return 5;
    if(channel || values[0] || values[63])return 6;
    using Display=int (__stdcall*)(unsigned,unsigned,unsigned,void*,unsigned);
    auto read=symbol.operator()<Display>(SYMBOL(sky_display_read,20));
    auto overview=symbol.operator()<Display>(SYMBOL(sky_display_overview,20));
    if(overview(0,8,8,values.data(),sizeof(values))>=0 || values[0] || values[63])return 15;
    if(read(0,8,8,values.data(),sizeof(values))>=0 || values[0] || values[63])return 7;
    using Cursor=int (__stdcall*)(void const*,unsigned,void*,unsigned);
    auto paint=symbol.operator()<Cursor>(SYMBOL(sky_cursor_paint,16));
    if(paint(values.data(),112,values.data(),sizeof(values))>=0 || values[0] || values[63])return 8;
    using Edge=int (__stdcall*)(unsigned,unsigned,unsigned,const void*,unsigned,void*,unsigned);
    auto apply=symbol.operator()<Edge>(SYMBOL(sky_edges_apply,28));
    std::array<unsigned char,6> mask{0,0,0,0,0,123};
    values[3]=24;
    if(apply(1,2,2,values.data(),16,mask.data(),4)>=0 || apply(0,2,2,values.data(),15,mask.data(),4)>=0 ||
       apply(0,2,2,values.data(),16,mask.data(),3)>=0 || apply(0,65536,65536,values.data(),0,mask.data(),0)>=0 ||
       apply(0,2,2,values.data(),16,mask.data(),4)!=0 || mask[0] || mask[1] || mask[2] ||
       mask[3]!=255 || mask[4] || mask[5]!=123)return 9;
    unsigned seed=41;
    for(unsigned w : {1u,2u,4u,5u,7u,16u,17u,18u,33u,127u,639u,1280u}) {
        unsigned h=w==1280?900u:39u;
        std::vector<unsigned char> data(4*w*h), got(w*h+2,61);
        for(unsigned j=0;j<data.size();++j) {
            seed=1664525u*seed+1013904223u;
            data[j]=static_cast<unsigned char>((seed>>24)%(j%4==3?256u:37u));
        }
        if(apply(0,w,h,data.data(),4*w*h,got.data()+1,w*h)!=0 ||
           got.front()!=61 || got.back()!=61)return 10;
        for(unsigned j=0;j<w*h;++j) {
            bool edge=false;
            if(j>=w && (j%w))for(unsigned k=4*j;k<4*j+3;++k)
                edge|=std::abs(data[k]-data[k-4])>=24 || std::abs(data[k]-data[k-4*w])>=24;
            if(got[j+1]!=(edge?255:0))return 11;
        }
    }
    using Layout=int (__stdcall*)(unsigned,unsigned,int,int,int,int,int,int,void*,unsigned,double*,
                                  void*,unsigned,unsigned*);
    auto layout=symbol.operator()<Layout>(SYMBOL(sky_region_layout,56));
    std::array<unsigned char,16> edgeBuffer{};
    unsigned path=123;
    double age=0;
    if(layout(5,0,0,0,17,17,4,4,values.data(),64,&age,edgeBuffer.data(),16,&path)>=0 ||
       path!=0 || edgeBuffer[0]!=0 || edgeBuffer[15]!=0)return 12;
    using Boxes=int (__stdcall*)(unsigned,unsigned,const void*,unsigned,void*,unsigned);
    auto boxes=symbol.operator()<Boxes>(SYMBOL(sky_layout_boxes,24));
    std::array<unsigned,4*81+2> coords{};
    std::array<unsigned char,31*19> pane{};
    for(unsigned y=3;y<12;++y)for(unsigned x=4;x<27;++x)
        if(x<12 || x>=18)pane[31*y+x]=255;
    auto countBoxes=[&](unsigned size,unsigned capacity){
        return boxes(31,19,pane.data(),size,coords.data()+1,capacity);
    };
    constexpr unsigned capacity=81*16;
    if(countBoxes(31*19-1,capacity)>=0 || countBoxes(31*19,capacity-1)>=0 ||
       boxes(1281,4,pane.data(),1281*4,coords.data(),capacity)>=0 ||
       boxes(31,19,nullptr,31*19,coords.data(),capacity)>=0 ||
       countBoxes(31*19,capacity)!=2)return 13;
    constexpr unsigned want[]{0,4,3,12,12,18,3,27,12,0};
    if(std::memcmp(want,coords.data(),sizeof(want)) || coords.back())return 14;
    using Npu=int (__stdcall*)(void*,unsigned);
    auto inventory=symbol.operator()<Npu>(SYMBOL(sky_npu_probe,8));
    if(inventory(nullptr,208*16)>=0 || inventory(values.data(),sizeof(values))>=0)return 16;
    std::puts("27 exports verified. Missing feeds rejected, layout boxes and CPU edge masks at 12 sizes verified.");
    FreeLibrary(library);
    return 0;
}
