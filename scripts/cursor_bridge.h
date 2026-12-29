// Public only inside the local library. One thread can own one independent sprite.
#pragma once
#include "cursor_effects.h"
namespace skyuse::cursor {
inline thread_local std::unique_ptr<Renderer> active;
}

extern "C" __declspec(dllexport) int __stdcall sky_cursor_open(
    unsigned edge,void const* atlas,unsigned capacity,HWND owned) noexcept {
    try{
        using namespace skyuse::cursor;
        if(active)return int(HRESULT_FROM_WIN32(ERROR_BUSY));
        if(owned && !ownedSurface(owned))return int(E_ACCESSDENIED);
        auto renderer=std::make_unique<Renderer>();
        renderer->open(edge,atlas,capacity,D3D_DRIVER_TYPE_HARDWARE);
        if(owned)renderer->composition(owned);
        active=std::move(renderer);
        return 0;
    }catch(...){return int(winrt::to_hresult());}
}

extern "C" __declspec(dllexport) int __stdcall sky_cursor_paint(
    void const* data,unsigned length,void* pixels,unsigned capacity) noexcept {
    try{
        using namespace skyuse::cursor;
        if(!active || !data || length!=sizeof(Style))return int(E_INVALIDARG);
        Style style{};
        std::memcpy(&style,data,sizeof(style));
        if(active->bound() && (pixels || capacity))return int(E_INVALIDARG);
        active->draw(style);
        if(active->bound())active->publish();
        else active->read(pixels,capacity);
        return 0;
    }catch(...){return int(winrt::to_hresult());}
}

extern "C" __declspec(dllexport) void __stdcall sky_cursor_close() noexcept {
    skyuse::cursor::active.reset();
}
