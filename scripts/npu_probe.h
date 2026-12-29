#pragma once
// Explicit offline diagnostics only. A matching adapter, a D3D12 device
// and an executed inference are three different observations.
#include "edge_compute.h"
#include <array>
#if __has_include(<dxcore.h>) && __has_include(<DirectML.h>)
#include <dxcore.h>
#include <DirectML.h>
#define SKYUSE_HAS_NPU_PROBE 1
#endif

namespace skyuse::npu {
struct Row {
    unsigned flags;
    unsigned level;
    HRESULT d3d,dml;
    char name[192];
};
static_assert(sizeof(Row)==208);
constexpr unsigned limit=16;

#ifdef SKYUSE_HAS_NPU_PROBE
using winrt::com_ptr;

// Attribute GUIDs are public DXCore interface constants. Local values also
// support SDKs that have IDXCoreAdapter but lack the newer hardware aliases.
inline constexpr GUID neural={0xd46140c4,0xadd7,0x451b,{0x9e,0x56,0x06,0xfe,0x8c,0x3b,0x58,0xed}};
inline constexpr GUID generic={0xb71b0d41,0x1088,0x422f,{0xa2,0x7c,0x02,0x50,0xb7,0xd3,0xa9,0x88}};
inline constexpr GUID compute={0x248e2800,0xa793,0x4724,{0xab,0xaa,0x23,0xa6,0xde,0x1b,0xe0,0x90}};

class SystemModule {
    HMODULE value;
public:
    explicit SystemModule(const wchar_t* name):value(LoadLibraryExW(name,nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32)){}
    SystemModule(const SystemModule&)=delete;
    SystemModule& operator=(const SystemModule&)=delete;
    ~SystemModule(){if(value)FreeLibrary(value);}
    template<class T>
    T symbol(const char* name)const {
        T result{};
        if(value) {
            auto proc=GetProcAddress(value,name);
            static_assert(sizeof(result)==sizeof(proc));
            std::memcpy(&result,&proc,sizeof(result));
        }
        return result;
    }
};

inline void probe(IDXCoreAdapter* adapter,Row& item) {
    item.d3d=item.dml=E_NOTIMPL;
    bool hardware=false;
    edges::check(adapter->GetProperty(DXCoreAdapterProperty::IsHardware,&hardware));
    if(!hardware || !adapter->IsAttributeSupported(neural))return;
    item.flags=1u|(adapter->IsAttributeSupported(generic)?2u:0u)|
                  (adapter->IsAttributeSupported(compute)?4u:0u);
    std::array<char,1024> description{};
    if(SUCCEEDED(adapter->GetProperty(DXCoreAdapterProperty::DriverDescription,
                                      description.size(),description.data())))
        std::memcpy(item.name,description.data(),sizeof(item.name)-1);
    LUID id{};
    edges::check(adapter->GetProperty(DXCoreAdapterProperty::InstanceLuid,&id));
    edges::Direct12 dx;
    if(!dx.create)return;
    com_ptr<ID3D12Device> device;
    for(unsigned level:{0x100u,0x1000u,0xb000u}) {
        item.d3d=dx.create(adapter,D3D_FEATURE_LEVEL(level),__uuidof(ID3D12Device),device.put_void());
        if(SUCCEEDED(item.d3d) && device){
            auto seen=device->GetAdapterLuid();
            if(std::memcmp(&seen,&id,sizeof(LUID))) {
                item.d3d=E_UNEXPECTED;
                return;
            }
            item.level=level;
            item.flags|=8;
            break;
        }
        device=nullptr;
    }
    if(!device)return;
    SystemModule ml(L"DirectML.dll");
    auto create=ml.symbol<decltype(&DMLCreateDevice)>("DMLCreateDevice");
    if(!create)return;
    com_ptr<IDMLDevice> direct;
    item.dml=create(device.get(),DML_CREATE_DEVICE_FLAG_NONE,__uuidof(IDMLDevice),direct.put_void());
    if(SUCCEEDED(item.dml) && direct)item.flags|=16;
}

inline int enumerate(Row* records) {
    SystemModule module(L"dxcore.dll");
    using Create=HRESULT (WINAPI*)(REFIID,void**);
    auto factoryFn=module.symbol<Create>("DXCoreCreateAdapterFactory");
    if(!factoryFn)return -2;
    com_ptr<IDXCoreAdapterFactory> factory;
    edges::check(factoryFn(__uuidof(IDXCoreAdapterFactory),factory.put_void()));
    com_ptr<IDXCoreAdapterList> list;
    edges::check(factory->CreateAdapterList(1,&neural,__uuidof(IDXCoreAdapterList),list.put_void()));
    unsigned count=0;
    if(list->GetAdapterCount()>limit)return -3;
    for(unsigned i=0;i<list->GetAdapterCount();++i) {
        com_ptr<IDXCoreAdapter> adapter;
        edges::check(list->GetAdapter(i,__uuidof(IDXCoreAdapter),adapter.put_void()));
        Row item{};
        probe(adapter.get(),item);
        if(item.flags&1)records[count++]=item;
    }
    if(list->IsStale())return -3;
    return int(count);
}
#endif
} // namespace skyuse::npu

extern "C" __declspec(dllexport) int __stdcall sky_npu_probe(void* data,unsigned bytes) noexcept {
    namespace ns=skyuse::npu;
    if(!data || bytes!=sizeof(ns::Row)*ns::limit)return -1;
    std::memset(data,0,bytes);
#ifdef SKYUSE_HAS_NPU_PROBE
    try {
        std::array<ns::Row,ns::limit> rows{};
        int count=ns::enumerate(rows.data());
        if(count>0)std::memcpy(data,rows.data(),sizeof(ns::Row)*count);
        return count;
    } catch(...) {return -3;}
#else
    return -2;
#endif
}
