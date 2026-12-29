// Offline D3D11 -> CUDA -> cuDLA input transport. No inference, capture,
// user input, live session, model or persistent route selection.
// Build with benchmark_dla_bridge.ps1 and the same shader sources as stream.cpp.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <array>
#include <bit>
#include <chrono>
#include <cstdio>
#include <cwchar>
#include <string_view>
#include <vector>
#include <downscale.h>
#include <layout_scale.h>
#include "../scripts/edge_compute.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"oleaut32.lib")

namespace {
using winrt::com_ptr;
using skyuse::edges::check;
using Time = std::chrono::steady_clock;
using Address = std::uint64_t;
using Handle = void*;
static_assert(sizeof(Handle)==8);

struct Failure { char const* reason; long code=0; };
void require(bool ok,char const* reason) { if(!ok)throw Failure{reason}; }
double ms(Time::time_point start) {
    return std::chrono::duration<double,std::milli>(Time::now()-start).count();
}
Failure cleanupError{};
template<class F> struct Cleanup {
    F action;
    bool active=true;
    void finish(){active=false;action();}
    ~Cleanup(){
        if(active)try{finish();}catch(Failure const& e){if(!cleanupError.reason)cleanupError=e;}
    }
};

// Only the documented 64-bit entry points used here. No CUDA SDK, primary
// CUDA context, automatic discovery of third-party libraries or fallback.
struct Library {
    HMODULE h;
    explicit Library(wchar_t const* name, DWORD flags):h(LoadLibraryExW(name,nullptr,flags)) {
        if(!h)throw Failure{"load_library",static_cast<long>(GetLastError())};
    }
    Library(Library const&)=delete;
    ~Library(){FreeLibrary(h);}
};
template<class... Args> struct Api {
    int (WINAPI *fn)(Args...);
    char const* name;
    Api(Library const& lib,char const* sym):name(sym){
        auto p=GetProcAddress(lib.h,sym);
        require(p!=nullptr,name);
        static_assert(sizeof(p)==sizeof(fn));
        std::memcpy(&fn,&p,sizeof(p));
    }
    void operator()(Args... args) const {
        int result=fn(args...);
        if(result)throw Failure{name,result};
    }
};
struct Cuda {
    Library driver{L"nvcuda.dll",LOAD_LIBRARY_SEARCH_SYSTEM32};
    Api<UINT> init{driver,"cuInit"};
    Api<int*> count{driver,"cuDeviceGetCount"};
    Api<int*,int> device{driver,"cuDeviceGet"};
    Api<char*,UINT*,int> luid{driver,"cuDeviceGetLuid"};
    Api<int*,IDXGIAdapter*> match{driver,"cuD3D11GetDevice"};
    Api<Handle*> current{driver,"cuCtxGetCurrent"};
    Api<Handle*,UINT,int> create{driver,"cuCtxCreate_v2"};
    Api<Handle> destroy{driver,"cuCtxDestroy_v2"};
    Api<Handle*,void const*> module{driver,"cuModuleLoadData"};
    Api<Handle> unload{driver,"cuModuleUnload"};
    Api<Handle*,Handle,char const*> function{driver,"cuModuleGetFunction"};
    Api<Address*,size_t> alloc{driver,"cuMemAlloc_v2"};
    Api<Address> release{driver,"cuMemFree_v2"};
    Api<Address,void const*,size_t> upload{driver,"cuMemcpyHtoD_v2"};
    Api<void*,Address,size_t> download{driver,"cuMemcpyDtoH_v2"};
    Api<Address,BYTE,size_t> fill{driver,"cuMemsetD8_v2"};
    Api<Handle*,ID3D11Resource*,UINT> enroll{driver,"cuGraphicsD3D11RegisterResource"};
    Api<Handle> retire{driver,"cuGraphicsUnregisterResource"};
    Api<UINT,Handle*,Handle> map{driver,"cuGraphicsMapResources"};
    Api<UINT,Handle*,Handle> unmap{driver,"cuGraphicsUnmapResources"};
    Api<Address*,size_t*,Handle> pointer{driver,"cuGraphicsResourceGetMappedPointer_v2"};
    Api<Handle,UINT,UINT,UINT,UINT,UINT,UINT,UINT,Handle,void**,void**> launch{driver,"cuLaunchKernel"};
    Api<> sync{driver,"cuCtxSynchronize"};
};
struct Dla {
    Library library;
    explicit Dla(wchar_t const* path):library(path,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32){}
    Api<Address*> version{library,"cudlaGetVersion"};
    Api<Address*> count{library,"cudlaDeviceGetCount"};
    Api<Address,Handle*,UINT> create{library,"cudlaCreateDevice"};
    Api<Handle> close{library,"cudlaDestroyDevice"};
    Api<Handle,Address const*,size_t,Address**,UINT> enroll{library,"cudlaMemRegister"};
    Api<Handle,Address*> retire{library,"cudlaMemUnregister"};
};

// BGRX -> TensorRT Windows ARM boundary layout. FP32 uses LINEAR 1x3xHxW.
// FP16 uses CHW16 1x1xHxWx16. Explicitly zero all thirteen padding lanes.
// Ignore alpha, which can also carry a layout mask.
constexpr char convert[]=R"PTX(
.version 6.0
.target sm_52
.address_size 64
.visible .entry planar(
    .param .u64 source, .param .u64 target,
    .param .u32 count, .param .u32 unit)
{
    .reg .b64 %d<10>;
    .reg .b32 %r<16>;
    .reg .f32 %f<4>;
    .reg .b16 %h<4>;
    .reg .pred %p<3>;
    ld.param.u64 %d0,[source];
    ld.param.u64 %d1,[target];
    ld.param.u32 %r0,[count];
    ld.param.u32 %r1,[unit];
    mov.u32 %r2,%ctaid.x;
    mov.u32 %r3,%ntid.x;
    mov.u32 %r4,%tid.x;
    mad.lo.u32 %r5,%r2,%r3,%r4;
    setp.ge.u32 %p0,%r5,%r0;
    @%p0 bra done;
    mul.wide.u32 %d2,%r5,4;
    add.u64 %d3,%d0,%d2;
    ld.global.u32 %r6,[%d3];
    bfe.u32 %r7,%r6,16,8;
    bfe.u32 %r8,%r6,8,8;
    and.b32 %r9,%r6,255;
    cvt.rn.f32.u32 %f0,%r7;
    cvt.rn.f32.u32 %f1,%r8;
    cvt.rn.f32.u32 %f2,%r9;
    mul.wide.u32 %d4,%r5,%r1;
    mul.wide.u32 %d5,%r0,%r1;
    add.u64 %d6,%d1,%d4;
    add.u64 %d7,%d6,%d5;
    add.u64 %d8,%d7,%d5;
    setp.eq.u32 %p1,%r1,2;
    @%p1 bra halfwrite;
    st.global.f32 [%d6],%f0;
    st.global.f32 [%d7],%f1;
    st.global.f32 [%d8],%f2;
    bra done;
halfwrite:
    cvt.rn.f16.f32 %h0,%f0;
    cvt.rn.f16.f32 %h1,%f1;
    cvt.rn.f16.f32 %h2,%f2;
    mov.b16 %h3,0;
    mov.b32 %r10,{%h0,%h1};
    mov.b32 %r11,{%h2,%h3};
    mov.u32 %r12,0;
    mul.wide.u32 %d4,%r5,32;
    add.u64 %d6,%d1,%d4;
    st.global.v4.u32 [%d6],{%r10,%r11,%r12,%r12};
    st.global.v4.u32 [%d6+16],{%r12,%r12,%r12,%r12};
done:
    ret;
}
)PTX";

struct Context {
    Cuda cu;
    Dla dla;
    Handle ctx{},device{},module{},kernel{};
    Address version{};
    com_ptr<ID3D11Device> d3;
    com_ptr<ID3D11DeviceContext> immediate;
    com_ptr<ID3D11ComputeShader> scale,layout;
    com_ptr<ID3D11SamplerState> sampler;
    explicit Context(wchar_t const* path):dla(path){}
    Context(Context const&)=delete;
    void open(){
        cu.init(0);
        Handle prior{};
        cu.current(&prior);
        require(!prior,"foreign_context");
        int devices=0,ordinal=-1;
        cu.count(&devices);
        require(devices==1,"need_one_cuda_device");
        cu.device(&ordinal,0);
        LUID key{};UINT nodes=0;
        cu.luid(reinterpret_cast<char*>(&key),&nodes,ordinal);
        require(nodes && (key.HighPart||key.LowPart),"no_device_identity");
        auto adapter=skyuse::edges::match(key.LowPart,static_cast<UINT>(key.HighPart));
        int mapped=-1;
        cu.match(&mapped,adapter.get());
        require(mapped==ordinal,"wrong_dxgi_device");
        check(D3D11CreateDevice(adapter.get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,
            d3.put(),nullptr,immediate.put()));
        check(d3->CreateComputeShader(scaled_shader,sizeof(scaled_shader),nullptr,scale.put()));
        check(d3->CreateComputeShader(layout_shader,sizeof(layout_shader),nullptr,layout.put()));
        D3D11_SAMPLER_DESC settings{};
        settings.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        settings.AddressU=settings.AddressV=settings.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        settings.MaxLOD=D3D11_FLOAT32_MAX;settings.ComparisonFunc=D3D11_COMPARISON_NEVER;
        check(d3->CreateSamplerState(&settings,sampler.put()));
        cu.create(&ctx,4,ordinal);
        cu.module(&module,convert);
        cu.function(&kernel,module,"planar");
        Address count=0;
        dla.version(&version);
        dla.count(&count);
        require(count==1,"need_one_dla");
        dla.create(0,&device,0);
        require(device!=nullptr,"no_dla");
    }
    ~Context(){
        Cleanup a{[&]{if(ctx)cu.destroy(ctx);}};
        Cleanup b{[&]{if(module)cu.unload(module);}};
        Cleanup c{[&]{if(device)dla.close(device);}};
    }
};

// Every value 0..255 is exactly representable in both precisions.
std::uint16_t fp16(unsigned v){
    if(!v)return 0;
    auto u=std::bit_cast<UINT>(float(v));
    return std::uint16_t((u>>13)-(112u<<10));
}

struct Pattern {
    com_ptr<ID3D11ShaderResourceView> source;
    std::vector<UINT> pixels;
    std::vector<float> fp32;
    std::vector<std::uint16_t> half;
    std::vector<BYTE> mask;
    void create(Context& c,UINT w,UINT h,UINT variant){
        UINT n=w*h,tw=2*w+8,th=2*h+8;
        pixels.resize(n);
        fp32.resize(n*3);
        half.assign(n*16,0);
        mask.assign(n,0);
        std::vector<UINT> src(tw*th,0xff51faaa);
        UINT seed=(variant+2)*10513;
        for(UINT y=0;y<h;++y)for(UINT x=0;x<w;++x){
            UINT i=y*w+x,color=0;
            for(UINT k=0;k<3;++k){
                seed=1664525u*seed+1013904223u;
                UINT value=seed>>24;
                if(variant==1)value=(x+5*y+59*k)&255;
                if(variant==2)value=(x%7==0?23u:((y%5==1)?24u:0u))+42*k;
                if(variant==3)value=(x/57+y/25)%2?(205+11*k):(12+29*k);
                color|=value<<(16-8*k);
                fp32[i+n*k]=float(value);
                half[16*i+k]=fp16(value);
                if(x&&y&&(std::abs(int(value)-int(fp32[i+n*k-1]))>=24 ||
                          std::abs(int(value)-int(fp32[i+n*k-w]))>=24))mask[i]=255;
            }
            pixels[i]=color|0xff000000u;
            // Each 2x2 cell has a distinct color. Four taps therefore have an
            // exact answer even before rounding. Poison the outside of the crop.
            for(UINT dy=0;dy<2;++dy)for(UINT dx=0;dx<2;++dx)
                src[(2*y+dy+4)*tw+2*x+dx+4]=color|((seed&255u)<<24);
        }
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width=tw;desc.Height=th;desc.MipLevels=desc.ArraySize=1;
        desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;desc.SampleDesc.Count=1;
        desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA init{src.data(),tw*4,0};
        com_ptr<ID3D11Texture2D> texture;
        check(c.d3->CreateTexture2D(&desc,&init,texture.put()));
        check(c.d3->CreateShaderResourceView(texture.get(),nullptr,source.put()));
    }
};

struct Surface {
    com_ptr<ID3D11Buffer> buffer;
    com_ptr<ID3D11UnorderedAccessView> writer;
    void create(Context& c,UINT n){
        D3D11_BUFFER_DESC b{};b.ByteWidth=n*4;
        b.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
        b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;b.StructureByteStride=4;
        check(c.d3->CreateBuffer(&b,nullptr,buffer.put()));
        D3D11_UNORDERED_ACCESS_VIEW_DESC view{};
        view.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;view.Buffer.NumElements=n;
        check(c.d3->CreateUnorderedAccessView(buffer.get(),&view,writer.put()));
    }
};
constexpr UINT routes=6, samples=102, warm=12;
constexpr std::array<char const*,routes> labels={
    "edges_native","edges_d3d11","via_host_fp32","direct_fp32","via_host_fp16","direct_fp16"
};
constexpr std::array<char const*,routes> together={
    "host_fp32","shared_fp32","cuda_readback_fp32","host_fp16","shared_fp16","cuda_readback_fp16"
};
struct Row {
    UINT w,h;
    double resource{};
    std::array<double,2> bindings{};
    std::array<std::array<double,samples>,routes> times{};
    void print(bool dual) {
        std::printf("{\"size\":[%u,%u],\"enroll_d3d11_ms\":%.5f,"
            "\"enroll_dla_ms\":{\"float32\":%.5f,\"float16\":%.5f},"
            "\"samples_per_route\":%u,\"earlier_checks_per_route\":%u,\"routes\":{",
            w,h,resource,bindings[0],bindings[1],samples,warm);
        for(UINT i=0;i<routes;++i){
            auto t=times[i];
            std::sort(t.begin(),t.end());
            std::printf("%s\"%s\":{\"median_ms\":%.6f,\"p95_ms\":%.6f,\"exact\":true",
                i?",":"",(dual?together:labels)[i],(t[samples/2-1]+t[samples/2])*.5,t[(samples*95+99)/100-1]);
            if(dual && i%3){
                UINT wins=0;
                for(UINT j=0;j<samples;++j){
                    t[j]=times[i-i%3][j]-times[i][j];
                    if(t[j]>0)++wins;
                }
                std::sort(t.begin(),t.end());
                std::printf(",\"faster_than_host\":%u,\"paired_saving_ms\":%.6f",
                    wins,(t[samples/2-1]+t[samples/2])*.5);
            }
            std::printf("}");
        }
        std::printf("}}");
    }
};

Row run(Context& c,UINT w,UINT h,bool dual) {
    auto& cu=c.cu;
    Row row{w,h};
    UINT n=w*h;
    size_t pixelBytes=size_t(n)*4;
    std::array<Pattern,4> patterns;
    for(UINT k=0;k<patterns.size();++k)patterns[k].create(c,w,h,k);
    Surface normal,shared;
    normal.create(c,n);shared.create(c,n);
    com_ptr<ID3D11Buffer> staging,constants;
    D3D11_BUFFER_DESC b{};
    b.ByteWidth=n*4;b.Usage=D3D11_USAGE_STAGING;b.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    check(c.d3->CreateBuffer(&b,nullptr,staging.put()));
    b={};b.ByteWidth=32;b.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
    check(c.d3->CreateBuffer(&b,nullptr,constants.put()));
    struct Layout{float x,y,rw,rh;UINT width,height,bgra,pad;};
    Layout params{4,4,float(2*w),float(2*h),w,h,1,0};
    static_assert(sizeof(params)==32);
    auto ctx=c.immediate.get();
    ctx->UpdateSubresource(constants.get(),0,nullptr,&params,0,0);
    auto cb=constants.get();
    ctx->CSSetConstantBuffers(0,1,&cb);
    Cleanup reset{[&]{ctx->ClearState();ctx->Flush();}};

    // Write only to private CUDA allocations. The cross-API resource is a
    // persistent D3D buffer, not the original texture or an external handle.
    auto start=Time::now();
    Handle resource{};
    cu.enroll(&resource,shared.buffer.get(),0);
    Cleanup unregister{[&]{cu.retire(resource);}};
    row.resource=ms(start);
    Address raw{};
    cu.alloc(&raw,pixelBytes);
    Cleanup release{[&]{cu.release(raw);}};
    std::array<Address,2> dst{};
    std::array<Address*,2> mapped{};
    Cleanup unbind{[&]{
        for(UINT i=0;i<2;++i){
            if(mapped[i])c.dla.retire(c.device,mapped[i]);
            if(dst[i])cu.release(dst[i]);
        }
    }};
    for(UINT i=0;i<2;++i){
        size_t bytes=size_t(n)*(i?16*sizeof(std::uint16_t):3*sizeof(float));
        cu.alloc(&dst[i],bytes);
        require(dst[i] && !(dst[i]&31u),"invalid_allocation");
        start=Time::now();
        c.dla.enroll(c.device,reinterpret_cast<Address const*>(dst[i]),bytes,&mapped[i],0);
        require(mapped[i]!=nullptr,"null_registration");
        row.bindings[i]=ms(start);
    }

    std::vector<UINT> pixels(n),tensor(8*n);
    std::vector<BYTE> mask(n);
    auto readback=[&]{
        D3D11_MAPPED_SUBRESOURCE read{};
        check(ctx->Map(staging.get(),0,D3D11_MAP_READ,0,&read));
        std::memcpy(pixels.data(),read.pData,pixelBytes);
        ctx->Unmap(staging.get(),0);
    };
    auto scale=[&](Pattern const& pattern,bool fused,bool interop){
        auto src=pattern.source.get();auto sm=c.sampler.get();
        auto out=(interop?shared:normal).writer.get();
        ctx->CSSetShader(fused?c.layout.get():c.scale.get(),nullptr,0);
        ctx->CSSetShaderResources(0,1,&src);
        ctx->CSSetSamplers(0,1,&sm);
        ctx->CSSetUnorderedAccessViews(0,1,&out,nullptr);
        ctx->Dispatch((w+7)/8,(h+7)/8,1);
        src=nullptr;out=nullptr;
        ctx->CSSetShaderResources(0,1,&src);
        ctx->CSSetUnorderedAccessViews(0,1,&out,nullptr);
    };
    auto planar=[&](Address input,Address output,UINT unit){
        void* args[]={&input,&output,&n,&unit};
        cu.launch(c.kernel,(n+127)/128,1,1,128,1,1,0,nullptr,args,nullptr);
    };
    // Counterbalance the order of the six paths. Each input changes across
    // rounds. Never count generation or the independent audit read as work.
    for(UINT round=0;round<warm+samples;++round){
        auto const& frame=patterns[(dual?round+round/routes:round)%patterns.size()];
        for(UINT step=0;step<routes;++step){
            const UINT i=(round+step)%routes;
            bool direct=dual ? i%3!=0 : i==3||i==5;
            bool half=dual ? i>=3 : i>=4;
            bool needTensor=dual||i>=2, needHost=dual||i<2;
            UINT unit=half?2u:4u;
            size_t bytes=size_t(n)*(half?16u:3u)*unit;
            auto out=dst[half?1:0];
            if(needTensor){cu.fill(out,0xff,bytes);cu.sync();}
            start=Time::now();
            scale(frame,dual||i==1,direct);
            if(!direct){
                ctx->CopyResource(staging.get(),normal.buffer.get());
                readback();
            }else if(dual && i%3==1){
                // Queue the only Direct3D copy before giving CUDA ownership.
                ctx->CopyResource(staging.get(),shared.buffer.get());
            }
            if(!needTensor){
                auto data=reinterpret_cast<BYTE const*>(pixels.data());
                if(i==0)skyuse::edges::cpu(w,h,data,mask.data());
                else skyuse::edges::unpack(n,data,mask.data());
            }else if(direct){
                cu.map(1,&resource,nullptr);
                Cleanup end{[&]{cu.unmap(1,&resource,nullptr);}};
                Address ptr{};size_t length=0;
                // The device address can change on each map.
                cu.pointer(&ptr,&length,resource);
                require(ptr && length>=pixelBytes,"invalid_surface_mapping");
                planar(ptr,out,unit);
                if(dual){
                    // The staging resource is distinct from the mapped one.
                    // Alternatively receive the BGRX bytes via CUDA itself.
                    if(i%3==1)readback();
                    else cu.download(pixels.data(),ptr,pixelBytes);
                    skyuse::edges::unpack(n,reinterpret_cast<BYTE const*>(pixels.data()),mask.data());
                }
                end.finish();
                cu.sync();
            }else{
                cu.upload(raw,pixels.data(),pixelBytes);
                planar(raw,out,unit);
                if(dual)skyuse::edges::unpack(n,reinterpret_cast<BYTE const*>(pixels.data()),mask.data());
                cu.sync();
            }
            double elapsed=ms(start);
            if(needHost){
                require(mask==frame.mask,"wrong_edge_mask");
                for(UINT j=0;j<n;++j)
                    require(!((pixels[j]^frame.pixels[j])&0xffffffu),"wrong_rgb");
            }
            if(needTensor){
                cu.download(tensor.data(),out,bytes);
                auto want=half?static_cast<void const*>(frame.half.data()):frame.fp32.data();
                require(std::memcmp(tensor.data(),want,bytes)==0,"wrong_input_tensor");
            }
            if(round>=warm)row.times[i][round-warm]=elapsed;
        }
    }
    cu.sync();
    check(c.d3->GetDeviceRemovedReason());
    return row;
}
} // namespace

int wmain(int argc,wchar_t** argv){
    try{
        const bool dual=argc==3 && std::wstring_view(argv[2])==L"--dual";
        require(argc==2||dual,"pass_trusted_local_cudla_dll");
        std::wstring_view path(argv[1]);
        require(path.size()>12 && path[1]==L':' && path[2]==L'\\' &&
                path.ends_with(L"\\cudla.dll") && path.find(L"..")==path.npos,"expected_local_cudla");
        std::vector<Row> rows;
        Address version=0;
        auto start=Time::now();
        double setup=0;
        {
            Context c(argv[1]);c.open();
            version=c.version;setup=ms(start);
            for(auto [w,h]:{std::pair{320u,192u},std::pair{640u,384u},std::pair{1024u,640u}}){
                rows.push_back(run(c,w,h,dual));
                if(cleanupError.reason)throw cleanupError;
            }
        }
        if(cleanupError.reason)throw cleanupError;
        std::printf("{\"method\":\"%s\",\"synthetic\":true,"
            "\"formats\":{\"fp16\":\"kCHW16\",\"fp32\":\"kLINEAR\"},\"zero_padding_channels\":13,"
            "\"capture\":false,\"inference_executed\":false,\"selected\":false,"
            "\"same_adapter\":true,\"registered_buffers\":6,\"released\":true,"
            "\"cudla\":%llu,\"setup_ms\":%.4f,\"results\":[",
            dual?"skyuse-d3d11-cuda-cudla-dual-v2":"skyuse-d3d11-cuda-cudla-v2",version,setup);
        for(size_t i=0;i<rows.size();++i){if(i)std::printf(",");rows[i].print(dual);}
        std::puts("]}");
        return 0;
    }catch(Failure const& e){
        std::printf("{\"failed\":\"%s\",\"code\":%ld,\"selected\":false,\"inference_executed\":false}\n",
            e.reason,e.code);
    }catch(winrt::hresult_error const& e){
        std::printf("{\"failed\":\"direct3d\",\"code\":\"0x%08X\",\"selected\":false}\n",UINT(e.code().value));
    }catch(...){
        std::puts("{\"failed\":\"unexpected_error\",\"selected\":false}");
    }
    return 1;
}
