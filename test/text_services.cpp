// Windowless Microsoft RichEdit. This fixture has no HWND, OS input,
// foreground, clipboard, document filenames or process discovery.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <ole2.h>
#include <richedit.h>
#include <textserv.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <string_view>
#include "../scripts/input_logic.h"
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"oleaut32.lib")
#pragma comment(lib,"gdi32.lib")
#pragma comment(lib,"uuid.lib")

using Microsoft::WRL::ComPtr;
static void check(HRESULT hr) {if(FAILED(hr))throw hr;}
static void valid(bool value){if(!value)throw E_INVALIDARG;}

template<class T> static T symbol(HMODULE library,const char* name) {
    auto p=GetProcAddress(library,name);
    valid(p!=nullptr);
    T typed{};
    static_assert(sizeof(typed)==sizeof(p));
    std::memcpy(&typed,&p,sizeof(typed));
    return typed;
}

struct Host final:ITextHost{
    ULONG count=1;
    const IID& hostId;
    HDC dc=CreateCompatibleDC(nullptr);
    CHARFORMATW characters{};
    PARAFORMAT paragraph{};
    Host(const IID& iid):hostId(iid){
        characters.cbSize=sizeof(characters);
        characters.dwMask=CFM_FACE|CFM_SIZE|CFM_CHARSET|CFM_COLOR;
        characters.bCharSet=DEFAULT_CHARSET;
        characters.yHeight=240;
        wcscpy_s(characters.szFaceName,L"Segoe UI");
        paragraph.cbSize=sizeof(paragraph);
        paragraph.dwMask=PFM_ALIGNMENT;
        paragraph.wAlignment=PFA_LEFT;
    }
    ~Host(){if(dc)DeleteDC(dc);}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** out) override {
        if(!out)return E_POINTER;
        *out=nullptr;
        if(!IsEqualIID(id,hostId) && !IsEqualIID(id,IID_IUnknown))return E_NOINTERFACE;
        *out=static_cast<ITextHost*>(this);
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return ++count;}
    ULONG STDMETHODCALLTYPE Release() override {return --count;}
    HDC TxGetDC() override {return dc;}
    INT TxReleaseDC(HDC) override {return 1;}
    BOOL TxShowScrollBar(INT,BOOL) override {return FALSE;}
    BOOL TxEnableScrollBar(INT,INT) override {return FALSE;}
    BOOL TxSetScrollRange(INT,LONG,INT,BOOL) override {return FALSE;}
    BOOL TxSetScrollPos(INT,INT,BOOL) override {return FALSE;}
    void TxInvalidateRect(LPCRECT,BOOL) override {}
    void TxViewChange(BOOL) override {}
    BOOL TxCreateCaret(HBITMAP,INT,INT) override {return FALSE;}
    BOOL TxShowCaret(BOOL) override {return FALSE;}
    BOOL TxSetCaretPos(INT,INT) override {return FALSE;}
    BOOL TxSetTimer(UINT,UINT) override {return FALSE;}
    void TxKillTimer(UINT) override {}
    void TxScrollWindowEx(INT,INT,LPCRECT,LPCRECT,HRGN,LPRECT,UINT) override {}
    void TxSetCapture(BOOL) override {}
    void TxSetFocus() override {}
    void TxSetCursor(HCURSOR,BOOL) override {}
    BOOL TxScreenToClient(LPPOINT) override {return FALSE;}
    BOOL TxClientToScreen(LPPOINT) override {return FALSE;}
    HRESULT TxActivate(LONG*) override {return E_NOTIMPL;}
    HRESULT TxDeactivate(LONG) override {return E_NOTIMPL;}
    HRESULT TxGetClientRect(LPRECT r) override {*r={0,0,800,400};return S_OK;}
    HRESULT TxGetViewInset(LPRECT r) override {*r={};return S_OK;}
    HRESULT TxGetCharFormat(const CHARFORMATW** cf) override {*cf=&characters;return S_OK;}
    HRESULT TxGetParaFormat(const PARAFORMAT** pf) override {*pf=&paragraph;return S_OK;}
    COLORREF TxGetSysColor(int i) override {return i==COLOR_WINDOW?RGB(255,255,255):0;}
    HRESULT TxGetBackStyle(TXTBACKSTYLE* b) override {*b=TXTBACK_OPAQUE;return S_OK;}
    HRESULT TxGetMaxLength(DWORD* v) override {*v=32768;return S_OK;}
    HRESULT TxGetScrollBars(DWORD* v) override {*v=0;return S_OK;}
    HRESULT TxGetPasswordChar(TCHAR* ch) override {*ch=0;return S_OK;}
    HRESULT TxGetAcceleratorPos(LONG* p) override {*p=-1;return S_OK;}
    HRESULT TxGetExtent(LPSIZEL s) override {*s={21167,10583};return S_OK;}
    HRESULT OnTxCharFormatChange(const CHARFORMATW*) override {return S_OK;}
    HRESULT OnTxParaFormatChange(const PARAFORMAT*) override {return S_OK;}
    HRESULT TxGetPropertyBits(DWORD mask,DWORD* v) override {
        *v=mask&(TXTBIT_MULTILINE|TXTBIT_RICHTEXT|TXTBIT_WORDWRAP);
        return S_OK;
    }
    HRESULT TxNotify(DWORD,void*) override {return S_OK;}
    HIMC TxImmGetContext() override {return nullptr;}
    void TxImmReleaseContext(HIMC) override {}
    HRESULT TxGetSelectionBarWidth(LONG* w) override {*w=0;return S_OK;}
};

static void run(HMODULE module) {
    auto create=symbol<PCreateTextServices>(module,"CreateTextServices");
    auto close=symbol<PShutdownTextServices>(module,"ShutdownTextServices");
    Host host(*symbol<IID const*>(module,"IID_ITextHost"));
    valid(host.dc!=nullptr);
    ComPtr<IUnknown> obj;
    check(create(nullptr,&host,&obj));
    ComPtr<ITextServices> text;
    check(obj->QueryInterface(*symbol<IID const*>(module,"IID_ITextServices"),
                             reinterpret_cast<void**>(text.GetAddressOf())));
    auto edit=[&](UINT msg,WPARAM a=0,LPARAM b=0){
        LRESULT result{};
        check(text->TxSendMessage(msg,a,b,&result));
        return result;
    };
    auto read=[&]{
        BSTR data=nullptr;
        check(text->TxGetText(&data));
        std::wstring value(data?data:L"",SysStringLen(data));
        SysFreeString(data);
        // RichEdit includes its final paragraph mark in the document API.
        // All of these test strings are single-line.
        if(!value.empty() && value.back()==L'\r')value.pop_back();
        return value;
    };
    auto matches=[&](std::wstring const& expected,int step){
        auto got=read();
        if(got!=expected){
            std::printf("Mismatch in step %d: %zu expected units, got %zu, last 0x%x\n",
                        step,expected.size(),got.size(),got.empty()?0:unsigned(got.back()));
            throw E_FAIL;
        }
    };
    std::wstring seed=L"Umfang: Beispiel";
    check(text->TxSetText(seed.c_str()));
    matches(seed,1);
    edit(EM_SETSEL,8,16);
    edit(EM_REPLACESEL,TRUE,reinterpret_cast<LPARAM>(L"Größe"));
    matches(L"Umfang: Größe",2);
    valid(edit(EM_CANUNDO)!=0);
    edit(EM_UNDO);
    matches(seed,3);
    edit(EM_REDO);
    matches(L"Umfang: Größe",4);
    // Same scalar boundaries as the packet path. Direct document editing
    // exercises the text engine without synthesizing input events.
    unsigned total=0;
    int round=0;
    for(std::wstring source:{std::wstring(L"Prüfung für Öl und Äpfel"),
                std::wstring(L"Cafe\u0301, 21 \u20ac, 日本語, Ελληνικά"),
                std::wstring(L"Links \U0001F4C4 rechts \U0001F331"),
                std::wstring(L"العربية 2026"),std::wstring(4094,L'a')+L"\U0001F4DD"}){
        std::wstring_view chars(source);
        valid(skyuse_input::validText(chars));
        check(text->TxSetText(L""));
        edit(EM_SETSEL,0,0);
        for(std::size_t i=0;i<chars.size();){
            auto count=skyuse_input::unitSize(chars,i);
            std::wstring unit(chars.substr(i,count));
            edit(EM_REPLACESEL,TRUE,reinterpret_cast<LPARAM>(unit.c_str()));
            i+=count;++total;
        }
        matches(source,5+round++);
    }
    for(std::wstring item:{std::wstring(L"bad\nline"),std::wstring(4097,L'a'),
                           std::wstring(1,wchar_t(0xd800)),std::wstring(1,wchar_t(0xdc00))})
        valid(!skyuse_input::validText(std::wstring_view(item)));
    text.Reset();
    check(close(obj.Get()));
    obj.Reset();
    std::printf("Windowless RichEdit: replacement, undo, redo, %d multilingual cases, %u scalar insertions, 4 rejected strings\n",round,total);
}

int main() try {
    check(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED));
    HMODULE module=LoadLibraryExW(L"msftedit.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    valid(module!=nullptr);
    run(module);
    FreeLibrary(module);
    CoUninitialize();
    return 0;
} catch(HRESULT code) {
    std::printf("Text services HRESULT %08lx\n",static_cast<unsigned long>(code));
    return 1;
}
