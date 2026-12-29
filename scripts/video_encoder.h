#pragma once
// One bounded, in-process Windows Media Foundation encoder. All inputs are
// already isolated crops. No capture, device discovery outside MF, file or wire I/O.
#include "video_surface.h"
#include <mfapi.h>
#include <mfidl.h>
#include <mftransform.h>
#include <mferror.h>
#include <strmif.h>
#include <codecapi.h>
#include <d3d10.h>
#include <chrono>
#include <atomic>
#include <memory>
#include <span>
#include <array>
#include <utility>
#pragma comment(lib,"mfplat.lib")
#pragma comment(lib,"mfuuid.lib")
#pragma comment(lib,"strmiids.lib")
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"delayimp.lib")

namespace skyuse::video {
using Bytes = std::vector<byte>;
using View = std::span<const byte>;
enum class Codec : unsigned { h264=1, hevc=2 };
enum class InputPath : unsigned { direct=1, upload=2, software=3 };
constexpr unsigned packet_limit = 16U*1024*1024;

struct Options {
    unsigned w,h,fps,bitrate,interval;
    Codec codec;
    bool baseline=false;

    void validate() const {
        frame_bytes(w,h);
        verify(w>=64 && h>=64 && w<=8192 && h<=8192 && w*h<=16777216 &&
               fps>=1 && fps<=120 && bitrate>=64000 && bitrate<=100000000 &&
               interval>=1 && interval<=fps*60 &&
               (codec==Codec::h264 || (codec==Codec::hevc && !baseline)));
    }
};

struct Packet {
    Bytes data;
    bool key=false;
    LONGLONG time=0;
};

// MF may return Annex B or four-byte big-endian lengths. Cache the video
// parameter sets, so a client can start decoding on a requested refresh.
class NalStream {
    Codec codec;
    std::array<Bytes,3> parameters;
    static size_t prefix(View v,size_t i) {
        if(i+3>v.size() || v[i]!=0 || v[i+1]!=0)return 0;
        if(v[i+2]==1)return 3;
        return i+4<=v.size() && v[i+2]==0 && v[i+3]==1?4:0;
    }
    static void append(Bytes& to, View unit) {
        verify(to.size()+4+unit.size()<=packet_limit);
        to.insert(to.end(),{0,0,0,1});
        to.insert(to.end(),unit.begin(),unit.end());
    }
public:
    explicit NalStream(Codec value):codec(value){}
    bool constrained_baseline() const noexcept {
        const auto& sps=parameters[0];
        return codec==Codec::h264 && sps.size()>=4 && sps[1]==66 && (sps[2]&0x40)!=0;
    }
    Packet parse(View data,bool header=false) {
        verify(!data.empty() && data.size()<=packet_limit);
        bool frame=false, key=false;
        unsigned present=0;
        const bool avc=codec==Codec::h264;
        Bytes body;
        auto consume=[&](View unit){
            verify(unit.size()>=(avc?1U:2U) && !(unit.front()&0x80));
            const unsigned type=avc?(unit.front()&31):((unit.front()>>1)&63);
            if(avc ? (type>=1 && type<=5) : type<32)frame=true;
            if(avc ? type==5 : (type>=16 && type<=21))key=true;
            if(avc ? (type==7 || type==8) : (type>=32 && type<=34)){
                const auto index=type-(avc?7:32);
                verify(unit.size()<=65536);
                parameters[index].assign(unit.begin(),unit.end());
                present|=1U<<index;
            }
            if(!header)append(body,unit);
        };
        // Choose lengths only when the complete buffer is a sequence of
        // well-formed units. A length of 256 also begins with 00 00 01.
        auto length=[&](size_t i){
            return (size_t(data[i])<<24)|(size_t(data[i+1])<<16)|
                   (size_t(data[i+2])<<8)|data[i+3];
        };
        size_t pos=0;
        while(pos+4<=data.size()){
            const auto count=length(pos);
            if(!count || count>data.size()-pos-4)break;
            pos+=4+count;
        }
        if(pos==data.size()){
            for(pos=0;pos<data.size();){
                const auto n=length(pos);
                consume(data.subspan(pos+4,n));pos+=n+4;
            }
        } else {
            pos=0;
            while(pos<data.size() && !prefix(data,pos) && data[pos]==0)++pos;
            verify(prefix(data,pos)>0);
            while(pos<data.size()){
                const auto begin=pos+prefix(data,pos);
                pos=begin;
                while(pos<data.size() && !prefix(data,pos))++pos;
                consume(data.subspan(begin,pos-begin));
            }
        }
        if(header)return {};
        if(!frame)check_hresult(MF_E_INVALIDMEDIATYPE);
        Bytes out;
        if(key){
            const unsigned count=avc?2:3;
            for(unsigned k=0;k<count;++k){
                if(parameters[k].empty())check_hresult(MF_E_INVALIDMEDIATYPE);
                if(present!=((1U<<count)-1))append(out,parameters[k]);
            }
        }
        if(out.empty())out=std::move(body);
        else {
            verify(out.size()+body.size()<=packet_limit);
            out.insert(out.end(),body.begin(),body.end());
        }
        return {std::move(out),key,0};
    }
};

struct MediaPlatform {
    MediaPlatform(){
        // The base capture library remains usable on Windows N without MF.
        HMODULE library=LoadLibraryExW(L"mfplat.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        if(!library)check_hresult(HRESULT_FROM_WIN32(ERROR_MOD_NOT_FOUND));
        const auto hr=MFStartup(MF_VERSION,MFSTARTUP_NOSOCKET);
        FreeLibrary(library);check_hresult(hr);
    }
    ~MediaPlatform(){MFShutdown();}
    MediaPlatform(const MediaPlatform&)=delete;
    MediaPlatform& operator=(const MediaPlatform&)=delete;
};

struct Activations {
    IMFActivate** list=nullptr;
    UINT32 count=0;
    Activations(Codec codec,bool hardware) {
        MFT_REGISTER_TYPE_INFO in{MFMediaType_Video, MFVideoFormat_NV12};
        MFT_REGISTER_TYPE_INFO out{MFMediaType_Video,codec==Codec::h264?MFVideoFormat_H264:MFVideoFormat_HEVC};
        const auto flags=hardware?MFT_ENUM_FLAG_HARDWARE:MFT_ENUM_FLAG_SYNCMFT;
        check_hresult(MFTEnumEx(MFT_CATEGORY_VIDEO_ENCODER,flags|MFT_ENUM_FLAG_SORTANDFILTER,
                                &in,&out,&list,&count));
    }
    ~Activations(){
        for(UINT32 i=0;i<count;++i)list[i]->Release();
        CoTaskMemFree(list);
    }
    Activations(const Activations&)=delete;
    Activations& operator=(const Activations&)=delete;
};

class BufferLock {
    IMFMediaBuffer* buffer;
public:
    BYTE* data=nullptr;
    DWORD size=0,used=0;
    explicit BufferLock(IMFMediaBuffer* b):buffer(b){check_hresult(b->Lock(&data,&size,&used));}
    ~BufferLock(){buffer->Unlock();}
    BufferLock(const BufferLock&)=delete;
    BufferLock& operator=(const BufferLock&)=delete;
};

inline com_ptr<IMFSample> sample_for(IMFMediaBuffer* buffer) {
    com_ptr<IMFSample> s;
    check_hresult(MFCreateSample(s.put()));
    check_hresult(s->AddBuffer(buffer));
    return s;
}

inline com_ptr<IMFSample> memory_sample(unsigned n,View source={}) {
    com_ptr<IMFMediaBuffer> buffer;
    check_hresult(MFCreateMemoryBuffer(n,buffer.put()));
    if(!source.empty()){
        {BufferLock locked(buffer.get());
         verify(source.size()<=locked.size);
         std::memcpy(locked.data,source.data(),source.size());}
        check_hresult(buffer->SetCurrentLength(DWORD(source.size())));
    }
    return sample_for(buffer.get());
}

inline com_ptr<IMFSample> surface_sample(ID3D11Texture2D* surface) {
    com_ptr<IMFMediaBuffer> buffer;
    check_hresult(MFCreateDXGISurfaceBuffer(__uuidof(ID3D11Texture2D),surface,0,FALSE,buffer.put()));
    DWORD capacity=0;
    check_hresult(buffer->GetMaxLength(&capacity));
    check_hresult(buffer->SetCurrentLength(capacity));
    return sample_for(buffer.get());
}

// The encoder is asynchronous. Let Media Foundation wake us on completion
// instead of rounding a millisecond polling loop up to a Windows timer tick.
class Ready final:public IMFAsyncCallback {
    std::atomic<ULONG> references{1};
    HANDLE signal=CreateEventW(nullptr,TRUE,FALSE,nullptr);
    com_ptr<IMFMediaEventGenerator> generator;
    com_ptr<IMFMediaEvent> event;
    HRESULT outcome=E_PENDING;
    ~Ready(){if(signal)CloseHandle(signal);}
public:
    STDMETHODIMP QueryInterface(REFIID id,void** ret) override {
        if(!ret)return E_POINTER;
        *ret=nullptr;
        if(id!=__uuidof(IUnknown) && id!=__uuidof(IMFAsyncCallback))return E_NOINTERFACE;
        *ret=static_cast<IMFAsyncCallback*>(this);AddRef();return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override {return ++references;}
    STDMETHODIMP_(ULONG) Release() override {
        ULONG left=--references;
        if(!left)delete this;
        return left;
    }
    STDMETHODIMP GetParameters(DWORD*,DWORD*) override {return E_NOTIMPL;}
    STDMETHODIMP Invoke(IMFAsyncResult* result) override {
        outcome=generator->EndGetEvent(result,event.put());
        generator=nullptr;
        SetEvent(signal);
        return S_OK;
    }
    static com_ptr<IMFMediaEvent> next(IMFMediaEventGenerator* events,DWORD ms) {
        com_ptr<Ready> ready;
        ready.attach(new Ready);
        if(!ready->signal)check_hresult(HRESULT_FROM_WIN32(GetLastError()));
        ready->generator.copy_from(events);
        check_hresult(events->BeginGetEvent(ready.get(),nullptr));
        auto status=WaitForSingleObject(ready->signal,ms);
        if(status!=WAIT_OBJECT_0)
            check_hresult(HRESULT_FROM_WIN32(status==WAIT_TIMEOUT?ERROR_TIMEOUT:GetLastError()));
        check_hresult(ready->outcome);
        return std::move(ready->event);
    }
};

class Transform {
    Options config;
    NalStream units;
    com_ptr<IMFActivate> activation;
    com_ptr<IMFDXGIDeviceManager> manager;
    com_ptr<IMFTransform> mft;
    com_ptr<ICodecAPI> controls;
    com_ptr<IMFMediaEventGenerator> events;
    MFT_OUTPUT_STREAM_INFO info{};
    DWORD input_id=0,output_id=0;
    unsigned requests=0,outputs=0;
    unsigned submitted=0;
    bool started=false;

    bool property(GUID const& k,ULONG value,bool boolean=false) noexcept {
        if(!controls)return false;
        VARIANT v{};v.vt=VARTYPE(boolean?VT_BOOL:VT_UI4);
        if(boolean)v.boolVal=value?VARIANT_TRUE:VARIANT_FALSE;
        else v.ulVal=value;
        return SUCCEEDED(controls->SetValue(&k,&v));
    }
    com_ptr<IMFMediaType> format(bool input) const {
        com_ptr<IMFMediaType> mt;
        check_hresult(MFCreateMediaType(mt.put()));
        check_hresult(mt->SetGUID(MF_MT_MAJOR_TYPE,MFMediaType_Video));
        const auto subtype=config.codec==Codec::h264?MFVideoFormat_H264:MFVideoFormat_HEVC;
        check_hresult(mt->SetGUID(MF_MT_SUBTYPE,input?MFVideoFormat_NV12:subtype));
        check_hresult(MFSetAttributeSize(mt.get(),MF_MT_FRAME_SIZE,config.w,config.h));
        check_hresult(MFSetAttributeRatio(mt.get(),MF_MT_FRAME_RATE,config.fps,1));
        check_hresult(MFSetAttributeRatio(mt.get(),MF_MT_PIXEL_ASPECT_RATIO,1,1));
        check_hresult(mt->SetUINT32(MF_MT_INTERLACE_MODE,MFVideoInterlace_Progressive));
        check_hresult(mt->SetUINT32(MF_MT_VIDEO_NOMINAL_RANGE,MFNominalRange_16_235));
        check_hresult(mt->SetUINT32(MF_MT_YUV_MATRIX,MFVideoTransferMatrix_BT709));
        check_hresult(mt->SetUINT32(MF_MT_VIDEO_PRIMARIES,MFVideoPrimaries_BT709));
        check_hresult(mt->SetUINT32(MF_MT_TRANSFER_FUNCTION,MFVideoTransFunc_709));
        if(input){
            check_hresult(mt->SetUINT32(MF_MT_DEFAULT_STRIDE,config.w));
            check_hresult(mt->SetUINT32(MF_MT_SAMPLE_SIZE,frame_bytes(config.w,config.h)));
            check_hresult(mt->SetUINT32(MF_MT_FIXED_SIZE_SAMPLES,TRUE));
        }else{
            check_hresult(mt->SetUINT32(MF_MT_AVG_BITRATE,config.bitrate));
            if(config.codec==Codec::h264){
                auto profile=config.baseline?eAVEncH264VProfile_Base:eAVEncH264VProfile_Main;
                check_hresult(mt->SetUINT32(MF_MT_MPEG2_PROFILE,profile));
            }else check_hresult(mt->SetUINT32(MF_MT_MPEG2_PROFILE,eAVEncH265VProfile_Main_420_8));
        }
        return mt;
    }

    void collect(bool input) {
        if(!events)return;
        auto& pending=input?requests:outputs;
        using namespace std::chrono;
        const auto deadline=steady_clock::now()+milliseconds(submitted<2?1000:250);
        while(!pending){
            auto left=ceil<milliseconds>(deadline-steady_clock::now()).count();
            if(left<=0)check_hresult(HRESULT_FROM_WIN32(ERROR_TIMEOUT));
            auto event=Ready::next(events.get(),DWORD(left));
            HRESULT hr=S_OK;
            MediaEventType type{};
            check_hresult(event->GetType(&type));
            check_hresult(event->GetStatus(&hr));check_hresult(hr);
            if(type==METransformNeedInput)++requests;
            else if(type==METransformHaveOutput)++outputs;
            else if(type==MEError)check_hresult(E_FAIL);
            if(requests>256 || outputs>64)check_hresult(E_UNEXPECTED);
        }
        --pending;
    }

    void parameters(){
        com_ptr<IMFMediaType> type;
        if(FAILED(mft->GetOutputCurrentType(output_id,type.put())))return;
        UINT32 size=0;
        if(FAILED(type->GetBlobSize(MF_MT_MPEG_SEQUENCE_HEADER,&size)) || !size || size>196608)return;
        Bytes header(size);
        check_hresult(type->GetBlob(MF_MT_MPEG_SEQUENCE_HEADER,header.data(),size,nullptr));
        units.parse(header,true);
    }
public:
    explicit Transform(Options opts):config(opts),units(opts.codec){}
    Transform(const Transform&)=delete;
    Transform& operator=(const Transform&)=delete;
    ~Transform() {
        if(started){
            mft->ProcessMessage(MFT_MESSAGE_COMMAND_FLUSH,0);
            mft->ProcessMessage(MFT_MESSAGE_NOTIFY_END_STREAMING,0);
        }
        if(activation)activation->ShutdownObject();
    }
    void open(IMFActivate* candidate,ID3D11Device* device) {
        activation.copy_from(candidate);
        check_hresult(activation->ActivateObject(__uuidof(IMFTransform),mft.put_void()));
        com_ptr<IMFAttributes> attrs;
        if(SUCCEEDED(mft->GetAttributes(attrs.put()))){
            if(MFGetAttributeUINT32(attrs.get(),MF_TRANSFORM_ASYNC,0)){
                check_hresult(attrs->SetUINT32(MF_TRANSFORM_ASYNC_UNLOCK,TRUE));
                check_hresult(mft->QueryInterface(__uuidof(IMFMediaEventGenerator),events.put_void()));
            }
            attrs->SetUINT32(MF_LOW_LATENCY,TRUE);
        }
        if(device){
            if(!attrs || !MFGetAttributeUINT32(attrs.get(),MF_SA_D3D11_AWARE,0))
                check_hresult(MF_E_UNSUPPORTED_D3D_TYPE);
            UINT token=0;
            check_hresult(MFCreateDXGIDeviceManager(&token,manager.put()));
            check_hresult(manager->ResetDevice(device,token));
            check_hresult(mft->ProcessMessage(MFT_MESSAGE_SET_D3D_MANAGER,ULONG_PTR(manager.get())));
        }
        DWORD ins=0,outs=0;
        check_hresult(mft->GetStreamCount(&ins,&outs));verify(ins==1 && outs==1);
        auto hr=mft->GetStreamIDs(1,&input_id,1,&output_id);
        if(hr!=E_NOTIMPL)check_hresult(hr);
        mft->QueryInterface(__uuidof(ICodecAPI),controls.put_void());
        property(CODECAPI_AVLowLatencyMode,1,true);
        property(CODECAPI_AVEncCommonRealTime,1,true);
        property(CODECAPI_AVEncMPVDefaultBPictureCount,0);
        property(CODECAPI_AVEncMPVGOPSize,config.interval);
        property(CODECAPI_AVEncCommonRateControlMode,eAVEncCommonRateControlMode_CBR);
        auto out=format(false), in=format(true);
        check_hresult(mft->SetOutputType(output_id,out.get(),0));
        check_hresult(mft->SetInputType(input_id,in.get(),0));
        check_hresult(mft->GetOutputStreamInfo(output_id,&info));
        parameters();
        check_hresult(mft->ProcessMessage(MFT_MESSAGE_NOTIFY_BEGIN_STREAMING,0));
        started=true;
        check_hresult(mft->ProcessMessage(MFT_MESSAGE_NOTIFY_START_OF_STREAM,0));
    }
    bool bitrate(unsigned bits) {
        if(bits==config.bitrate)return true;
        if(!property(CODECAPI_AVEncCommonMeanBitRate,bits))return false;
        config.bitrate=bits;return true;
    }
    Packet submit(IMFSample* input,LONGLONG pts,bool force) {
        const auto duration=(10000000LL+config.fps/2)/config.fps;
        check_hresult(input->SetSampleTime(pts));
        check_hresult(input->SetSampleDuration(duration));
        if(!submitted)check_hresult(input->SetUINT32(MFSampleExtension_Discontinuity,TRUE));
        collect(true);
        const bool refresh=!submitted || force || !(submitted%config.interval);
        if(refresh)property(CODECAPI_AVEncVideoForceKeyFrame,1);
        check_hresult(mft->ProcessInput(input_id,input,0));
        ++submitted;
        collect(false);
        com_ptr<IMFSample> owned;
        if(!(info.dwFlags&MFT_OUTPUT_STREAM_PROVIDES_SAMPLES)){
            verify(info.cbSize<=packet_limit);
            owned=memory_sample(std::max<unsigned>(info.cbSize,
                           std::min(packet_limit,config.w*config.h*2+65536U)));
        }
        MFT_OUTPUT_DATA_BUFFER output{};
        output.dwStreamID=output_id;output.pSample=owned.get();
        DWORD result=0;
        const auto hr=mft->ProcessOutput(0,1,&output,&result);
        com_ptr<IMFCollection> references;
        references.attach(output.pEvents);
        if(output.pSample!=owned.get())owned.attach(output.pSample);
        check_hresult(hr);
        if(!owned || (output.dwStatus&MFT_OUTPUT_DATA_BUFFER_INCOMPLETE))check_hresult(MF_E_INVALIDMEDIATYPE);
        LONGLONG encoded_time=0;
        check_hresult(owned->GetSampleTime(&encoded_time));
        if(encoded_time!=pts)check_hresult(MF_E_INVALID_TIMESTAMP);
        com_ptr<IMFMediaBuffer> buffer;
        check_hresult(owned->ConvertToContiguousBuffer(buffer.put()));
        BufferLock locked(buffer.get());
        if(submitted==1)parameters();
        auto packet=units.parse({locked.data,locked.used});
        if(refresh && !packet.key)check_hresult(MF_E_INVALIDMEDIATYPE);
        if(config.baseline && !units.constrained_baseline())check_hresult(MF_E_INVALIDMEDIATYPE);
        packet.time=encoded_time;
        return packet;
    }
};

inline bool fatal_video_error(HRESULT hr) noexcept {
    return hr==E_ACCESSDENIED || hr==E_OUTOFMEMORY || hr==E_ABORT ||
           hr==DXGI_ERROR_ACCESS_DENIED || hr==DXGI_ERROR_DEVICE_REMOVED ||
           hr==DXGI_ERROR_DEVICE_RESET || hr==DXGI_ERROR_DEVICE_HUNG ||
           hr==DXGI_ERROR_ACCESS_LOST || hr==DXGI_ERROR_DRIVER_INTERNAL_ERROR;
}

inline com_ptr<ID3D11Texture2D> snapshot(ID3D11DeviceContext* ctx,ID3D11Texture2D* surface) {
    com_ptr<ID3D11Device> device,source;
    ctx->GetDevice(device.put());surface->GetDevice(source.put());
    D3D11_TEXTURE2D_DESC desc{};
    surface->GetDesc(&desc);
    verify(device.get()==source.get() && desc.Format==DXGI_FORMAT_NV12 &&
           desc.ArraySize==1 && desc.MipLevels==1 && desc.SampleDesc.Count==1);
    auto copy=texture(device.get(),desc.Width,desc.Height,DXGI_FORMAT_NV12,D3D11_BIND_RENDER_TARGET);
    ctx->CopyResource(copy.get(),surface);
    return copy;
}

class Encoder {
    MediaPlatform runtime;
    Options settings;
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    std::unique_ptr<Transform> transform;
    InputPath path;
    LONGLONG previous=-1;
    HRESULT hardware_failure=S_OK;
    unsigned rejected=0;

    static void protect(ID3D11Device* input) {
        com_ptr<ID3D10Multithread> control;
        check_hresult(input->QueryInterface(__uuidof(ID3D10Multithread),control.put_void()));
        control->SetMultithreadProtected(TRUE);
    }
    void open(bool hardware) {
        Activations available(settings.codec,hardware);
        HRESULT last=MF_E_TOPO_CODEC_NOT_FOUND;
        for(UINT32 i=0;i<available.count;++i){
            try{
                auto next=std::make_unique<Transform>(settings);
                next->open(available.list[i],hardware?device.get():nullptr);
                transform=std::move(next);return;
            }catch(winrt::hresult_error const& ex){
                last=ex.code();
                if(fatal_video_error(last))throw;
            }
        }
        check_hresult(last);
    }
    Bytes read(ID3D11Texture2D* surface) {
        auto [w,h]=std::pair{settings.w,settings.h};
        auto staging=texture(device.get(),w,h,DXGI_FORMAT_NV12,0,true);
        Bytes raw(frame_bytes(w,h));
        context->CopyResource(staging.get(),surface);
        D3D11_MAPPED_SUBRESOURCE map{};
        check_hresult(context->Map(staging.get(),0,D3D11_MAP_READ,0,&map));
        for(unsigned row=0;row<h+h/2;++row)
            std::memcpy(raw.data()+size_t(row)*w,static_cast<byte*>(map.pData)+size_t(row)*map.RowPitch,w);
        context->Unmap(staging.get(),0);
        return raw;
    }
public:
    Encoder(Options opts,InputPath prefer,ID3D11Device* input=nullptr)
        :settings(opts),path(prefer){
        settings.validate();
        verify((prefer==InputPath::direct && input) || prefer==InputPath::upload ||
               prefer==InputPath::software);
        if(input){
            device.copy_from(input);device->GetImmediateContext(context.put());
            protect(input);
        }
        if(prefer!=InputPath::software){
            try {
                if(!device){
                    check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,
                       D3D11_CREATE_DEVICE_BGRA_SUPPORT|D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
                       nullptr,0,D3D11_SDK_VERSION,device.put(),nullptr,context.put()));
                    protect(device.get());
                }
                open(true);
            }catch(winrt::hresult_error const& ex){
                if(fatal_video_error(ex.code()))throw;
                hardware_failure=ex.code();
                path=InputPath::software;
            }
        }
        if(!transform)open(false);
    }
    HRESULT failure() const noexcept {return hardware_failure;}
    InputPath mode() const noexcept {return path;}
    unsigned bitrate() const noexcept {return settings.bitrate;}
    bool set_bitrate(unsigned bps) {
        verify(bps>=64000 && bps<=100000000);
        if(rejected==bps)return false;
        if(!transform->bitrate(bps)){rejected=bps;return false;}
        settings.bitrate=bps;rejected=0;return true;
    }
    Packet encode(LONGLONG pts,bool force,ID3D11Texture2D* surface,View pixels={}) {
        auto w=settings.w,h=settings.h;
        verify(pts>=0 && pts>previous && pts<INT64_MAX-10000000 &&
               ((surface && pixels.empty()) || (!surface && pixels.size()==frame_bytes(w,h))));
        if(surface){
            D3D11_TEXTURE2D_DESC desc{};surface->GetDesc(&desc);
            com_ptr<ID3D11Device> source;surface->GetDevice(source.put());
            verify(device && source.get()==device.get() && desc.Width==w && desc.Height==h &&
                   desc.Format==DXGI_FORMAT_NV12 && desc.ArraySize==1 && desc.MipLevels==1 &&
                   desc.SampleDesc.Count==1);
        }
        if(path!=InputPath::software){
            verify((path==InputPath::direct)==bool(surface));
            try{
                com_ptr<ID3D11Texture2D> upload;
                if(!surface)upload=texture(device.get(),w,h,DXGI_FORMAT_NV12,D3D11_BIND_RENDER_TARGET,
                                           false,pixels.data());
                auto sample=surface_sample(surface?surface:upload.get());
                auto result=transform->submit(sample.get(),pts,force);
                previous=pts;return result;
            }catch(winrt::hresult_error const& ex){
                if(fatal_video_error(ex.code()))throw;
                check_hresult(device->GetDeviceRemovedReason());
                hardware_failure=ex.code();transform.reset();
                path=InputPath::software;
                open(false);
            }
        }
        Bytes readback;
        if(surface){readback=read(surface);pixels=readback;}
        auto sample=memory_sample(unsigned(pixels.size()),pixels);
        auto result=transform->submit(sample.get(),pts,force);
        previous=pts;return result;
    }
};

} // namespace skyuse::video
