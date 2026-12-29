// Scoped access for a single text-only draft. No simulated keys, clipboard,
// focus call, invocation or fallback. Only error codes and equality cross the ABI.
#pragma once
namespace skyuse_draft {
// Header paths must not enter packaged diagnostics via winrt::source_location.
struct Unavailable {};
inline void checked(HRESULT hr){if(FAILED(hr))throw Unavailable{};}
using Check=int (__stdcall*)();
struct String {
    BSTR data=nullptr;
    String()=default;
    String(String const&)=delete;
    ~String(){SysFreeString(data);}
    std::wstring_view view()const{return {data?data:L"",SysStringLen(data)};}
};
enum Result {
    Ok=0, Invalid=1, Changed=2, NoField=3, Ambiguous=4, Protected=5, Unsupported=6,
    Occupied=7, Stopped=8, Uncertain=9, Mismatch=10, Interrupted=11
};
wstring canonical(std::wstring_view v,bool windows=false) {
    wstring out;
    for(size_t i=0;i<v.size();++i){
        if(v[i]==L'\r' && i+1<v.size() && v[i+1]==L'\n')continue;
        if(windows && v[i]==L'\n')out+=L'\r';
        out+=v[i];
    }
    return out;
}
bool belongs(IUIAutomation2* u,IUIAutomationElement* target,IUIAutomationElement* root){
    com_ptr<IUIAutomationTreeWalker> walker;
    checked(u->get_RawViewWalker(walker.put()));
    com_ptr<IUIAutomationElement> item;
    item.copy_from(target);
    for(int count=0;count<64 && item;++count) {
        BOOL secret=TRUE,same=FALSE;
        if(FAILED(item->get_CurrentIsPassword(&secret)) || secret)return false;
        checked(u->CompareElements(item.get(),root,&same));
        if(same)return true;
        com_ptr<IUIAutomationElement> parent;
        checked(walker->GetParentElement(item.get(),parent.put()));
        item=std::move(parent);
    }
    return false;
}
bool editable(IUIAutomationElement* item,RECT const& box,std::wstring_view label,bool focused) {
    String name;
    BOOL off=TRUE,enabled=FALSE,secret=TRUE,active=FALSE,focusable=FALSE;
    CONTROLTYPEID type{};
    RECT rc{};
    return SUCCEEDED(item->get_CurrentControlType(&type)) &&
        (type==UIA_EditControlTypeId || type==UIA_DocumentControlTypeId) &&
        SUCCEEDED(item->get_CurrentIsKeyboardFocusable(&focusable)) && focusable &&
        SUCCEEDED(item->get_CurrentIsPassword(&secret)) && !secret &&
        SUCCEEDED(item->get_CurrentIsEnabled(&enabled)) && enabled &&
        SUCCEEDED(item->get_CurrentIsOffscreen(&off)) && !off &&
        SUCCEEDED(item->get_CurrentName(&name.data)) && name.view()==label &&
        SUCCEEDED(item->get_CurrentBoundingRectangle(&rc)) && EqualRect(&rc,&box) &&
        (!focused || (SUCCEEDED(item->get_CurrentHasKeyboardFocus(&active)) && active));
}
int run(HWND win,DWORD pid,RECT const& box,wchar_t const* label,wchar_t const* value,
        int mode,int binding,Check check,bool& attempted,wchar_t const* provider=nullptr){
    init();
    bool focused=binding==1;  // 0 private Edit, 1 current field, 2 private writable Document
    if(binding<0 || binding>2)return Invalid;
    auto web=provider?hosted_view::find(win,pid):hosted_view::View{};
    if(provider && (!web.child || hosted_view::identifier(web)!=provider))return Changed;
    HWND front=GetForegroundWindow();
    double deadline=now()+2600;
    auto valid=[&](){
        return now()<deadline && IsWindowVisible(win) && !IsIconic(win) && IsWindowEnabled(win) &&
            owner(win)==pid && GetForegroundWindow()==front && (!focused || front==win) &&
            (!provider || (IsChild(win,web.child) && owner(web.child)==web.pid)) &&
            !key(VK_ESCAPE) && desktopState()==Desktop::Ready && check()==1;
    };
    if(!value || !label || !check || !win || !pid || !*label || !*value ||
       wcslen(label)>=200 || wcslen(value)>8192 || mode<0 || mode>2 ||
       box.right<=box.left || box.bottom<=box.top)return Invalid;
    for(auto c:std::wstring_view(value))
        if((c<32 && c!=L'\n' && c!=L'\t') || c==127 || c==0x2028 || c==0x2029)return Invalid;
    if(!valid())return Stopped;
    checkInputAccess(pid);
    DisplayBinding screen;
    screen.bind(win);
    auto area=bounds(win);
    if(box.left<area.x || box.top<area.y || box.right>area.x+area.w ||
       box.bottom>area.y+area.h)return Changed;
    com_ptr<IUIAutomation2> u;
    checked(CoCreateInstance(__uuidof(CUIAutomation8),nullptr,CLSCTX_INPROC_SERVER,
        __uuidof(IUIAutomation2),u.put_void()));
    checked(u->put_AutoSetFocus(FALSE));
    checked(u->put_ConnectionTimeout(450));
    checked(u->put_TransactionTimeout(600));
    com_ptr<IUIAutomationElement> root,field;
    checked(u->ElementFromHandle(provider?web.child:win,root.put()));
    VARIANT type{};type.vt=VT_I4;type.lVal=UIA_EditControlTypeId;
    com_ptr<IUIAutomationCondition> edit,document,match;
    checked(u->CreatePropertyCondition(UIA_ControlTypePropertyId,type,edit.put()));
    type.lVal=UIA_DocumentControlTypeId;
    checked(u->CreatePropertyCondition(UIA_ControlTypePropertyId,type,document.put()));
    checked(u->CreateOrCondition(edit.get(),document.get(),match.put()));
    com_ptr<IUIAutomationElementArray> found;
    checked(root->FindAll(TreeScope_Descendants,match.get(),found.put()));
    int total=0;
    checked(found->get_Length(&total));
    if(total>128)return Ambiguous;
    for(int i=0;i<total;++i){
        if(now()>=deadline)return Stopped;
        com_ptr<IUIAutomationElement> candidate;
        checked(found->GetElement(i,candidate.put()));
        RECT rc{};
        if(FAILED(candidate->get_CurrentBoundingRectangle(&rc)) || !EqualRect(&rc,&box))continue;
        if(field)return Ambiguous;
        field=std::move(candidate);
    }
    if(!field)return NoField;
    CONTROLTYPEID control{};
    checked(field->get_CurrentControlType(&control));
    if((binding==0 && control!=UIA_EditControlTypeId) || (binding==2 && control!=UIA_DocumentControlTypeId))
        return Changed;
    int actualPid=0;
    checked(field->get_CurrentProcessId(&actualPid));
    if(DWORD(actualPid)!=(provider?web.pid:pid))return Protected;
    if(!editable(field.get(),box,label,focused) || !belongs(u.get(),field.get(),root.get()))return Protected;
    if(provider && !hosted_view::inScope(u.get(),field.get(),root.get(),web.pid))return Protected;
    UIA_HWND handle=nullptr;
    bool nativeEdit=false;
    if(SUCCEEDED(field->get_CurrentNativeWindowHandle(&handle)) && handle){
        wchar_t cls[64]{};
        HWND child=reinterpret_cast<HWND>(handle);
        if(!IsChild(win,child) || !GetClassNameW(child,cls,64))return Changed;
        if(!_wcsicmp(cls,L"Edit")){
            nativeEdit=true;
            auto style=GetWindowLongPtrW(child,GWL_STYLE);
            if(!style || style&(ES_PASSWORD|ES_READONLY))return Protected;
            if(wcschr(value,L'\n') && !(style&ES_MULTILINE))return Unsupported;
        }
    }
    com_ptr<IUIAutomationValuePattern> pattern;
    if(FAILED(field->GetCurrentPatternAs(UIA_ValuePatternId,__uuidof(IUIAutomationValuePattern),
              pattern.put_void())) || !pattern)return Unsupported;
    auto writable=[&](){
        BOOL ro=TRUE;
        return SUCCEEDED(pattern->get_CurrentIsReadOnly(&ro)) && !ro &&
            editable(field.get(),box,label,focused);
    };
    auto empty=[&](){
        String s;
        return SUCCEEDED(pattern->get_CurrentValue(&s.data)) && s.view().empty();
    };
    if(!writable())return Protected;
    if(mode!=2){
        if(!empty())return Occupied;
        if(mode==0)return valid()?Ok:Stopped;
        auto text=canonical(value,nativeEdit);
        String content;
        content.data=SysAllocStringLen(text.data(),UINT(text.size()));
        if(provider && hosted_view::find(win,pid)!=web)return Changed;
        if(!content.data || !writable() || !empty() || !screen.current(win) || !valid())return Changed;
        attempted=true;
        if(FAILED(pattern->SetValue(content.data)))return Uncertain;
    }
    if(!valid() || !writable() || !belongs(u.get(),field.get(),root.get()))return attempted?Interrupted:Changed;
    String actual;
    if(FAILED(pattern->get_CurrentValue(&actual.data)))return attempted?Uncertain:Unsupported;
    if(!valid() || (provider && hosted_view::find(win,pid)!=web))return attempted?Interrupted:Stopped;
    return canonical(actual.view())==value?Ok:Mismatch;
}
} // namespace skyuse_draft
extern "C" __declspec(dllexport) int __stdcall sky_hosted_draft(HWND win,DWORD pid,RECT const* box,
    wchar_t const* label,wchar_t const* value,int mode,int binding,skyuse_draft::Check check,
    wchar_t const* provider) noexcept {
    bool attempted=false;
    if(!box || !provider || !*provider)return skyuse_draft::Invalid;
    try{return skyuse_draft::run(win,pid,*box,label,value,mode,binding,check,attempted,provider);}
    catch(...){return attempted?skyuse_draft::Uncertain:skyuse_draft::Unsupported;}
}
extern "C" __declspec(dllexport) int __stdcall sky_draft(HWND win,DWORD pid,RECT const* box,
    wchar_t const* label,wchar_t const* value,int mode,int focused,skyuse_draft::Check check) noexcept {
    bool attempted=false;
    if(!box)return skyuse_draft::Invalid;
    try{return skyuse_draft::run(win,pid,*box,label,value,mode,focused,check,attempted);}
    catch(...){return attempted?skyuse_draft::Uncertain:skyuse_draft::Unsupported;}
}
