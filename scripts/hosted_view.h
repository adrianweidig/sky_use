// Read only explicitly requested labels inside one embedded browser surface.
// Never reattribute the renderer tree in Freefall or expose document values.
#pragma once
#include <tlhelp32.h>
#include <shlobj.h>
#pragma comment(lib,"shell32.lib")
#pragma comment(lib,"uuid.lib")

namespace hosted_view {
struct Unavailable {};
inline void checked(HRESULT hr){if(FAILED(hr))throw Unavailable{};}
struct View {
    HWND child{};
    DWORD pid{};
    unsigned long long started{};
    bool operator==(const View&)const=default;
};
struct Handle {
    HANDLE value;
    ~Handle(){if(value && value!=INVALID_HANDLE_VALUE)CloseHandle(value);}
};
struct Folder {
    PWSTR path=nullptr;
    ~Folder(){CoTaskMemFree(path);}
};
bool browserImage(wstring const& image){
    for(auto folder:{FOLDERID_ProgramFilesX86,FOLDERID_ProgramFiles,FOLDERID_ProgramFilesX64}){
        Folder root;
        if(FAILED(SHGetKnownFolderPath(folder,KF_FLAG_DONT_VERIFY,nullptr,&root.path)))continue;
        wstring prefix=wstring(root.path)+L"\\Microsoft\\EdgeWebView\\Application\\";
        if(_wcsnicmp(image.c_str(),prefix.c_str(),prefix.size()))continue;
        size_t slash=image.find(L'\\',prefix.size());
        if(slash==wstring::npos || slash<=prefix.size() ||
           _wcsicmp(image.c_str()+slash,L"\\msedgewebview2.exe"))continue;
        auto version=image.substr(prefix.size(),slash-prefix.size());
        if(version.find_first_not_of(L"0123456789.")==wstring::npos &&
           version.front()!=L'.' && version.back()!=L'.')return true;
    }
    return false;
}
unsigned long long birth(HANDLE proc){
    FILETIME created{},exited{},system{},user{};
    if(!GetProcessTimes(proc,&created,&exited,&system,&user))return 0;
    return (uint64_t(created.dwHighDateTime)<<32)|created.dwLowDateTime;
}
bool childProcess(DWORD host,DWORD child){
    Handle snapshot{CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS,0)};
    if(snapshot.value==INVALID_HANDLE_VALUE)return false;
    PROCESSENTRY32W entry{};
    entry.dwSize=sizeof(entry);
    if(!Process32FirstW(snapshot.value,&entry))return false;
    do{
        if(entry.th32ProcessID==child)return entry.th32ParentProcessID==host;
    }while(Process32NextW(snapshot.value,&entry));
    return false;
}
View find(HWND host,DWORD pid){
    if(!host || owner(host)!=pid || !IsWindowVisible(host) || !IsWindowEnabled(host) ||
        IsIconic(host) || GetAncestor(host,GA_ROOT)!=host)return {};
    struct Candidate { HWND child=nullptr; int count=0; } c;
    EnumChildWindows(host,[](HWND child,LPARAM param)->BOOL{
        auto& current=*reinterpret_cast<Candidate*>(param);
        wchar_t cls[64]{};
        if(IsWindowVisible(child) && GetClassNameW(child,cls,64) && !wcscmp(cls,L"Chrome_WidgetWin_1")){
            current.child=child;
            ++current.count;
        }
        return current.count<2;
    },reinterpret_cast<LPARAM>(&c));
    if(c.count!=1 || !IsChild(host,c.child) || GetAncestor(c.child,GA_ROOT)!=host)return {};
    auto child=owner(c.child);
    if(!child || child==pid)return {};
    Handle app{OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid)};
    Handle runtime{OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,child)};
    if(!app.value || !runtime.value)return {};
    auto parentTime=birth(app.value),start=birth(runtime.value);
    wchar_t image[1024]{};
    DWORD size=1024;
    if(!parentTime || start<=parentTime || !QueryFullProcessImageNameW(runtime.value,0,image,&size)
        || !browserImage(image) || !childProcess(pid,child))return {};
    checkInputAccess(child);
    if(owner(host)!=pid || owner(c.child)!=child || !IsChild(host,c.child))return {};
    return {c.child,child,start};
}
wstring identifier(View const& view){
    return std::to_wstring(uintptr_t(view.child))+L"."+std::to_wstring(view.pid)+L"."+std::to_wstring(view.started);
}
bool inScope(IUIAutomation* u,IUIAutomationElement* field,IUIAutomationElement* root,DWORD pid){
    com_ptr<IUIAutomationTreeWalker> walker;
    if(FAILED(u->get_RawViewWalker(walker.put())))return false;
    com_ptr<IUIAutomationElement> at;
    at.copy_from(field);
    for(unsigned n=0;n<64 && at;++n){
        BOOL same=FALSE,secret=TRUE;
        int actual=0;
        if(FAILED(at->get_CurrentProcessId(&actual)) || DWORD(actual)!=pid ||
           FAILED(at->get_CurrentIsPassword(&secret)) || secret ||
           FAILED(u->CompareElements(at.get(),root,&same)))return false;
        if(same)return true;
        com_ptr<IUIAutomationElement> parent;
        if(FAILED(walker->GetParentElement(at.get(),parent.put())))return false;
        at=std::move(parent);
    }
    return false;
}
struct Text {
    BSTR data=nullptr;
    Text()=default;
    Text(Text const&)=delete;
    ~Text(){SysFreeString(data);}
};
IO query(IO const& p){
    double deadline=now()+1800;
    HWND host=reinterpret_cast<HWND>(uintptr_t(p.GetNamedNumber(L"hwnd")));
    auto pid=DWORD(p.GetNamedNumber(L"pid"));
    auto names=p.GetNamedArray(L"names");
    IO out;
    require(names.Size() && names.Size()<=6 && desktopState()==Desktop::Ready,L"invalid_probe");
    auto view=find(host,pid);
    if(!view.child)return out;
    checkInputAccess(pid);
    auto area=bounds(host);
    com_ptr<IUIAutomation2> u;
    checked(CoCreateInstance(__uuidof(CUIAutomation8),nullptr,CLSCTX_INPROC_SERVER,
        __uuidof(IUIAutomation2),u.put_void()));
    checked(u->put_AutoSetFocus(FALSE));
    checked(u->put_ConnectionTimeout(450));
    checked(u->put_TransactionTimeout(600));
    com_ptr<IUIAutomationElement> root;
    checked(u->ElementFromHandle(view.child,root.put()));
    Arr hits;
    for(uint32_t n=0;n<names.Size();++n){
        auto name=names.GetStringAt(n);
        require(name.size()>0 && name.size()<200 && now()<deadline,L"invalid_label");
        Text text;
        text.data=SysAllocStringLen(name.c_str(),name.size());
        require(text.data,L"invalid_label");
        VARIANT v{};v.vt=VT_BSTR;v.bstrVal=text.data;
        com_ptr<IUIAutomationCondition> match;
        checked(u->CreatePropertyCondition(UIA_NamePropertyId,v,match.put()));
        com_ptr<IUIAutomationElementArray> controls;
        checked(root->FindAll(TreeScope_Descendants,match.get(),controls.put()));
        int count=0;
        checked(controls->get_Length(&count));
        require(count<=12,L"ambiguous_target");
        for(int i=0;i<count;++i){
            com_ptr<IUIAutomationElement> item;
            checked(controls->GetElement(i,item.put()));
            BOOL off=TRUE,enabled=FALSE;
            CONTROLTYPEID type{};
            RECT r{};
            Text actual;
            require(now()<deadline && inScope(u.get(),item.get(),root.get(),view.pid),L"unverified_provider");
            checked(item->get_CurrentIsOffscreen(&off));
            if(off)continue;
            checked(item->get_CurrentName(&actual.data));
            require(actual.data && std::wstring_view(actual.data,SysStringLen(actual.data))==std::wstring_view(name),
                    L"changed_label");
            checked(item->get_CurrentIsEnabled(&enabled));
            checked(item->get_CurrentControlType(&type));
            checked(item->get_CurrentBoundingRectangle(&r));
            Box b{r.left-area.x,r.top-area.y,r.right-r.left,r.bottom-r.top};
            if(b.x<0 || b.y<0 || b.w<1 || b.h<1 || b.x+b.w>area.w || b.y+b.h>area.h)continue;
            wstring label=type==UIA_TextControlTypeId?L"text":role(type);
            if(label.empty())continue;
            IO hit;
            hit.Insert(L"index",val(n));hit.Insert(L"role",str(label));
            hit.Insert(L"enabled",flag(enabled));hit.Insert(L"box",b.array());
            hits.Append(hit);
        }
    }
    require(now()<deadline && view==find(host,pid),L"changed_provider");
    out.Insert(L"provider",str(identifier(view)));out.Insert(L"matches",hits);
    return out;
}
} // namespace hosted_view
