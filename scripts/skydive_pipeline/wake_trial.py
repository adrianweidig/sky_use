"""Opt-in local A/B test. The selected engines share one short sample in memory.

No automatic download, activation, task submission or persistent transcript.
Optional third-party weights stay outside of Studio's managed distribution.
"""
from __future__ import annotations

import asyncio
import sys
from contextlib import aclosing

from . import live_voice, microphone, wake_models
from .audio_route import device_thread
from .voice_guard import microphone_lease


def compare(pcm, stop, voice=None):
    """Return a short-lived display string to the test dialog only."""
    from freefall.audio.vad import rms_dbfs
    if not 6400 <= len(pcm) <= 128000 or len(pcm)%2 or rms_dbfs(pcm) < -50:
        return "Kein deutliches Sprachsignal. Prüfe den Eingang und den Mikrofonpegel."
    voice = voice or live_voice.load()
    from . import studio_recognizer, wake_audio, wake_store
    entry = wake_models.available(voice)
    engines = []
    if wake_store.has(voice.word):
        engines.append(("Klangmuster    " + voice.word, lambda p: wake_audio.load(voice.word).matches(p)))
    if "sherpa" in entry:
        def sherpa(p):
            if wake_models.keyword(p, entry, strict=True):
                return "Treffer"
            return "schwacher Hinweis" if wake_models.keyword(p, entry) else "kein Treffer"
        engines.append(("sherpa-onnx    " + voice.word, sherpa))
    if isinstance(entry.get("openwakeword"), dict):
        prompt = entry["openwakeword"].get("phrase", voice.word)
        if live_voice.valid_word(prompt):
            engines.append(("openWakeWord    " + prompt, lambda p: wake_models.open_wake_score(p, entry) >= .5))
    if (wake_models.base() / "qwen3-asr").is_dir():
        engines.append(("Qwen3-ASR", wake_models.qwen))
    selected = studio_recognizer.load()
    if selected and selected.startswith("whisper:"):
        engines.append((selected, lambda p: wake_models.recognizer(selected).transcribe(p, 16000, voice.hear)))
    engines.append(("Parakeet", lambda p: wake_models.recognizer("parakeet:v3").transcribe(p, 16000, voice.hear)))
    if wake_models.supports_canary(voice):
        engines.append(("Canary", lambda p: wake_models.recognizer("canary:180m-flash").transcribe(p, 16000, voice.hear)))
    rows = []
    for label, fn in engines:
        if stop.is_set():
            return ""
        try:
            value = fn(pcm)
            if isinstance(value, bool):
                value = "Treffer" if value else "kein Treffer"
            else:
                value = " ".join(value.split())[:55] or "–"
        except Exception:
            value = "nicht verfügbar"
        rows.append(f"{label}    {value}")
    return "\n".join(rows)


async def trial(selected, send, stop, voice):
    """Take a fixed window to avoid a VAD cutting off a brief wake word."""
    with microphone_lease(), microphone.quick_capture(), device_thread():
        index, key, _ = selected
        pcm = bytearray()
        warm = 32000
        async with asyncio.timeout(9), aclosing(microphone._device_pcm(index,16000,key)) as stream:
            async for chunk in stream:
                if stop.is_set():
                    return
                if warm > 0:
                    warm -= len(chunk)
                    if warm <= 0:
                        send(("status","Jetzt einmal sprechen",f"Drei Sekunden für „{voice.word}“ oder einen kurzen Befehl."))
                    continue
                pcm.extend(chunk)
                if len(pcm) >= 96000:
                    break
        if len(pcm) < 96000 or stop.is_set():
            return ("end","Keine vollständige Probe","Mikrofon und Verbindung prüfen.")
    send(("status","Mikrofon aus","Lokale Prüfungen derselben Probe …"))
    result = await asyncio.to_thread(compare, bytes(pcm[:96000]), stop, voice)
    return ("trial","Vergleich ohne Aktion",result)


def freefall_equivalent(selected):
    """Offer simultaneous capture only for the same, unambiguous default mic."""
    import os
    import sounddevice as sd
    from .audio_route import shared_default
    if sys.platform != "win32" or os.environ.get("SKYUSE_MIC_DEVICE") is not None:
        return None
    try:
        shared = shared_default(sd,"input")
        default = sd.query_devices(kind="input")
        if (not shared or shared["index"] != selected[0] or
                shared["name"] != selected[2] or default["index"] == shared["index"] or
                sd.query_hostapis(default["hostapi"])["name"] != "MME"):
            return None
        sd.check_input_settings(device=default["index"], samplerate=16000,channels=1,dtype="int16")
        return default["index"], microphone.input_key(default, "MME")
    except Exception:
        return None


def _segment(pcm, freefall, language="auto"):
    from freefall.audio.voice import make_voice_vad
    from .wake_audio import Segments
    vad = make_voice_vad(16000,language) if freefall else Segments(verify=True)
    for i in range(0,len(pcm),960):
        chunk = pcm[i:i+960]
        if freefall:
            for event in vad.feed(chunk, emit_speech=False):
                if event.kind == "end":
                    return event.pcm
        else:
            phrase = vad.feed(chunk,fast=False)
            if phrase is not None:
                return phrase
    return b""


def _filtered(pcm):
    """Isolated experiment in memory. Do not feed this into a live command."""
    import numpy as np
    x = np.frombuffer(pcm,"<i2").astype("f")
    hz = np.fft.rfftfreq(len(x),1/16000)
    y = np.fft.irfft(np.fft.rfft(x) * np.clip((hz-65)/65,0,1),len(x))
    gain = min(4., 25000 / max(1., float(np.max(np.abs(y)))))
    return np.rint(y*gain).clip(-32767,32767).astype("<i2").tobytes()


def route_results(wasapi, mme, stop, language):
    from freefall.audio.utterance import clean_transcript
    from freefall.audio.vad import rms_dbfs
    import numpy as np
    rows = []
    for label, pcm in (("SkyUse (WASAPI)",wasapi), ("Freefall (MME)",mme)):
        if stop.is_set():
            return ""
        level = rms_dbfs(pcm)
        samples = np.frombuffer(pcm, "<i2").astype("f")
        clipped = np.mean(np.abs(samples)>=32760)*100
        report = f"{label}    {level:.0f} dBFS"
        if clipped >= .1:
            report += f"    {clipped:.1f} % übersteuert"
        rows.append(report)
        if level < -50:
            rows.append("Kein deutliches Sprachsignal")
            continue
        def decode(data):
            if not data:
                return "kein Abschluss"
            text = clean_transcript(wake_models.recognizer("parakeet:v3").transcribe(data,16000,language))
            return " ".join(text.split())[:44] or "–"
        for title, data in (("Ganz",pcm), ("SkyUse",_segment(pcm,False)),
                            ("Freefall",_segment(pcm,True,language)), ("Mit Pegelfilter",_filtered(pcm))):
            if stop.is_set():
                return ""
            rows.append(f"{title}   {len(data)//32} ms   {decode(data)}")
    return "\n".join(rows)


async def compare_routes(selected, same_device, send, stop, voice):
    """Two Windows APIs on one physical endpoint. No global input changes."""
    from freefall.audio.sources import mic_chunks
    if not same_device or freefall_equivalent(selected) != same_device:
        return ("end","Mikrofon geändert","Bitte das Testfenster neu öffnen.")
    async def packets(a,b):
        tasks = [asyncio.create_task(anext(stream)) for stream in (a,b)]
        try:
            first, second = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if second[1] != 16000 or len(first) != 960 or len(second[0]) != 960:
            raise ValueError("invalid_packet")
        return first, second[0]

    try:
        with microphone_lease(), microphone.quick_capture(), device_thread():
            async with (asyncio.timeout(10),
                        aclosing(microphone._device_pcm(selected[0],16000,selected[1])) as a,
                        aclosing(mic_chunks(rate=16000)) as b):
                left, right = bytearray(), bytearray()
                for n in range(136):
                    if stop.is_set():
                        return
                    x,y = await packets(a,b)
                    if n == 35:
                        if freefall_equivalent(selected) != same_device:
                            raise ValueError("device_changed")
                        send(("status","Jetzt einmal sprechen","Beide Eingänge desselben Headsets für drei Sekunden."))
                    if n >= 36:
                        left.extend(x)
                        right.extend(y)
    except (TimeoutError, StopAsyncIteration, ValueError, OSError):
        return ("end","Vergleich nicht möglich","Prüfe, ob beide Eingänge desselben Mikrofons verfügbar sind.")
    if stop.is_set():
        return
    send(("status","Mikrofon aus","Parakeet prüft die Aufnahme mit beiden Verfahren …"))
    text = await asyncio.to_thread(route_results,bytes(left),bytes(right),stop,voice.hear)
    return ("trial","Eingänge ohne Aktion",text)
