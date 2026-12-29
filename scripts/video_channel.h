#pragma once
// Included after Feed and its gate. There is only one output channel per
// existing capture. Opening this channel cannot create, replace or arm a feed.
namespace video_channel {
using skyuse::video::Codec;
using skyuse::video::InputPath;
using skyuse::video::Options;
using skyuse::video::Encoder;
using skyuse::video::Bytes;
using skyuse::video::verify;

struct Result {
    unsigned bytes,path,key,bitrate;
    long failure;
    unsigned reserved;
    int64_t pts;
    double age;
};
static_assert(sizeof(Result)==40);
inline std::shared_ptr<Feed> current(unsigned generation) {
    std::lock_guard lk(gate);
    if(!feed || cancelled || feed->ended || generation!=feed->generation)winrt::check_hresult(E_ABORT,{});
    return feed;
}
inline bool unsupported(HRESULT hr) {
    return hr==DXGI_ERROR_UNSUPPORTED || hr==E_NOINTERFACE || hr==E_NOTIMPL;
}

// The protected capture texture must not escape the frame lock. The copied
// NV12 texture is the only resource retained by the asynchronous encoder.
inline unsigned crop(Feed& f,VideoChannel& c,com_ptr<ID3D11Texture2D>& surface,
                     Bytes& bytes,double& stamp) {
    auto region=c.region;
    const unsigned w=c.options.w,h=c.options.h;
    if(!c.upload && !f.warp){
        std::lock_guard gl(f.gpu);
        try{
            std::lock_guard lk(f.lock);
            if(f.ended || cancelled)winrt::check_hresult(E_ABORT,{});
            if(!f.latest || f.seq<=c.frame || f.stamp<c.next)return 0;
            using Access=::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;
            com_ptr<Access> access;
            auto sourceSurface=f.latest.Surface();
            skyuse::video::check_hresult(winrt::get_unknown(sourceSurface)->QueryInterface(
                                        __uuidof(Access),access.put_void()));
            com_ptr<ID3D11Texture2D> source;
            skyuse::video::check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),source.put_void()));
            auto* view=f.videoProcessor.render(f.context.get(),source.get(),region.x,region.y,
                          {unsigned(region.w),unsigned(region.h),w,h});
            surface=skyuse::video::snapshot(f.context.get(),view);
            stamp=f.stamp;
            return unsigned(f.seq);
        }catch(hresult_error const& ex){
            if(!unsupported(ex.code()))throw;
            c.encoder.reset();c.upload=true;
        }
    }
    Bytes bgra(size_t(w)*h*4);
    auto seq=f.scaleFrame(c.frame,bgra.data(),&region,w,h,&stamp);
    if(!seq || stamp<c.next)return 0;
    bytes.resize(skyuse::video::frame_bytes(w,h));
    skyuse::video::convert(bgra.data(),4*w,w,h,bytes.data(),unsigned(bytes.size()));
    return seq;
}
} // namespace video_channel

extern "C" __declspec(dllexport) int __stdcall sky_codec_open(
    unsigned generation,int x,int y,int w,int h,unsigned dw,unsigned dh,unsigned fps,
    unsigned bitrate,unsigned interval,unsigned format,unsigned path,unsigned* token) noexcept {
    try{
        init();
        using namespace video_channel;
        auto s=current(generation);
        s->check();
        verify(token && x>=0 && y>=0 && w>=4 && h>=4 && w<=s->area.w && h<=s->area.h &&
               x<=s->area.w-w && y<=s->area.h-h && dw<=unsigned(w) && dh<=unsigned(h) &&
               path>=1 && path<=3 && format>=1 && format<=3);
        Options options{dw,dh,fps,bitrate,interval,format==2?Codec::hevc:Codec::h264,format==3};
        options.validate();
        std::lock_guard lk(s->codecLock);
        if(s->channel)winrt::check_hresult(HRESULT_FROM_WIN32(ERROR_BUSY),{});
        verify(current(generation)==s && s->channelIndex!=UINT_MAX);
        auto channel=std::make_unique<VideoChannel>();
        channel->region={x,y,w,h};channel->options=options;
        channel->preferred=InputPath(path);
        channel->upload=path!=1 || s->warp;
        *token=channel->token=++s->channelIndex;
        s->channel=std::move(channel);
        return 1;
    }catch(hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}

extern "C" __declspec(dllexport) int __stdcall sky_codec_next(
    unsigned generation,unsigned token,unsigned after,unsigned refresh,unsigned bitrate,
    uint8_t* dst,unsigned capacity,video_channel::Result* result) noexcept {
    try{
        init();
        using namespace video_channel;
        verify(dst && result && refresh<=1 && capacity>0 && capacity<=skyuse::video::packet_limit &&
               bitrate>=64000 && bitrate<=100000000);
        *result={};
        auto s=current(generation);
        std::unique_lock lock(s->codecLock,std::try_to_lock);
        if(!lock || !s->channel || s->channel->token!=token)return -1;
        auto& c=*s->channel;
        verify(after==c.frame);
        s->check();
        {
            std::unique_lock lk(s->lock);
            s->cv.wait_for(lk,40ms,[&]{return s->ended || cancelled || (s->seq>after && s->stamp>=c.next);});
            if(s->ended || cancelled)return -1;
            if(s->seq<=after || s->stamp<c.next)return 0;
        }
        com_ptr<ID3D11Texture2D> surface;
        Bytes bytes;
        double stamp=0;
        unsigned frame=crop(*s,c,surface,bytes,stamp);
        if(!frame)return 0;
        verify(frame>after && frame<=INT_MAX);
        if(!c.encoder){
            auto mode=surface?InputPath::direct:
                      (s->warp || c.preferred==InputPath::software?InputPath::software:InputPath::upload);
            c.options.bitrate=bitrate;
            c.encoder=std::make_unique<Encoder>(c.options,mode,surface?s->device.get():nullptr);
        }
        if(!c.frame)c.first=stamp;
        verify(current(generation)==s);
        c.encoder->set_bitrate(bitrate);
        auto packet=c.encoder->encode(std::llround((stamp-c.first)*10000.),refresh!=0,surface.get(),bytes);
        verify(packet.data.size()<=capacity);
        s->check();
        {
            std::lock_guard lk(gate);
            if(cancelled || feed!=s || s->ended)return -1;
            std::memcpy(dst,packet.data.data(),packet.data.size());
            *result={unsigned(packet.data.size()),unsigned(c.encoder->mode()),unsigned(packet.key),
                     c.encoder->bitrate(),c.encoder->failure(),0,packet.time,std::max(0.,now()-stamp)};
            c.frame=frame;
            // Keep cadence through small presentation jitter, never replay old frames.
            const double interval=1000./c.options.fps;
            c.next=std::max(stamp+interval*.9,c.next+interval);
        }
        return int(frame);
    }catch(hresult_error const& ex){return int(ex.code());}
    catch(...){return -1;}
}

extern "C" __declspec(dllexport) void __stdcall sky_codec_close(unsigned generation,unsigned token) noexcept {
    try{
        init();
        std::shared_ptr<Feed> s;
        {std::lock_guard lk(gate);s=feed;}
        if(!s || generation!=s->generation)return;
        std::lock_guard lk(s->codecLock);
        if(s->channel && token==s->channel->token)s->channel.reset();
    }catch(...){}
}
