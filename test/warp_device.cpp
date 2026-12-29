// Offline test. No HWND, capture, input or application launch.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <downscale.h>
#include <cstdio>
#include "../scripts/graphics_device.h"
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"d3d11.lib")

int main() try {
    using namespace winrt;
    init_apartment();
    bool warp = false;
    for (HRESULT expected : {S_OK, E_ACCESSDENIED, DXGI_ERROR_DEVICE_REMOVED}) {
        int calls = 0;
        HRESULT hr = skyuse::choose_driver([&](auto driver) {
            ++calls;
            return driver == D3D_DRIVER_TYPE_HARDWARE ? expected : E_UNEXPECTED;
        }, warp);
        if (calls != 1 || warp || hr != expected) return 1;
    }
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    int calls = 0;
    check_hresult(skyuse::choose_driver([&](auto driver) {
        ++calls;
        if (driver == D3D_DRIVER_TYPE_HARDWARE) return DXGI_ERROR_UNSUPPORTED;
        return skyuse::create_device(driver, device, context);
    }, warp));
    if (calls != 2 || !warp || !device || !context) return 2;

    com_ptr<::IInspectable> direct;
    check_hresult(CreateDirect3D11DeviceFromDXGIDevice(device.as<IDXGIDevice>().get(), direct.put()));
    com_ptr<ID3D11ComputeShader> shader;
    check_hresult(device->CreateComputeShader(scaled_shader, sizeof(scaled_shader), nullptr, shader.put()));
    constexpr unsigned pixels[4] = {0xff324576, 0xffca102f, 0xff10fb45, 0xff000000};
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = desc.Height = 2;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA data{pixels, 8, 0};
    com_ptr<ID3D11Texture2D> texture, copy;
    check_hresult(device->CreateTexture2D(&desc, &data, texture.put()));
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    check_hresult(device->CreateTexture2D(&desc, nullptr, copy.put()));
    context->CopyResource(copy.get(), texture.get());
    D3D11_MAPPED_SUBRESOURCE mapped{};
    check_hresult(context->Map(copy.get(), 0, D3D11_MAP_READ, 0, &mapped));
    auto row = static_cast<unsigned char const*>(mapped.pData);
    bool same = !memcmp(row, pixels, 8) && !memcmp(row + mapped.RowPitch, pixels + 2, 8);
    context->Unmap(copy.get(), 0);
    if (!same) return 3;
    puts("WARP device, WinRT bridge, shader creation and BGRA readback passed.");
    return 0;
} catch (winrt::hresult_error const& e) {
    fwprintf(stderr, L"WARP error %08x %ls\n", unsigned(e.code()), e.message().c_str());
    return 4;
}
