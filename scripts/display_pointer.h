#pragma once
// The duplication feed can deliver an independent pointer. Retain one shape
// for this output only and draw on a separate overview readback. The texture
// used by recognition, comparison and the next preview remains untouched.
#include "display_surface.h"
#include <algorithm>
#include <vector>

namespace skyuse::display {
class DisplayPointer {
    DXGI_OUTDUPL_POINTER_SHAPE_INFO shape{};
    DXGI_OUTDUPL_POINTER_POSITION position{};
    std::vector<unsigned char> data;
    static constexpr unsigned maxBytes=4*1024*1024;
    static constexpr unsigned mono=DXGI_OUTDUPL_POINTER_SHAPE_TYPE_MONOCHROME;
    static constexpr unsigned color=DXGI_OUTDUPL_POINTER_SHAPE_TYPE_COLOR;
    static constexpr unsigned masked=DXGI_OUTDUPL_POINTER_SHAPE_TYPE_MASKED_COLOR;

    void clear() noexcept {
        if(!data.empty())SecureZeroMemory(data.data(),data.size());
        data.clear();
        shape={};
    }
    void apply(unsigned x,unsigned y,unsigned char* dst) const {
        auto row=data.data()+y*shape.Pitch;
        if(shape.Type==mono) {
            unsigned bit=128u>>(x%8);
            unsigned mask=row[x/8]&bit?255:0;
            unsigned flip=row[shape.Height/2*shape.Pitch+x/8]&bit?255:0;
            for(unsigned k=0;k<3;++k)dst[k]=static_cast<unsigned char>((dst[k]&mask)^flip);
        } else {
            auto src=row+x*4;
            unsigned a=src[3];
            if(shape.Type==masked) {
                for(unsigned k=0;k<3;++k)
                    dst[k]=static_cast<unsigned char>(a?(dst[k]^src[k]):src[k]);
            } else {
                for(unsigned k=0;k<3;++k)
                    dst[k]=static_cast<unsigned char>((a*src[k]+(255-a)*dst[k]+127)/255);
            }
        }
        dst[3]=255;
    }

public:
    DisplayPointer()=default;
    DisplayPointer(const DisplayPointer&)=delete;
    DisplayPointer& operator=(const DisplayPointer&)=delete;
    ~DisplayPointer(){clear();}

    template<class Feed>
    void update(Feed& feed,const DXGI_OUTDUPL_FRAME_INFO& info) {
        if(info.LastMouseUpdateTime.QuadPart)position=info.PointerPosition;
        auto bytes=info.PointerShapeBufferSize;
        if(!bytes)return;
        clear();
        valid(bytes<=maxBytes);
        data.resize(bytes);
        try {
            UINT used=0;
            checked(feed.GetFramePointerShape(bytes,data.data(),&used,&shape));
            valid(used<=bytes && shape.Width && shape.Width<=1024 &&
                  shape.Height && shape.Height<=2048 &&
                  std::uint64_t(shape.Pitch)*shape.Height<=used);
            if(shape.Type==mono) {
                valid(!(shape.Height%2) && shape.Pitch>=(shape.Width+7)/8);
            } else {
                valid((shape.Type==color || shape.Type==masked) && shape.Height<=1024
                      && shape.Pitch>=shape.Width*4);
                if(shape.Type==masked) {
                    for(unsigned y=0;y<shape.Height;++y)for(unsigned x=0;x<shape.Width;++x) {
                        auto a=data[y*shape.Pitch+x*4+3];
                        valid(a==0 || a==255);
                    }
                }
            }
        } catch(...) {
            clear();
            throw;
        }
    }

    void blend(FrameSize screen,FrameSize view,void* target,unsigned capacity) const {
        screen.bytes();
        valid(target && view.bytes()==capacity &&
              view.width<=screen.width && view.height<=screen.height);
        if(data.empty() || !position.Visible)return;
        // DXGI already supplies the shape's top left in output coordinates.
        // Never subtract a hotspot or add the virtual desktop origin here.
        using i64=std::int64_t;
        i64 left=position.Position.x,top=position.Position.y;
        i64 right=left+shape.Width,bottom=top+(shape.Type==mono?shape.Height/2:shape.Height);
        if(right<=0 || bottom<=0 || left>=screen.width || top>=screen.height)return;
        i64 x0=std::max<i64>(0,left)*view.width/screen.width;
        i64 y0=std::max<i64>(0,top)*view.height/screen.height;
        i64 x1=(std::min<i64>(screen.width,right)*view.width+screen.width-1)/screen.width;
        i64 y1=(std::min<i64>(screen.height,bottom)*view.height+screen.height-1)/screen.height;
        for(i64 j=y0;j<y1;++j) {
            auto srcY=(2*j+1)*screen.height/(2*view.height);
            if(srcY<top || srcY>=bottom)continue;
            for(i64 i=x0;i<x1;++i) {
                auto srcX=(2*i+1)*screen.width/(2*view.width);
                if(srcX<left || srcX>=right)continue;
                auto dst=static_cast<unsigned char*>(target)+(j*view.width+i)*4;
                apply(unsigned(srcX-left),unsigned(srcY-top),dst);
            }
        }
    }
};
} // namespace skyuse::display
