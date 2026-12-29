// Optional, explicitly started by the tester inside the guest. The only capture
// target is this process's own window. No mouse, key, clipboard or saved frames.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <winrt/Windows.Data.Json.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <array>
#include <string>
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"user32.lib")
#pragma comment(lib,"gdi32.lib")

namespace {
using Call = wchar_t const* (__stdcall*)(wchar_t const*);
using Scale = int (__stdcall*)(unsigned,unsigned,int,int,int,int,int,int,unsigned char*,unsigned,double*);
constexpr COLORREF colors[] = { RGB(240,20,20), RGB(20,240,20), RGB(20,20,240) };
unsigned stage = 0;
std::wstring status = L"Lokaler Fenstertest läuft …";

LRESULT CALLBACK paint(HWND window, UINT msg, WPARAM w, LPARAM l) {
    if (msg == WM_DESTROY) { PostQuitMessage(0); return 0; }
    if (msg != WM_PAINT) return DefWindowProcW(window,msg,w,l);
    PAINTSTRUCT ps{};
    HDC dc = BeginPaint(window,&ps);
    RECT client{};
    GetClientRect(window,&client);
    FillRect(dc,&client,GetSysColorBrush(COLOR_WINDOW));
    if (stage < 3) {
        HBRUSH brush = CreateSolidBrush(colors[stage]);
        RECT panel{12,65,client.right-12,client.bottom-12};
        FillRect(dc,&panel,brush);
        DeleteObject(brush);
    }
    InflateRect(&client,-14,-12);
    SetTextColor(dc,GetSysColor(COLOR_WINDOWTEXT));
    SetBkMode(dc,TRANSPARENT);
    DrawTextW(dc,status.c_str(),-1,&client,DT_WORDBREAK|DT_NOPREFIX);
    EndPaint(window,&ps);
    return 0;
}

void redraw(HWND window) {
    RedrawWindow(window,nullptr,nullptr,RDW_INVALIDATE|RDW_UPDATENOW);
}

bool pump() {
    MSG msg{};
    while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) {
        if (msg.message == WM_QUIT) return false;
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return true;
}

std::wstring probe(HWND window) {
    std::wstring path(32768,0);
    DWORD length = GetModuleFileNameW(nullptr,path.data(),DWORD(path.size()));
    if (!length || length >= path.size()) return L"Programmpfad fehlt.";
    path.resize(length);
    path.resize(path.find_last_of(L'\\')+1);
    HMODULE stream = LoadLibraryExW((path + L"stream-31.dll").c_str(),nullptr,
                                    LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!stream) return L"SkyUse-Bibliothek konnte nicht geladen werden.";
    auto call = reinterpret_cast<Call>(GetProcAddress(stream,"sky_call"));
    auto scale = reinterpret_cast<Scale>(GetProcAddress(stream,"sky_region_scaled"));
    if (!call || !scale) return L"SkyUse-Schnittstelle fehlt.";
    std::wstring request = LR"({"cmd":"open","activate":false,"hwnd":)" +
        std::to_wstring(reinterpret_cast<uintptr_t>(window)) +
        L",\"pid\":" + std::to_wstring(GetCurrentProcessId()) + L"}";
    struct Close { Call call; ~Close() { call(LR"({"cmd":"close"})"); } } cleanup{call};
    auto data = winrt::Windows::Data::Json::JsonObject::Parse(call(request.c_str()));
    if (data.HasKey(L"error")) return data.GetNamedString(L"error").c_str();
    auto generation = unsigned(data.GetNamedNumber(L"generation"));
    auto bounds = data.GetNamedArray(L"bounds");
    int x = int(bounds.GetNumberAt(2))/2-16;
    int y = int(bounds.GetNumberAt(3))/2-16;
    unsigned last = 0;
    for (stage=0; stage<3; ++stage) {
        redraw(window);
        ULONGLONG deadline = GetTickCount64()+3000;
        for (;;) {
            if (!pump() || !IsWindow(window)) return L"Test beendet.";
            if (GetTickCount64() >= deadline) return L"Kein passendes neues Bild für Farbfläche " +
                std::to_wstring(stage+1) + L" von 3.";
            std::array<unsigned char,64> pixels{};
            double age = 0;
            int id = scale(generation,last,x,y,32,32,4,4,pixels.data(),unsigned(pixels.size()),&age);
            if (id < 0) return L"Fensteraufnahme oder Skalierung unterbrochen.";
            if (unsigned(id) <= last) continue;
            last = unsigned(id);
            bool matched = true;
            for (unsigned i=0; i<pixels.size(); i+=4) {
                for (unsigned channel=0; channel<3; ++channel) {
                    unsigned value = pixels[i+channel];
                    if (channel == 2-stage ? value < 170 : value > 95) matched=false;
                }
            }
            if (matched) break;
        }
    }
    std::wstring driver = data.GetNamedString(L"driver_request",L"unbekannt").c_str();
    return L"Bestanden. Drei Farben in getrennten Bildern erkannt. Angeforderter Grafiktreiber " +
        driver + L".\n\nGeprüft wurden Fensteraufnahme und Skalierung. Es gab keine Eingaben.";
}
}

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR,int) {
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WNDCLASSW cls{};
    cls.hInstance=instance;
    cls.lpszClassName=L"SkyUseGuestCaptureTest";
    cls.lpfnWndProc=paint;
    cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    if (!RegisterClassW(&cls)) return 1;
    HWND window = CreateWindowExW(WS_EX_NOACTIVATE,cls.lpszClassName,L"SkyUse – Fenstertest",
        WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU,40,40,520,320,nullptr,nullptr,instance,nullptr);
    if (!window) return 2;
    ShowWindow(window,SW_SHOWNOACTIVATE);
    redraw(window);
    try { status=probe(window); }
    catch (...) { status=L"Fenstertest abgebrochen. Keine bestätigte Aufnahme."; }
    if (!IsWindow(window)) return 3;
    stage=3;
    redraw(window);
    while (pump()) WaitMessage();
    return 0;
}
