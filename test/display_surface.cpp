// Real synthetic textures. No output lookup, desktop acquisition or UI.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdio>
#include <vector>
#include <chrono>
#include "../scripts/graphics_device.h"
#include "../scripts/display_surface.h"
#include "../scripts/display_pointer.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")

namespace ds=skyuse::display;
using ds::FrameSize;
using winrt::com_ptr;

struct Fake {
    HRESULT code=S_OK;
    bool masked=false;
    UINT timeout=0;
    unsigned releases=0;
    com_ptr<IDXGIResource> buffer;
    HRESULT AcquireNextFrame(UINT ms, DXGI_OUTDUPL_FRAME_INFO* info, IDXGIResource** value) {
        timeout=ms;
        info->ProtectedContentMaskedOut=masked;
        if(SUCCEEDED(code))buffer.copy_to(value);
        return code;
    }
    HRESULT ReleaseFrame() { ++releases;return S_OK; }
};

template<class F>
void reject(F f){
    try{ f(); }
    catch(winrt::hresult_error const&){return;}
    std::puts("Expected rejection");std::exit(2);
}

unsigned pattern(unsigned x,unsigned y){
    return 0xff000000u|(x*13+y*7)%256|(((x*2+y*19)%256)<<8)|(((x*11+y*3)%256)<<16);
}

struct PointerFeed {
    DXGI_OUTDUPL_POINTER_SHAPE_INFO description{};
    std::vector<unsigned char> data;
    unsigned calls=0;
    HRESULT code=S_OK;
    HRESULT GetFramePointerShape(UINT bytes,void* dst,UINT* used,DXGI_OUTDUPL_POINTER_SHAPE_INFO* shape) {
        ++calls;
        if(FAILED(code))return code;
        ds::valid(data.size()<=bytes);
        *used=unsigned(data.size());
        std::memcpy(dst,data.data(),data.size());
        *shape=description;
        return S_OK;
    }
};

static void pointerTests(){
    using namespace skyuse::display;
    FrameSize size{16,8};
    constexpr unsigned base=0xff203040u;
    std::vector<unsigned> pixels(16*8+2);
    DisplayPointer cursor;
    PointerFeed fake;
    DXGI_OUTDUPL_FRAME_INFO frame{};
    frame.LastMouseUpdateTime.QuadPart=1;
    auto shape=[&](unsigned kind,unsigned w,unsigned h,unsigned stride) {
        fake.description={kind,w,h,stride,{3,3}};
        frame.PointerShapeBufferSize=unsigned(fake.data.size());
        cursor.update(fake,frame);
        frame.PointerShapeBufferSize=0;
    };
    auto sample=[&](int x,int y,bool visible=true,unsigned factor=1){
        std::fill(pixels.begin(),pixels.end(),base);
        FrameSize reducedView{size.width/factor,size.height/factor};
        frame.PointerPosition={POINT{x,y},visible};
        cursor.update(fake,frame);
        cursor.blend(size,reducedView,pixels.data()+1,reducedView.bytes());
        valid(pixels[0]==base && pixels[reducedView.width*reducedView.height+1]==base);
        return pixels.data()+1;
    };
    valid(sample(0,0)[0]==base && !fake.calls);
    // 4 pixels: transparent, opaque, alpha 128 and opaque, plus 3 bytes padding.
    fake.data={78,77,76,0, 0x11,0x33,0x44,255, 0x10,0x80,0x40,128, 0x77,0x54,0x32,255,0,0,0};
    shape(2,4,1,19);
    auto p=sample(2,3)+3*16;
    valid(p[2]==base && p[3]==0xff443311u && p[4]==0xff305828u && p[5]==0xff325477u);
    valid(sample(-3,7)[7*16]==0xff325477u && sample(-3,7,false)[7*16]==base);
    valid(sample(15,0)[15]==base && sample(-4,0)[0]==base);
    valid(sample(INT_MIN,INT_MAX)[0]==base && sample(INT_MAX,INT_MIN)[0]==base);
    valid(sample(0,1,true,2)[0]==0xff443311u && fake.calls==1);
    // A regular desktop update with no new pointer timestamp preserves the old shape and position.
    frame.LastMouseUpdateTime.QuadPart=0;
    valid(sample(6,5,false)[16+1]==0xff443311u && fake.calls==1);
    frame.LastMouseUpdateTime.QuadPart=2;
    fake.data={0xee,0xcc,0xff,255, 9,7,5,0};
    shape(4,2,1,8);
    p=sample(14,7)+7*16;
    valid(p[14]==(base^0x00ffcceeu) && p[15]==0xff050709u);
    // Two 1-bpp planes, padded rows, crossing the byte boundary.
    fake.data={0x33,0x80,0xaa,0xaa, 0x55,0x80,0xab,0xab};
    shape(1,9,2,4);
    p=sample(0,0);
    constexpr unsigned truth[]{0xff000000u,0xffffffffu,base,base^0xffffffu};
    for(unsigned x=0;x<8;++x)valid(p[x]==truth[x%4]);
    valid(p[8]==truth[3] && p[9]==base && p[16]==base);
    valid(sample(-8,0)[0]==truth[3] && sample(0,-1)[0]==base);
    reject([&]{cursor.blend(size,size,pixels.data(),size.bytes()-1);});
    reject([&]{cursor.blend(size,{17,8},pixels.data(),17*8*4);});
    reject([&]{shape(1,9,1,4);});
    reject([&]{shape(1,9,2,1);});
    reject([&]{shape(2,3,1,12);});
    reject([&]{shape(2,1,2,UINT_MAX);});
    reject([&]{shape(4,2,1,8);});
    reject([&]{shape(7,1,1,4);});
    frame.PointerShapeBufferSize=UINT_MAX;
    reject([&]{cursor.update(fake,frame);});
    fake.code=DXGI_ERROR_ACCESS_LOST;
    reject([&]{shape(2,2,1,8);});
    frame.PointerShapeBufferSize=0;
    valid(sample(0,0)[0]==base);
    std::puts("cursor: color, masked XOR, monochrome, visibility, clipping, reuse and malformed shapes passed");
}

int main() try {
    winrt::init_apartment();
    pointerTests();
    DXGI_OUTPUT_DESC d{};
    d.Monitor=reinterpret_cast<HMONITOR>(UINT_PTR(7));d.AttachedToDesktop=TRUE;
    RECT rect{-2560,-20,0,1420};
    d.DesktopCoordinates=rect;
    ds::valid(ds::matches(d,d.Monitor,rect) && !ds::matches(d,nullptr,rect));
    d.DesktopCoordinates.left++;
    ds::valid(!ds::matches(d,d.Monitor,rect));
    for(auto driver:{D3D_DRIVER_TYPE_HARDWARE,D3D_DRIVER_TYPE_WARP}) {
        com_ptr<ID3D11Device> device;
        com_ptr<ID3D11DeviceContext> context;
        ds::checked(skyuse::create_device(driver,device,context));
        ds::Surface surface;
        surface.open(device,context);
        constexpr unsigned w=237,h=129;
        FrameSize landscape{w,h};
        std::vector<unsigned> pixels(w*h),out(w*h+8);
        for(unsigned j=0;j<h;++j)for(unsigned i=0;i<w;++i)pixels[j*w+i]=pattern(i,j);
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width=w;desc.Height=h;desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.ArraySize=desc.SampleDesc.Count=desc.MipLevels=1;
        desc.Usage=D3D11_USAGE_IMMUTABLE;desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA content{pixels.data(),w*4,0};
        com_ptr<ID3D11Texture2D> texture;
        ds::checked(device->CreateTexture2D(&desc,&content,texture.put()));
        Fake fake;
        fake.buffer=texture.as<IDXGIResource>();
        unsigned reads=0;
        auto consume=[&](auto const&,auto const& info){ds::valid(!info.ProtectedContentMaskedOut);++reads;};
        fake.code=DXGI_ERROR_WAIT_TIMEOUT;
        ds::valid(!ds::acquire(fake,false,consume) && fake.timeout==250 && !fake.releases);
        ds::valid(!ds::acquire(fake,true,consume) && fake.timeout==0);
        fake.code=DXGI_ERROR_ACCESS_LOST;
        reject([&]{ds::acquire(fake,true,consume);});
        ds::valid(!fake.releases);
        fake.code=S_OK;fake.masked=true;
        reject([&]{ds::acquire(fake,true,consume);});
        ds::valid(!reads && fake.releases==1);
        fake.masked=false;
        reject([&]{ds::acquire(fake,true,[](auto const&,auto const&){ds::checked(E_FAIL);});});
        ds::valid(fake.releases==2 && ds::acquire(fake,false,consume) && reads==1 && fake.releases==3);
        reject([&]{surface.copy(texture.get(),landscape,1);});
        for(unsigned turn=0;turn<4;++turn){
            auto size=landscape.rotated(turn);
            surface.copy(texture.get(),size,turn);
            std::fill(out.begin(),out.end(),0x11223344);
            surface.read(size,turn,out.data(),size.bytes());
            for(unsigned y=0;y<size.height;++y)for(unsigned x=0;x<size.width;++x){
                auto expected=turn==0?pattern(x,y):turn==1?pattern(y,h-1-x):
                              turn==2?pattern(w-1-x,h-1-y):pattern(w-1-y,x);
                if(out[y*size.width+x]!=expected){
                    std::printf("Mismatch at rotation %u, %u,%u\n",turn,x,y);
                    return 4;
                }
            }
            ds::valid(out[w*h]==0x11223344);
            reject([&]{surface.read(size,turn,out.data(),size.bytes()-1);});
            reject([&]{surface.read(size,4,out.data(),size.bytes());});
        }
        // A uniform texture exercises non-integer scale and padded row pitch.
        std::fill(pixels.begin(),pixels.end(),0xff1485e1u);
        texture=nullptr;
        ds::checked(device->CreateTexture2D(&desc,&content,texture.put()));
        surface.copy(texture.get(),landscape,0);
        FrameSize reduced{97,63};
        for(unsigned turn=0;turn<4;++turn){
            surface.read(reduced,turn,out.data(),reduced.bytes());
            for(unsigned i=0;i<reduced.bytes()/4;++i)ds::valid(out[i]==pixels[0]);
        }
        std::printf("%s: 4 rotations, %u full and %u scaled pixels, release and rejection checks passed\n",
                    driver==D3D_DRIVER_TYPE_HARDWARE?"hardware":"warp",w*h*4,97*63*4);
    }
    return 0;
} catch(winrt::hresult_error const& err) {
    std::printf("HRESULT %08lx\n",long(err.code()));return 5;
}
