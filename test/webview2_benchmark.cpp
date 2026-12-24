// Optional WebView2 provider test. Own no-activate native window and synthetic
// markup. No screen capture, network navigation, user input or external window.
#include "../scripts/stream.cpp"
#include <wrl.h>
#include <WebView2.h>
#include <filesystem>
#include <iostream>

using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;

static wstring markup(){
    wstring html=LR"html(<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>body{margin:0}button,section{position:absolute;}button{width:140px;height:55px}
section{left:50px;top:270px;width:3000px;height:1660px;overflow:hidden}</style>
<button style="top:0;left:3771px;width:69px;height:48px">Close</button>
<button style="top:78px;left:3753px;width:60px;height:60px">Schließen</button>
<button style="top:78px;left:3753px;width:60px;height:60px">Schließen</button>
<section aria-label="Options">)html";
    for(unsigned i=0;i<360;i++)
        html+=L"<button style='left:"+std::to_wstring(10+(i%18)*165)+L"px;top:"+
            std::to_wstring(15+(i/18)*80)+L"px'>"+(i%20?L"Option":L"Schließen")+L"</button>";
    return html+L"</section>";
}

static int measure(HWND hwnd){
    init();
    unsigned failures=0;
    Feed sample;
    sample.win=hwnd;
    sample.pid=GetCurrentProcessId();
    sample.area=bounds(hwnd);
    sample.check();
    require(sample.area.w==3840 && sample.area.h==2088,L"Unexpected window dimensions.");
    for(auto roi:{Box{2960,0,880,200},Box{3740,70,95,80},Box{0,0,3840,2088}}){
        double start=now();
        try{
            IO scan=controls(sample,roi);
            auto list=scan.GetNamedArray(L"targets");
            unsigned matches=0,correct=0,other=0;
            for(uint32_t i=0;i<list.Size();i++){
                auto entry=list.GetObjectAt(i);
                if(entry.GetNamedString(L"label")==L"Close")other++;
                if(entry.GetNamedString(L"label")!=L"Schließen")continue;
                matches++;
                auto box=entry.GetNamedArray(L"box");
                if(box.GetNumberAt(0)==3753 && box.GetNumberAt(1)==78 &&
                   box.GetNumberAt(2)==60 && box.GetNumberAt(3)==60)correct++;
            }
            std::cout << "width="<<roi.w<<" count="<<list.Size()<<" matches="<<matches
                <<" exact_box="<<correct<<" other="<<other<<" visited="<<scan.GetNamedNumber(L"visited")
                <<" queries="<<scan.GetNamedNumber(L"queries")<<" ms="<<round((now()-start)*10)/10
                <<" incomplete="<<scan.GetNamedBoolean(L"incomplete")<<std::endl;
            if(roi.w<3840 && (scan.GetNamedBoolean(L"incomplete") || !correct ||
                    matches!=correct || other!=(roi.w==880?1u:0u)))failures++;
        }catch(hresult_error const& ex){
            std::cerr<<"UIA width="<<roi.w<<" error="<<to_string(ex.message())
                     <<" ms="<<round((now()-start)*10)/10<<std::endl;
            if(roi.w<3840)failures++;
        }
    }
    return failures?1:0;
}

int wmain(int argc,wchar_t**argv){
    if(argc!=2)return 2;
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    init_apartment(apartment_type::single_threaded);
    auto loader=LoadLibraryExW(argv[1],nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!loader)return 3;
    auto create=reinterpret_cast<decltype(&CreateCoreWebView2EnvironmentWithOptions)>(
        GetProcAddress(loader,"CreateCoreWebView2EnvironmentWithOptions"));
    if(!create)return 4;
    int x=GetSystemMetrics(SM_XVIRTUALSCREEN)-4000, y=GetSystemMetrics(SM_YVIRTUALSCREEN);
    HWND win=CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,L"STATIC",
        L"SkyUse synthetic web surface",WS_POPUP|WS_CLIPCHILDREN,x,y,3840,2088,
        nullptr,nullptr,nullptr,nullptr);
    if(!win || !SetWindowPos(win,HWND_BOTTOM,x,y,3840,2088,SWP_NOACTIVATE|SWP_SHOWWINDOW) ||
       owner(win)!=GetCurrentProcessId() || GetForegroundWindow()==win)return 5;
    ComPtr<ICoreWebView2Controller> controller;
    ComPtr<ICoreWebView2> view;
    EventRegistrationToken token{};
    std::atomic<bool> done=false;
    int status=6;
    double ready=0;
    auto loaded=Callback<ICoreWebView2NavigationCompletedEventHandler>(
            [&](ICoreWebView2*,ICoreWebView2NavigationCompletedEventArgs* args)->HRESULT{
                BOOL ok=FALSE;
                if(FAILED(args->get_IsSuccess(&ok)) || !ok){status=7;done=true;return E_FAIL;}
                ready=now()+550.;
                return S_OK;
            });
    auto opened=Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
            [&](HRESULT hr,ICoreWebView2Controller* created)->HRESULT{
                if(FAILED(hr)||!created){status=8;done=true;return E_FAIL;}
                controller=created;
                // Coordinates in this fixture are physical pixels. Real apps
                // choose their own rasterization and expose physical UIA boxes.
                ComPtr<ICoreWebView2Controller3> pixels;
                RECT r{0,0,3840,2088};
                if(FAILED(controller.As(&pixels)) || FAILED(pixels->put_ShouldDetectMonitorScaleChanges(FALSE)) ||
                   FAILED(pixels->put_RasterizationScale(1.0)) ||
                   FAILED(pixels->put_BoundsMode(COREWEBVIEW2_BOUNDS_MODE_USE_RAW_PIXELS)) ||
                   FAILED(controller->put_Bounds(r)) || FAILED(controller->put_ZoomFactor(1.0)) ||
                   FAILED(controller->get_CoreWebView2(&view)) ||
                   FAILED(view->add_NavigationCompleted(loaded.Get(),&token)) ||
                   FAILED(view->NavigateToString(markup().c_str()))){status=9;done=true;return E_FAIL;}
                return S_OK;
            });
    auto environment=Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
            [&](HRESULT hr,ICoreWebView2Environment* env)->HRESULT{
                ComPtr<ICoreWebView2Environment10> e;
                ComPtr<ICoreWebView2ControllerOptions> opts;
                if(FAILED(hr)||!env || FAILED(env->QueryInterface(IID_PPV_ARGS(&e))) ||
                   FAILED(e->CreateCoreWebView2ControllerOptions(&opts)) ||
                   FAILED(opts->put_IsInPrivateModeEnabled(TRUE)) ||
                   FAILED(e->CreateCoreWebView2ControllerWithOptions(win,opts.Get(),opened.Get()))){
                    status=10;done=true;return E_FAIL;
                }
                return S_OK;
            });
    auto profile=std::filesystem::absolute(L"synthetic-webview2-profile");
    if(FAILED(create(nullptr,profile.c_str(),nullptr,environment.Get())))return 11;
    std::thread worker;
    MSG msg{};
    double end=now()+22000;
    while(!done && now()<end){
        while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if(GetForegroundWindow()==win){status=12;break;}
        if(ready && now()>ready && !worker.joinable()){
            worker=std::thread([&]{
                try{status=measure(win);}
                catch(...){status=13;}
                done=true;
            });
        }
        MsgWaitForMultipleObjects(0,nullptr,FALSE,10,QS_ALLINPUT);
    }
    if(worker.joinable())worker.join();
    if(controller)controller->Close();
    DestroyWindow(win);
    return status;
}
