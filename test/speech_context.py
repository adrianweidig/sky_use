"""Synthetic German speech, local recognizers, and the decision boundary before dispatch.

Requires the existing companion dependencies and test/speech_stream.cpp on Windows.
This test never reads the user's vocabulary, wake name, recordings or controls.
"""
from __future__ import annotations

import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import sys
import time
import wave

base=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(base/"scripts"),str(base/"vendor"/"freefall"/"src")]
from verify_speech_stream import call, check, pcm
from skydive_pipeline.media_audio import encode_opus
from skydive_pipeline.media_packets import Packetizer, unpack_opus

# Must match the order of the test-only "context" corpus.
EXPECTED=(("ignore",)*8+("wake","open_app:rechner","wake","open_app:rechner",
          "ignore","switch_window:editor","stop","stop","stop","open_folder:~/documents",
          "switch_window:editor","open_app:rechner","ignore","type_text",
          "ignore","stop","stop","open_app:rechner","ignore"))
ARMED={15,16,17,18,19,20,21,23,25}
# Check the text content without penalizing punctuation added by ASR.
LITERAL="der termin beginnt morgen um zehn uhr"


def protect():
    def offline(event,args):
        if event in {"socket.connect","socket.getaddrinfo","socket.sendto","socket.bind",
                     "socket.gethostbyname"}:
            raise PermissionError("offline_fixture")
    os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",TRANSFORMERS_OFFLINE="1")
    sys.addaudithook(offline)


def records(exe):
    ffmpeg=shutil.which("ffmpeg")
    check(ffmpeg is not None,"local_ffmpeg_required")
    data=io.BytesIO(call([exe,"context"],seconds=60))
    count=0
    while row:=data.read(12):
        voice,phrase,length=struct.unpack("<III",row)
        src=data.read(length)
        check((voice,phrase)==divmod(count,len(EXPECTED)) and voice<3 and
              len(src)==length<=4_000_000,"unexpected_render")
        with wave.open(io.BytesIO(src)) as f:
            if f.getframerate()==16000 and f.getsampwidth()==2 and f.getnchannels()==1:
                raw=f.readframes(f.getnframes())
            else:
                raw=pcm(src,ffmpeg,"wav")
        check(0<len(raw)<192000 and len(raw)%2==0 and any(raw),"invalid_synthetic_sample")
        yield voice,phrase,raw
        count+=1
    check(count>0 and count%len(EXPECTED)==0,"missing_utterances")


def acoustic(raw,voice,phrase):
    """Fixed deterministic background at 14 dB speech/noise and a 64 ms reflection."""
    import numpy as np
    sig=np.frombuffer(raw,"<i2").astype(np.float64)
    echo=1024
    sig=np.pad(sig,(1600,3200))
    rms=math.sqrt(float(np.mean(sig*sig)))
    rng=np.random.default_rng(13279+voice*100+phrase)
    noise=rng.normal(size=len(sig))
    noise*=rms*10**(-14/20)/max(1e-6,float(noise.std()))
    reflected=np.concatenate((np.zeros(echo),sig[:-echo]))
    signal=sig+.22*reflected+noise
    # Lower the peak by 12 dB while preserving the original SNR.
    signal*=.25*min(1.,32760/max(1.,float(abs(signal).max())))
    return np.rint(signal).astype("<i2").tobytes()


def replay(raw,ffmpeg):
    clip=encode_opus(raw,16000,ffmpeg=ffmpeg)
    packetizer=Packetizer("opus",111,ssrc=18,sequence=65533,origin=0xffffff01)
    decoded=unpack_opus(packetizer.opus(clip),ssrc=18,payload_type=111,
                        pre_skip=clip.pre_skip,samples_48k=clip.samples_48k)
    out=pcm(decoded.ogg,ffmpeg,"ogg")
    check(abs(len(out)-len(raw))<=2,"duration_changed")
    return out


def corpus(exe):
    ffmpeg=shutil.which("ffmpeg")
    negative=bytearray()
    for voice,phrase,raw in records(exe):
        if phrase<8:
            test=bytes(6400)+raw+bytes(25600)
            negative.extend(struct.pack("<I",len(test)))
            negative.extend(test)
        yield "clean",voice,phrase,raw
        yield "room_opus",voice,phrase,replay(acoustic(raw,voice,phrase),ffmpeg)
    yield "silence",0,0,bytes(64000)
    if negative:
        codes=list(map(int,call([exe,"recognize"],bytes(negative),seconds=90).splitlines()))
        check(len(codes)==8*(voice+1) and min(codes)>=-2,"incomplete_sapi")
        yield "closed",0,0,codes


async def classify(text,phrase):
    from freefall.audio.utterance import clean_transcript,is_stop
    from skydive_pipeline.live_voice import Voice,decode_heard
    from skydive_pipeline.wake_decision import check_phrase
    from skydive_pipeline.desktop_commands import parse

    word="SkyUse" if phrase in (8,9) else "Computer"
    voice=Voice(word=word,hear="de")
    text=clean_transcript(text)
    armed=phrase in ARMED
    kind,tail=decode_heard(text,word,armed=armed)
    if kind=="stop" or (armed and is_stop(text)):
        return "stop"
    if not armed:
        ok,tail=await check_phrase(text,voice,lambda *_:None,decide=False)
        if not ok:
            return "ignore"
        if not tail:
            return "wake"
    elif kind!="task":
        return kind
    command=parse(tail)
    if not command:
        return "ignore"
    if command.kind=="type_text":
        content=" ".join(re.findall(r"\w+",command.body.casefold()))
        return command.kind if content==LITERAL else "changed_text"
    return command.kind+":"+command.target.casefold()

def summarize(rows):
    by={}
    for mode in sorted(set(r["mode"] for r in rows)):
        tests=[r for r in rows if r["mode"]==mode]
        latency=sorted(r["ms"] for r in tests if r["ms"] is not None)
        pos=[r for r in tests if r["expected"]!="ignore"]
        neg=[r for r in tests if r["expected"]=="ignore"]
        by[mode]=dict(positive=len(pos),correct=sum(r["matched"] for r in pos),
                      negative=len(neg),false_structured=sum(not r["matched"] for r in neg),
                      median_ms=round(statistics.median(latency),2) if latency else None,
                      p95_ms=latency[math.ceil(.95*len(latency))-1] if latency else None)
    return by


def immediate(awaitable):
    """Run local decisions only. Reject any attempt to schedule external work."""
    try:
        awaitable.send(None)
    except StopIteration as result:
        return result.value
    finally:
        awaitable.close()
    raise RuntimeError("decision_suspended")


def evaluate(exe):
    protect()
    import onnxruntime as rt
    rt.disable_telemetry_events()
    from freefall.audio import local_speech as ls
    from freefall.audio.utterance import heard_speech
    cases=list(corpus(exe))
    _,_,_,closed=cases.pop()
    result=dict(method="skyuse-offline-speech-v1",provider="CPUExecutionProvider",
                onnxruntime=rt.__version__,models={},closed_grammar=dict(
                    negatives=len(closed),forced_matches=sum(hit>=0 for hit in closed),
                    multiple=closed.count(-2)),execution=False)
    for spec in ("parakeet:v3","canary:180m-flash"):
        if ls.problem(spec) is not None:
            result["models"][spec]=dict(status="unavailable")
            continue
        start=time.perf_counter()
        model=ls.Model(spec)
        cold=round((time.perf_counter()-start)*1000,1)
        rows=[]
        for mode,voice,phrase,raw in cases:
            if heard_speech(raw,16000):
                start=time.perf_counter()
                text=model.transcribe(raw,16000,"de")
                ms=round((time.perf_counter()-start)*1000,2)
            else:
                text,ms="",None
            check(len(text)<1024,"unbounded_asr")
            outcome=immediate(classify(text,phrase))
            rows.append(dict(mode=mode,voice=voice,phrase=phrase,ms=ms,expected=EXPECTED[phrase],
                             actual=outcome,matched=outcome==EXPECTED[phrase],synthetic=text))
        del model
        result["models"][spec]=dict(status="measured",load_ms=cold,statistics=summarize(rows),rows=rows)
    return result


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.platform!="win32":
        raise SystemExit("Pass the local Windows speech_stream.exe test executable")
    print(json.dumps(evaluate(Path(sys.argv[1]).resolve(strict=True)),indent=2))
