#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>

// Split an already owned L8 mask into half-open boxes. This pure CPU
// operation is independent of capture, model selection and pointer input.
namespace skyuse::layout {
struct Box { unsigned left, top, right, bottom; };
static_assert(sizeof(Box)==4*sizeof(std::uint32_t));
constexpr unsigned maxBoxes=81;
constexpr int invalid=-1, nested=-2, crowded=-3;

struct Scanner {
    unsigned width, height;
    unsigned char const* data;
    std::array<Box,maxBoxes> found{};
    unsigned count=0;

    static bool trim(unsigned char const* axis,unsigned& a,unsigned& b) noexcept {
        while(a<b && !axis[a])++a;
        while(b>a && !axis[b-1])--b;
        return a<b;
    }

    // Only descend when there is a second group. Recursion always consumes
    // disjoint spans at a given depth and cannot exceed 14 levels.
    int split(Box box,unsigned char const* axis,bool rows,unsigned gap,unsigned depth) noexcept {
        unsigned begin=rows?box.top:box.left;
        const unsigned end=rows?box.bottom:box.right;
        unsigned stop=begin;
        bool divided=false;
        for(unsigned i=begin;i<=end;++i){
            if(i<end && !axis[i])continue;
            if((i==end && divided) || i-stop>gap){
                Box part=box;
                if(rows){part.top=begin;part.bottom=stop;}
                else {part.left=begin;part.right=stop;}
                int state=visit(part,depth+1);
                if(state<0)return state;
                begin=i;
                divided=true;
            }
            stop=i+1;
        }
        return divided?1:0;
    }

    bool enough(Box box) const noexcept {
        unsigned remaining=14;
        for(unsigned y=box.top;y<box.bottom;++y){
            auto row=data+y*width;
            for(unsigned x=box.left;x<box.right;++x){
                if(row[x]==255 && --remaining==0)return true;
            }
        }
        return false;
    }

    int visit(Box box,unsigned depth) noexcept {
        if(depth>=14)return nested;
        unsigned char cols[1280], rows[900];
        std::memset(cols+box.left,0,box.right-box.left);
        for(unsigned y=box.top;y<box.bottom;++y){
            auto line=data+width*y;
            std::uint64_t used=0;
            unsigned x=box.left;
            // Group eight adjacent columns. memcpy avoids unaligned loads,
            // type aliasing and any read beyond the right edge of a tile.
            for(;x+8<=box.right;x+=8){
                std::uint64_t previous,block;
                std::memcpy(&block,line+x,8);
                std::memcpy(&previous,cols+x,8);
                used|=block;
                previous|=block;
                std::memcpy(cols+x,&previous,8);
            }
            for(;x<box.right;++x){
                cols[x]|=line[x];
                used|=line[x];
            }
            rows[y]=used!=0;
        }
        auto& [l,t,r,b]=box;
        if(!trim(rows,t,b) || !trim(cols,l,r))return 0;
        unsigned w=r-l,h=b-t;
        if(std::min(w,h)<4 || std::max(w,h)<8)return 0;
        int divided=split(box,rows,true,3,depth);
        if(!divided)divided=split(box,cols,false,5,depth);
        if(divided)return divided<0?divided:0;
        if(w>360 || h>140 || w*h*100>width*height*38){
            return std::min(w,h)<16?0:visit({l+5,t+5,r-5,b-5},depth+1);
        }
        if(l<2 || t<2 || r+2>width || b+2>height || !enough(box))return 0;
        if(count==maxBoxes)return crowded;
        found[count++]=box;
        return 0;
    }
};
}

// Return no partial data for an overfull or over-nested candidate set. The
// fixed capacity makes a mismatched client ABI distinguishable from success.
extern "C" __declspec(dllexport) int __stdcall sky_layout_boxes(
        unsigned w,unsigned h,void const* source,unsigned size,
        void* output,unsigned capacity) noexcept {
    using namespace skyuse::layout;
    if(!source || !output || !w || !h || w>1280 || h>900 ||
       size!=w*h || capacity!=maxBoxes*sizeof(Box))return invalid;
    Scanner scan{w,h,static_cast<unsigned char const*>(source)};
    int result=scan.visit({0,0,w,h},0);
    if(result<0)return result;
    std::memcpy(output,scan.found.data(),scan.count*sizeof(Box));
    return static_cast<int>(scan.count);
}
