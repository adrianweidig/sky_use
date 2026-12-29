#pragma once
#include <d3d11.h>
#include <winrt/base.h>

// WARP is a device fallback for guests without a hardware adapter. A denied
// capture, a lost device or an unrelated failure must not trigger a retry.
namespace skyuse {
template<class Create>
HRESULT choose_driver(Create create, bool& warp) {
    warp = false;
    HRESULT hr = create(D3D_DRIVER_TYPE_HARDWARE);
    if (hr != DXGI_ERROR_UNSUPPORTED) return hr;
    warp = true;
    return create(D3D_DRIVER_TYPE_WARP);
}

inline HRESULT create_device(D3D_DRIVER_TYPE driver, winrt::com_ptr<ID3D11Device>& device,
                             winrt::com_ptr<ID3D11DeviceContext>& context) {
    winrt::com_ptr<ID3D11Device> candidate;
    winrt::com_ptr<ID3D11DeviceContext> immediate;
    HRESULT hr = D3D11CreateDevice(nullptr, driver, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
        nullptr, 0, D3D11_SDK_VERSION, candidate.put(), nullptr, immediate.put());
    if (SUCCEEDED(hr)) {
        device = std::move(candidate);
        context = std::move(immediate);
    }
    return hr;
}
}
