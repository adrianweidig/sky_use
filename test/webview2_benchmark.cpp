// Optional WebView2 provider test. Synthetic markup in a non-activating window.
// --draft-lab exposes only fixture controls for external SkyUse background tests.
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
    sample.monitor.bind(hwnd);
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

static wstring draftMarkup(){
    return LR"html(<!doctype html><meta charset="utf-8"><title>Local draft lab</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<style>body{margin:8px;font:16px sans-serif}button{height:32px;margin-right:8px}
textarea,div[contenteditable]{display:block;border:1px solid;margin:12px;width:590px;height:110px;overflow:auto;white-space:pre-wrap}
section{margin:12px;width:540px;height:108px}section>*{display:block;height:24px}</style>
<button>Lab room</button><button id="a">Plain empty</button><button id="b">Rich empty</button>
<button id="k">No key events</button>
<textarea aria-label="Plain note"></textarea>
<div role="textbox" aria-multiline="true" aria-label="Rich note" contenteditable="true"></div>
<section><span>Updated report</span><span>Report.txt</span><span id="progress">Idle</span></section>
<script>
const mark=(id,label)=>document.getElementById(id).textContent=label;
const expected="First paragraph\n\n"+String.fromCharCode(96).repeat(3)+"\n"+"sample line\n".repeat(22)+String.fromCharCode(96).repeat(3);
function check(el,id,prefix){
  let edits=0;
  el.addEventListener("input",()=>{
    edits++;
    const value=typeof el.value==="string"?el.value:el.innerText;
    mark(id,prefix+(edits!==1?" multiple inputs":value===expected?" verified":" mismatch"));
  });
}
check(document.querySelector("textarea"),"a","Plain");
check(document.querySelector("[contenteditable]"),"b","Rich");
document.addEventListener("keydown",()=>mark("k","Key detected"),true);
function startFixture(){
  mark("progress","Uploading");
  setTimeout(()=>{
    const a=document.createElement("a");
    a.href="#local";a.textContent="Download";
    document.getElementById("progress").replaceWith(a);
  },5200);
}
</script>)html";
}

int wmain(int argc,wchar_t**argv){
    bool lab=argc==3 && wstring(argv[2])==L"--draft-lab";
    if(argc!=2 && !lab)return 2;
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    init_apartment(apartment_type::single_threaded);
    auto loader=LoadLibraryExW(argv[1],nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!loader)return 3;
    auto create=reinterpret_cast<decltype(&CreateCoreWebView2EnvironmentWithOptions)>(
        GetProcAddress(loader,"CreateCoreWebView2EnvironmentWithOptions"));
    if(!create)return 4;
    // Keep a valid display binding for the synthetic provider test.
    int x=GetSystemMetrics(SM_CXSCREEN)-1, y=GetSystemMetrics(SM_CYSCREEN)-1;
    if(lab){x=80;y=120;}
    int width=lab?680:3840,height=lab?520:2088;
    HWND win=CreateWindowExW(WS_EX_NOACTIVATE | (lab?0:WS_EX_TOOLWINDOW),L"STATIC",
        lab?L"SkyUse web draft lab":L"SkyUse synthetic web surface",WS_POPUP|WS_CLIPCHILDREN,x,y,width,height,
        nullptr,nullptr,nullptr,nullptr);
    if(!win || !SetWindowPos(win,HWND_BOTTOM,x,y,width,height,SWP_NOACTIVATE|SWP_SHOWWINDOW) ||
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
                RECT r{0,0,width,height};
                if(FAILED(controller.As(&pixels)) || FAILED(pixels->put_ShouldDetectMonitorScaleChanges(FALSE)) ||
                   FAILED(pixels->put_RasterizationScale(1.0)) ||
                   FAILED(pixels->put_BoundsMode(COREWEBVIEW2_BOUNDS_MODE_USE_RAW_PIXELS)) ||
                   FAILED(controller->put_Bounds(r)) || FAILED(controller->put_ZoomFactor(1.0)) ||
                   FAILED(controller->get_CoreWebView2(&view)) ||
                   FAILED(view->add_NavigationCompleted(loaded.Get(),&token)) ||
                   FAILED(view->NavigateToString((lab?draftMarkup():markup()).c_str()))){status=9;done=true;return E_FAIL;}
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
    bool progress=false;
    double end=now()+(lab?360000:22000);
    while(!done && now()<end){
        while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if(GetForegroundWindow()==win){status=12;break;}
        if(lab && ready && now()>ready){
            if(!progress && std::filesystem::exists("progress")){
                progress=true;
                if(FAILED(view->ExecuteScript(L"startFixture()",nullptr))){status=14;break;}
            }
            if(std::filesystem::exists("stop")){status=0;break;}
        }
        if(!lab && ready && now()>ready && !worker.joinable()){
            worker=std::thread([&]{
                try{status=measure(win);}
                catch(hresult_error const& ex){std::cerr<<to_string(ex.message())<<std::endl;status=13;}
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
