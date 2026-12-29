// German system voices and one private in-process recognizer with a fixed
// grammar. The only speech input is a PCM buffer. No audio devices or UI.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <objbase.h>
#include <ole2.h>
#include <sapi.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Storage.Streams.h>
#include <winrt/Windows.Media.SpeechSynthesis.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstring>
#include <vector>
#include <string>
#include <cstdint>
#include <io.h>
#include <fcntl.h>
#pragma comment(lib,"windowsapp.lib")
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"sapi.lib")
#pragma comment(lib,"uuid.lib")

using Microsoft::WRL::ComPtr;
namespace synth=winrt::Windows::Media::SpeechSynthesis;
namespace io=winrt::Windows::Storage::Streams;
static constexpr const wchar_t* phrases[]={
    L"Suche öffnen",L"Weiter zum nächsten Eintrag",L"Zurück zur Übersicht",
    L"Auswahl abbrechen",L"Aufgabe anhalten",L"Text bearbeiten",
    L"Fenster vergrößern",L"Markierung entfernen"
};
// Test-only, non-personal utterances outside the recognizer's rule.
static constexpr const wchar_t* outside[]={
    L"Suche nicht öffnen",L"Ich möchte die Auswahl nicht abbrechen",
    L"Bitte die Markierung nicht entfernen",L"Fenster nicht vergrößern",
    L"Im Garten blühen die Blumen", L"Wir treffen uns gleich im Flur",
    L"Der nächste Eintrag enthält einen Text",L"Wie kann ich die Suche öffnen?",
    L"SkyUse",L"SkyUse, öffne Rechner",L"Computer",L"Computer, öffne Rechner",
    L"Computer, öffne nicht den Rechner",L"Computer, wechsle zum Editor",
    L"Computer, stopp",L"Stopp",L"Abbrechen",L"Öffne den Ordner Dokumente",
    L"Wechsle zum Editor",L"Öffne bitte Rechner",L"Öffne bitte nicht den Rechner",
    L"Schreibe folgenden Text. Der Termin beginnt morgen um zehn Uhr.",
    L"Ich habe Computer gesagt",L"Nein, stopp!",L"Computer, warte, stopp!",
    L"Kannst du bitte Rechner öffnen?", L"Computer, bitte nichts öffnen"
};
static void valid(bool ok){if(!ok)throw E_INVALIDARG;}
static int stage=0;
static void check(HRESULT hr) {if(FAILED(hr))throw hr;}

template<std::size_t N> static void synthesize(const wchar_t* const (&lines)[N]){
    synth::SpeechSynthesizer voice;
    unsigned count=0;
    for(auto const& info:synth::SpeechSynthesizer::AllVoices()){
        if(info.Language()!=L"de-DE")continue;
        voice.Voice(info);
        for(unsigned i=0;i<N;++i){
            auto stream=voice.SynthesizeTextToStreamAsync(lines[i]).get();
            auto length=stream.Size();
            valid(length>=44 && length<4000000);
            std::uint32_t n=static_cast<std::uint32_t>(length);
            io::DataReader reader(stream.GetInputStreamAt(0));
            valid(reader.LoadAsync(n).get()==n);
            std::vector<std::uint8_t> data(n);
            reader.ReadBytes(data);
            valid(!std::memcmp(data.data(),"RIFF",4) && !std::memcmp(data.data()+8,"WAVE",4));
            const unsigned header[]={count,i,n};
            valid(fwrite(header,sizeof(unsigned),3,stdout)==3);
            valid(fwrite(data.data(),1,n,stdout)==n);
            reader.Close();
            stream.Close();
        }
        if(++count>=3)break;
    }
    voice.Close();
    valid(count>0);
}

static int listen(std::vector<unsigned char>& pcm){
    stage=1;
    ComPtr<IStream> mem;
    check(CreateStreamOnHGlobal(nullptr,TRUE,&mem));
    ULONG actual=0;
    check(mem->Write(pcm.data(),ULONG(pcm.size()),&actual));
    valid(actual==pcm.size());
    check(mem->Seek({},STREAM_SEEK_SET,nullptr));
    WAVEFORMATEX fmt{WAVE_FORMAT_PCM,1,16000,32000,2,16,0};
    ComPtr<ISpStream> stream;
    check(CoCreateInstance(CLSID_SpStream,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&stream)));
    check(stream->SetBaseStream(mem.Get(),SPDFID_WaveFormatEx,&fmt));
    stage=2;
    ComPtr<ISpRecognizer> recognizer;
    check(CoCreateInstance(CLSID_SpInprocRecognizer,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&recognizer)));
    // Never use a shared recognizer or the system's default input.
    check(recognizer->SetInput(stream.Get(),FALSE));
    check(recognizer->SetRecoState(SPRST_INACTIVE));
    stage=3;
    check(recognizer->SetPropertyNum(SPPROP_ADAPTATION_ON,0));
    stage=4;
    ComPtr<ISpRecoContext> context;
    check(recognizer->CreateRecoContext(&context));
    check(context->SetNotifyWin32Event());
    const ULONGLONG interest=SPFEI(SPEI_RECOGNITION)|SPFEI(SPEI_FALSE_RECOGNITION)|SPFEI(SPEI_END_SR_STREAM);
    check(context->SetInterest(interest,interest));
    stage=5;
    ComPtr<ISpRecoGrammar> grammar;
    check(context->CreateGrammar(1,&grammar));
    check(grammar->ResetGrammar(0x0407));
    SPSTATEHANDLE rule{};
    check(grammar->GetRule(L"choice",1,SPRAF_TopLevel|SPRAF_Dynamic,TRUE,&rule));
    for(auto phrase:phrases)
        check(grammar->AddWordTransition(rule,nullptr,phrase,L" ",SPWT_LEXICAL,1.f,nullptr));
    check(grammar->Commit(0));
    stage=6;
    check(grammar->SetRuleState(L"choice",nullptr,SPRS_ACTIVE));
    check(recognizer->SetRecoState(SPRST_ACTIVE));
    int hit=-1;
    bool done=false;
    const auto deadline=GetTickCount64()+7000;
    while(!done && GetTickCount64()<deadline){
        auto hr=context->WaitForNotifyEvent(300);
        if(hr==S_FALSE)continue;
        check(hr);
        SPEVENT item{};
        while(context->GetEvents(1,&item,nullptr)==S_OK){
            if(item.eEventId==SPEI_END_SR_STREAM)done=true;
            if(item.eEventId==SPEI_RECOGNITION){
                auto result=reinterpret_cast<ISpRecoResult*>(item.lParam);
                wchar_t* label=nullptr;
                if(result && SUCCEEDED(result->GetText(ULONG(SP_GETWHOLEPHRASE),ULONG(SP_GETWHOLEPHRASE),
                            FALSE,&label,nullptr)) && label){
                    int next=-2;
                    for(unsigned i=0;i<std::size(phrases);++i)
                        if(!_wcsicmp(label,phrases[i]))next=int(i);
                    hit=hit==-1?next:-2;
                    CoTaskMemFree(label);
                }
            }
            if(item.elParamType==SPET_LPARAM_IS_OBJECT || item.elParamType==SPET_LPARAM_IS_TOKEN){
                if(item.lParam)reinterpret_cast<IUnknown*>(item.lParam)->Release();
            }else if(item.elParamType==SPET_LPARAM_IS_STRING || item.elParamType==SPET_LPARAM_IS_POINTER)
                CoTaskMemFree(reinterpret_cast<void*>(item.lParam));
        }
    }
    check(recognizer->SetRecoState(SPRST_INACTIVE_WITH_PURGE));
    return done?hit:-3;
}

int wmain(int argc,wchar_t**argv) try {
    valid(argc==2);
    winrt::init_apartment();
    if(!std::wcscmp(argv[1],L"render") || !std::wcscmp(argv[1],L"context")){
        valid(_setmode(_fileno(stdout),_O_BINARY)>=0);
        if(!std::wcscmp(argv[1],L"render"))synthesize(phrases);
        else synthesize(outside);
    }else if(!std::wcscmp(argv[1],L"recognize")){
        valid(_setmode(_fileno(stdin),_O_BINARY)>=0);
        for(unsigned i=0;i<64;i++){
            unsigned bytes=0;
            if(fread(&bytes,1,sizeof(bytes),stdin)!=sizeof(bytes))return feof(stdin)?0:2;
            valid(bytes>0 && bytes<=320000 && bytes%2==0);
            std::vector<unsigned char> data(bytes);
            valid(fread(data.data(),1,bytes,stdin)==bytes);
            int hit=listen(data);
            std::printf("%d\n",hit);
            std::fflush(stdout);
        }
    }else return 2;
    return 0;
} catch(winrt::hresult_error const&ex) {
    std::fprintf(stderr,"Synthesis unavailable %08lx\n",static_cast<unsigned long>(ex.code()));
    return 3;
} catch(HRESULT hr) {
    std::fprintf(stderr,"Audio test stage %d HRESULT %08lx\n",stage,static_cast<unsigned long>(hr));
    return 4;
}
