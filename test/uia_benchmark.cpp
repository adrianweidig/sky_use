// Read-only synthetic benchmark. Own process only, no capture or input calls.
#include "../scripts/stream.cpp"
#include <iostream>

int main(int argc,char** argv){
    init();
    const bool slow=argc==2 && std::string(argv[1])=="--slow";
    unsigned failures=0;
    // One corner must intersect a monitor for the real DPI and display guard.
    int x=GetSystemMetrics(SM_CXSCREEN)-1, y=GetSystemMetrics(SM_CYSCREEN)-1;
    HWND win=CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,L"STATIC",
        L"SkyUse neutral benchmark",WS_POPUP|WS_CLIPCHILDREN,x,y,3840,2088,
        nullptr,nullptr,nullptr,nullptr);
    if(!win)return 1;
    auto child=[](HWND parent,LPCWSTR type,LPCWSTR text,int left,int top,int width,int height){
        return CreateWindowExW(0,type,text,WS_CHILD|WS_VISIBLE,left,top,width,height,parent,nullptr,nullptr,nullptr);
    };
    if(!child(win,L"BUTTON",L"Schließen",3753,78,60,60) ||
       !child(win,L"BUTTON",L"Close",3771,0,69,48))return 2;
    HWND panel=child(win,L"STATIC",L"More options",50,280,3050,1650);
    if(!panel)return 3;
    for(int i=0;i<360;i++)
        if(!child(panel,L"BUTTON",i%20?L"Option":L"Schließen",10+(i%18)*165,15+(i/18)*80,140,55))return 4;
    if(!SetWindowPos(win,HWND_BOTTOM,x,y,3840,2088,SWP_NOACTIVATE|SWP_SHOWWINDOW) ||
       owner(win)!=GetCurrentProcessId() || GetForegroundWindow()==win)return 5;
    std::atomic<bool> done=false;
    std::thread run([&]{
        init();
        Feed sample;
        sample.win=win; sample.pid=GetCurrentProcessId();
        try{
            sample.area=bounds(win);
            sample.monitor.bind(win);
            sample.check();
            require(sample.area.w==3840 && sample.area.h==2088,L"Unexpected window dimensions.");
            if(slow){
                // Simulate an unresponsive provider by suspending only this
                // test's own message loop. A partial response must not escape.
                double start=now();
                try{ controls(sample,{3740,70,95,80}); failures++; }
                catch(hresult_error const&){
                    double elapsed=now()-start;
                    std::cout << "stalled_provider_ms=" << round(elapsed*10)/10 <<std::endl;
                    if(elapsed>1100)failures++;
                }
                done=true;
                return;
            }
            for(auto roi:{Box{2960,0,880,200},Box{3740,70,95,80},Box{0,0,3840,2088}}){
                double start=now();
                IO scan=controls(sample,roi);
                auto list=scan.GetNamedArray(L"targets");
                unsigned matches=0,correct=0;
                for(uint32_t i=0;i<list.Size();i++){
                    auto entry=list.GetObjectAt(i);
                    if(entry.GetNamedString(L"label")!=L"Schließen")continue;
                    matches++;
                    auto box=entry.GetNamedArray(L"box");
                    if(box.GetNumberAt(0)==3753 && box.GetNumberAt(1)==78 &&
                       box.GetNumberAt(2)==60 && box.GetNumberAt(3)==60)correct++;
                }
                std::cout << "width=" <<roi.w<<" count=" <<list.Size()<<" matches="<<matches
                    <<" exact_box="<<correct<<" visited="<<scan.GetNamedNumber(L"visited")
                    <<" queries="<<scan.GetNamedNumber(L"queries")<<" ms="<<round((now()-start)*10)/10<<std::endl;
                if(scan.GetNamedBoolean(L"incomplete") || correct!=1 ||
                    (roi.w==3840 ? matches<2 : matches!=1 || list.Size()!=(roi.w==880?2u:1u)))failures++;
            }
        }catch(hresult_error const& ex){
            std::cerr<<"UIA test: "<<to_string(ex.message())<<std::endl;
            failures++;
        }
        done=true;
    });
    if(slow)Sleep(1400);
    MSG msg{};
    while(!done){
        while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        MsgWaitForMultipleObjects(0,nullptr,FALSE,10,QS_ALLINPUT);
    }
    run.join();
    if(GetForegroundWindow()==win)failures++;
    DestroyWindow(win);
    return failures?6:0;
}
