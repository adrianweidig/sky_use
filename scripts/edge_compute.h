#pragma once
#include <windows.h>
#include <dxgi1_6.h>
#include <d3d12.h>
#include <winrt/base.h>
#include <edge_mask_shader.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <memory>
#if defined(_M_ARM64)
#include <arm64_neon.h>
#elif defined(_M_X64) || (defined(_M_IX86_FP) && _M_IX86_FP>=2)
#include <emmintrin.h>
#endif
#pragma comment(lib,"dxgi.lib")

// This path receives a caller-owned RGBX crop. It never has a capture device,
// a window handle, a pointer to a feed or permission to create a capture.
namespace skyuse::edges {
using winrt::com_ptr;
constexpr UINT limit = 1280u*900u;
inline void check(HRESULT hr) { winrt::check_hresult(hr,{}); }

struct Adapter {
    UINT vendor, device, low, high, flags, dedicatedMiB;
    wchar_t model[128];
};
static_assert(sizeof(Adapter)==280);

struct Direct12 {
    HMODULE library = LoadLibraryExW(L"d3d12.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    decltype(&D3D12CreateDevice) create{};
    decltype(&D3D12SerializeRootSignature) serialize{};

    Direct12() {
        if(library) {
            auto a=GetProcAddress(library,"D3D12CreateDevice");
            auto b=GetProcAddress(library,"D3D12SerializeRootSignature");
            std::memcpy(&create,&a,sizeof(a));
            std::memcpy(&serialize,&b,sizeof(b));
        }
    }
    Direct12(Direct12 const&)=delete;
    Direct12& operator=(Direct12 const&)=delete;
    ~Direct12() { if(library)FreeLibrary(library); }
};

inline com_ptr<IDXGIFactory1> factory() {
    com_ptr<IDXGIFactory1> f;
    check(CreateDXGIFactory1(__uuidof(IDXGIFactory1),f.put_void()));
    return f;
}

inline bool suitable(DXGI_ADAPTER_DESC1 const& info) {
    return !(info.Flags & (DXGI_ADAPTER_FLAG_SOFTWARE|DXGI_ADAPTER_FLAG_REMOTE));
}

inline HRESULT describe(UINT index,Adapter& out) {
    com_ptr<IDXGIAdapter1> gpu;
    if(index>=32)return E_INVALIDARG;
    HRESULT hr=factory()->EnumAdapters1(index,gpu.put());
    if(hr==DXGI_ERROR_NOT_FOUND)return S_FALSE;
    check(hr);
    DXGI_ADAPTER_DESC1 desc{};
    check(gpu->GetDesc1(&desc));
    out={};
    if(!suitable(desc))return S_OK;
    out.vendor=desc.VendorId;
    out.device=desc.DeviceId;
    out.low=desc.AdapterLuid.LowPart;
    out.high=UINT(desc.AdapterLuid.HighPart);
    out.dedicatedMiB=UINT(desc.DedicatedVideoMemory/(1024u*1024u));
    std::copy_n(desc.Description,127,out.model);
    out.flags=1;
    Direct12 dx;
    if(dx.create && dx.serialize && SUCCEEDED(dx.create(gpu.get(),D3D_FEATURE_LEVEL_11_0,
            __uuidof(ID3D12Device),nullptr)))out.flags|=2;
    return S_OK;
}

inline com_ptr<IDXGIAdapter1> match(UINT low,UINT high) {
    auto f=factory();
    for(UINT i=0;i<32;++i) {
        com_ptr<IDXGIAdapter1> gpu;
        check(f->EnumAdapters1(i,gpu.put()));
        DXGI_ADAPTER_DESC1 info{};
        check(gpu->GetDesc1(&info));
        if(suitable(info) && info.AdapterLuid.LowPart==low && UINT(info.AdapterLuid.HighPart)==high)
            return gpu;
    }
    check(DXGI_ERROR_NOT_FOUND);
    return {};
}

inline void cpu(UINT w,UINT h,BYTE const* src,BYTE* dst) {
    std::memset(dst,0,w);
    const auto stride=4*w;
    for(UINT row=1;row<h;++row) {
        auto current=src+stride*row;
        auto above=current-stride;
        auto result=dst+row*w;
        result[0]=0;
        UINT x=1;
#if defined(_M_ARM64)
        for(;x+16<=w;x+=16) {
            const auto a=vld4q_u8(current+4*x);
            const auto l=vld4q_u8(current+4*x-4);
            const auto t=vld4q_u8(above+4*x);
            auto delta=vdupq_n_u8(0);
            for(unsigned c=0;c<3;c++) {
                delta=vmaxq_u8(delta,vabdq_u8(a.val[c],l.val[c]));
                delta=vmaxq_u8(delta,vabdq_u8(a.val[c],t.val[c]));
            }
            vst1q_u8(result+x,vcgeq_u8(delta,vdupq_n_u8(24)));
        }
#elif defined(_M_X64) || (defined(_M_IX86_FP) && _M_IX86_FP>=2)
        auto load=[](BYTE const* b){return _mm_loadu_si128(reinterpret_cast<__m128i const*>(b));};
        auto delta=[](__m128i a,__m128i b){return _mm_max_epu8(_mm_subs_epu8(a,b),_mm_subs_epu8(b,a));};
        for(;x+4<=w;x+=4) {
            const auto a=load(current+4*x);
            const auto d=_mm_max_epu8(delta(a,load(current+4*x-4)),delta(a,load(above+4*x)));
            // Saturate alpha to zero and ignore absolute differences through 23.
            const auto hit=_mm_subs_epu8(d,_mm_set1_epi32(int(0xff171717u)));
            const auto flat=_mm_cmpeq_epi32(hit,_mm_setzero_si128());
            const auto shorts=_mm_packs_epi32(flat,flat);
            const int bits=~_mm_cvtsi128_si32(_mm_packs_epi16(shorts,shorts));
            std::memcpy(result+x,&bits,4);
        }
#endif
        for(;x<w;++x) {
            UINT i=4*x;
            int edge=0;
            for(UINT c=0;c<3;++c) {
                int a=current[i+c];
                edge|=(std::abs(a-current[i+c-4])>=24)|(std::abs(a-above[i+c])>=24);
            }
            result[x]=BYTE(-edge);
        }
    }
}

// Read the fourth byte of the private, already downloaded BGRX layout pass.
// The ordinary region stream continues to return unmodified BGRA.
inline void unpack(UINT count,BYTE const* data,BYTE* mask) {
    UINT j=0;
#if defined(_M_ARM64)
    for(;j+16<=count;j+=16) {
        const auto group=vld4q_u8(data+4*j);
        vst1q_u8(mask+j,group.val[3]);
    }
#elif defined(_M_X64) || (defined(_M_IX86_FP) && _M_IX86_FP>=2)
    for(;j+4<=count;j+=4) {
        auto pix=_mm_loadu_si128(reinterpret_cast<__m128i const*>(data+4*j));
        auto high=_mm_srli_epi32(pix,24);
        auto packed=_mm_packs_epi32(high,high);
        int bits=_mm_cvtsi128_si32(_mm_packus_epi16(packed,packed));
        std::memcpy(mask+j,&bits,4);
    }
#endif
    for(;j<count;++j)mask[j]=data[4*j+3];
}

class Compute {
    Direct12 dx;
    com_ptr<ID3D12Device> device;
    com_ptr<ID3D12CommandQueue> queue;
    com_ptr<ID3D12CommandAllocator> allocator;
    com_ptr<ID3D12GraphicsCommandList> list;
    com_ptr<ID3D12RootSignature> root;
    com_ptr<ID3D12PipelineState> pipeline;
    com_ptr<ID3D12Resource> upload,mask,result;
    com_ptr<ID3D12Fence> fence;
    winrt::handle wake;
    UINT64 serial=0;
    BYTE* input=nullptr;
    BYTE* output=nullptr;

    void buffer(com_ptr<ID3D12Resource>& storage,D3D12_HEAP_TYPE heap,UINT length,
                D3D12_RESOURCE_STATES state,bool writable=false) {
        D3D12_HEAP_PROPERTIES props{};
        props.Type=heap;
        props.CreationNodeMask=props.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width=length;desc.Height=desc.DepthOrArraySize=desc.MipLevels=1;
        desc.SampleDesc.Count=1;
        desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if(writable)desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        check(device->CreateCommittedResource(&props,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,
                __uuidof(ID3D12Resource),storage.put_void()));
    }
    void transition(D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to) {
        D3D12_RESOURCE_BARRIER b{};
        b.Transition.pResource=mask.get();
        b.Transition.StateBefore=from;
        b.Transition.StateAfter=to;
        b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        list->ResourceBarrier(1,&b);
    }
    void finish() {
        check(queue->Signal(fence.get(),++serial));
        if(fence->GetCompletedValue()<serial) {
            check(fence->SetEventOnCompletion(serial,wake.get()));
            // The caller schedules GPU work off the input thread. A submitted
            // list owns its resources until completion or device removal.
            while(WaitForSingleObject(wake.get(),250)!=WAIT_OBJECT_0) {
                check(device->GetDeviceRemovedReason());
                if(fence->GetCompletedValue()>=serial)break;
            }
        }
        if(fence->GetCompletedValue()==UINT64_MAX)check(DXGI_ERROR_DEVICE_REMOVED);
    }
public:
    void open(IDXGIAdapter1* adapter) {
        if(!adapter || !dx.create || !dx.serialize)check(DXGI_ERROR_UNSUPPORTED);
        check(dx.create(adapter,D3D_FEATURE_LEVEL_11_0,__uuidof(ID3D12Device),device.put_void()));
        D3D12_COMMAND_QUEUE_DESC q{};
        q.Type=D3D12_COMMAND_LIST_TYPE_COMPUTE;
        check(device->CreateCommandQueue(&q,__uuidof(ID3D12CommandQueue),queue.put_void()));
        check(device->CreateCommandAllocator(q.Type,__uuidof(ID3D12CommandAllocator),allocator.put_void()));
        D3D12_ROOT_PARAMETER params[3]{};
        params[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
        params[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
        params[1].Descriptor.ShaderRegister=1;
        params[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[2].Constants.Num32BitValues=2;
        D3D12_ROOT_SIGNATURE_DESC signature{};
        signature.NumParameters=3;
        signature.pParameters=params;
        com_ptr<ID3DBlob> blob;
        check(dx.serialize(&signature,D3D_ROOT_SIGNATURE_VERSION_1,blob.put(),nullptr));
        check(device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),
                __uuidof(ID3D12RootSignature),root.put_void()));
        D3D12_COMPUTE_PIPELINE_STATE_DESC program{};
        program.pRootSignature=root.get();
        program.CS={edge_mask_shader,sizeof(edge_mask_shader)};
        check(device->CreateComputePipelineState(&program,__uuidof(ID3D12PipelineState),pipeline.put_void()));
        check(device->CreateCommandList(0,q.Type,allocator.get(),pipeline.get(),
                __uuidof(ID3D12GraphicsCommandList),list.put_void()));
        check(list->Close());
        buffer(upload,D3D12_HEAP_TYPE_UPLOAD,5*limit,D3D12_RESOURCE_STATE_GENERIC_READ);
        buffer(mask,D3D12_HEAP_TYPE_DEFAULT,limit,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,true);
        buffer(result,D3D12_HEAP_TYPE_READBACK,limit,D3D12_RESOURCE_STATE_COPY_DEST);
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,__uuidof(ID3D12Fence),fence.put_void()));
        wake.attach(CreateEventW(nullptr,FALSE,FALSE,nullptr));
        if(!wake)check(HRESULT_FROM_WIN32(GetLastError()));
        D3D12_RANGE empty{};
        check(upload->Map(0,&empty,reinterpret_cast<void**>(&input)));
        std::memset(input+4*limit,0,limit);
        check(result->Map(0,nullptr,reinterpret_cast<void**>(&output)));
    }

    void apply(UINT w,UINT h,BYTE const* src,BYTE* dst) {
        const UINT n=w*h, packed=(n+3u)&~3u;
        check(allocator->Reset());
        check(list->Reset(allocator.get(),pipeline.get()));
        list->SetComputeRootSignature(root.get());
        list->SetComputeRootShaderResourceView(0,upload->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(1,mask->GetGPUVirtualAddress());
        const UINT geometry[2]={w,n};
        list->SetComputeRoot32BitConstants(2,2,geometry,0);
        list->Dispatch((n+511)/512,1,1);
        transition(D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(result.get(),0,mask.get(),0,packed);
        transition(D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_COPY_DEST);
        list->CopyBufferRegion(mask.get(),0,upload.get(),4*limit,packed);
        transition(D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        check(list->Close());
        std::memcpy(input,src,n*4u);
        ID3D12CommandList* batch[]={list.get()};
        queue->ExecuteCommandLists(1,batch);
        finish();
        // The mapped buffers are externally visible and reused. Use block
        // stores even on write-combined upload heaps.
        std::memset(input,0,n*4u);
        std::memcpy(dst,output,n);
        std::memset(output,0,packed);
    }
    ~Compute() {
        if(input)upload->Unmap(0,nullptr);
        if(output)result->Unmap(0,nullptr);
    }
};

inline thread_local std::unique_ptr<Compute> current;
}

extern "C" __declspec(dllexport) int __stdcall sky_gpu_info(
    UINT index, skyuse::edges::Adapter* info,UINT capacity) noexcept {
    if(!info || capacity!=sizeof(*info))return E_INVALIDARG;
    *info={};
    try{return skyuse::edges::describe(index,*info);}
    catch(...){return int(winrt::to_hresult());}
}

extern "C" __declspec(dllexport) int __stdcall sky_edges_open(UINT low,UINT high) noexcept {
    using namespace skyuse::edges;
    if(current)return int(HRESULT_FROM_WIN32(ERROR_BUSY));
    try{
        auto ready=std::make_unique<Compute>();
        ready->open(match(low,high).get());
        current=std::move(ready);
        return S_OK;
    }catch(...){return int(winrt::to_hresult());}
}

extern "C" __declspec(dllexport) int __stdcall sky_edges_apply(
    UINT backend,UINT w,UINT h,BYTE const* src,UINT bytes,BYTE* dst,UINT capacity) noexcept {
    using namespace skyuse::edges;
    if(backend>1 || !src || !dst || !w || !h || w>16384 || h>16384 ||
        w*h>limit || bytes!=w*h*4 || capacity!=w*h)return E_INVALIDARG;
    if(backend==0){
        cpu(w,h,src,dst);
        return S_OK;
    }
    if(!current)return int(E_HANDLE);
    try{
        current->apply(w,h,src,dst);
        return S_OK;
    }catch(...){
        current.reset();
        return int(winrt::to_hresult());
    }
}

extern "C" __declspec(dllexport) void __stdcall sky_edges_close() noexcept {
    skyuse::edges::current.reset();
}
