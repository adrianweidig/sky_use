"""Opt-in microphone-specific wake pattern. No recording, transcript or commands."""
from __future__ import annotations

import asyncio
from contextlib import aclosing
from pathlib import Path
import queue
import sys
import threading

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skydive_pipeline import live_voice, microphone, wake_audio, wake_pattern, wake_store, wake_trial
from skydive_pipeline.wake_audio import device_folder, selected_input
from skydive_pipeline.voice_guard import microphone_lease, VoiceBusy


class Cancelled(Exception):
    pass


async def _listen(stream, report, stop, warmup_ms=1260, *, verify=False):
    """Drain settling audio and delimit a single example, with a fresh VAD."""
    seg = wake_audio.Segments(verify=verify)
    warmup = wake_pattern.RATE * 2 * warmup_ms // 1000
    remaining = wake_pattern.RATE * 2 * 5
    async for chunk in stream:
        if stop.is_set():
            raise Cancelled
        if warmup > 0:
            warmup -= len(chunk)
            if warmup <= 0:
                report()
            continue
        pcm = seg.feed(chunk, fast=False)
        if pcm is not None:
            return pcm
        remaining -= len(chunk)
        if remaining <= 0:
            return None
    raise OSError("input_closed")


async def take(index, key, report, stop, *, verify=False):
    async with asyncio.timeout(8), aclosing(microphone._device_pcm(index, wake_pattern.RATE, key)) as stream:
        return await _listen(stream, report, stop, verify=verify)


async def _enroll(index, key, word, update, stop):
    """Keep the Bluetooth mic open between examples. No playback during training."""
    examples = []
    total = wake_pattern.QUICK_REPETITIONS
    async with asyncio.timeout(90), aclosing(microphone._device_pcm(index, wake_pattern.RATE, key)) as stream:
        for attempt in range(16):
            label = f"Einlernen  {len(examples)+1} / {total}"
            if not attempt:
                update("Mikrofon startet …", label)
            pcm = await _listen(stream, lambda: update("Jetzt „" + word + "“ sagen", label), stop,
                                1260 if not attempt else 1080)
            bank, _ = wake_pattern.analyze(pcm) if pcm else (None, False)
            if not bank or not 16 <= len(bank) <= 128:
                update("Kein einzelnes Wort erfasst", "Bitte nach „Jetzt“ einmal sprechen und kurz warten.")
                continue
            examples.append(bank)
            update("Kurze Pause", label)
            if len(examples) < total:
                continue
            try:
                if total <= 7:
                    selected, model, _ = wake_pattern.shortlist(examples)
                    return selected, model
                selected = wake_pattern.training_bank(examples)
                return selected, wake_pattern.Detector(selected)
            except ValueError:
                if total == wake_pattern.REPETITIONS:
                    break
                total = total + 1 if total < 7 else wake_pattern.REPETITIONS
                update("Weitere Probe", "SkyUse sucht fünf zusammenpassende Beispiele.")
    return [], None


async def calibrate(selected, voice, send, stop, learn=False):
    from skydive_pipeline import local_speech_output as output
    from skydive_pipeline.neural_catalog import alias
    from skydive_pipeline.wake_decision import check_recording, transcribe
    from skydive_pipeline.audio_route import device_thread
    index, key, name = selected
    checks = []
    with microphone_lease(), microphone.quick_capture(), device_thread():
        if selected_input() != selected:
            raise ValueError("device_changed")
        wake_pattern._basis()
        original = wake_audio.load(voice.word) if wake_store.has(voice.word) else None
        hybrid = not learn and wake_audio.hybrid_enabled(voice.word)
        if hybrid:
            from skydive_pipeline import studio_recognizer
            primary = studio_recognizer.load() or "parakeet:v3"
            await transcribe(primary, None, voice.hear)
        cue = None
        if alias(voice.name) and voice.mode != "off":
            cue = await output.prepare_reply(voice.acknowledgment("de"), voice, "de")

        def update(head, body):
            if stop.is_set():
                raise Cancelled
            send(("status", head, body))

        async def sample(number):
            label = f"Test  {number} / 3"
            update("Kurze Pause", label)
            await asyncio.sleep(.8)
            if stop.is_set():
                raise Cancelled
            try:
                return await take(index, key, lambda: update("Jetzt „" + voice.word + "“ sagen", label),
                                  stop, verify=hybrid)
            except TimeoutError:
                return None

        examples, detector = await _enroll(index, key, voice.word, update, stop) if learn else ([], None)
        if learn and detector is None:
            return ("end", "Kein verlässliches Klangmuster", "Profil unverändert. „Nur testen“ prüft auch die aktivierte lokale Worterkennung.")

        for n in range(1, 4):
            pcm = await sample(n)
            value, filtered = wake_pattern.analyze(pcm) if pcm else (None, False)
            prior = bool(value and original and wake_audio.accepts(original, value, filtered=filtered))
            hit = bool(value and wake_audio.accepts(detector, value, filtered=filtered)) if learn else prior
            reason = "Klangmuster" if hit else "Kein Treffer im Klangvergleich"
            if not pcm:
                reason = "Keine abgeschlossene Äußerung erkannt"
            elif hybrid:
                update("Prüfe das Wort lokal …", f"Test  {n} / 3")
                text = await transcribe(primary, pcm, voice.hear)
                if live_voice.decode_heard(text, voice.word, alternate=voice.alternate)[0] == "stop":
                    return ("end", "Test beendet", "Das Mikrofon ist aus.")
                alternatives = []
                matched, command = await check_recording(
                    text, pcm, voice, lambda _: None, primary=primary, preview=alternatives.append, acoustic=prior)
                hit = matched and command is None
                reason = "Wort bestätigt" if hit else "Wort nicht bestätigt"
                if not hit:
                    for model, token in zip((primary.split(":")[0].title(), "Canary"), [text, *alternatives]):
                        if isinstance(token, str) and token.isprintable() and token.strip():
                            reason += f"    {model} „{token.strip()[:22]}“"
                # Numeric diagnostics only, no words or individual features.
                from freefall.audio.vad import rms_dbfs
                print("trial", n, "ms", len(pcm)//32, "frames", len(value or ()),
                      "dBFS", round(rms_dbfs(pcm)), "dual", bool(alternatives), flush=True)
            update("Erkannt" if hit else "Kein Treffer", f"Test  {n} / 3    {reason}")
            played = False
            if hit and voice.mode != "off" and not stop.is_set():
                played = await (output.play_reply(cue) if cue else output.speak(voice.acknowledgment("de"), voice, "de"))
            checks.append((int(prior), int(hit), int(bool(played))))
            await asyncio.sleep(.8 if played else 2.)
        counts = tuple(map(sum, zip(*checks)))
        print("headset test", len(examples), "pattern / hits / playback", counts, flush=True)
        if not learn:
            return ("end", f"{counts[1]} von 3 erkannt", f"Audioausgabe {counts[2]} von 3. Mikrofon aus. Kein Profil geändert.")
        if counts[1] < 2 or stop.is_set():
            return ("end", f"{counts[1]} von 3 erkannt", "Zu wenige Treffer für ein neues Muster. Dein Profil bleibt unverändert.")
        if selected_input() != selected:
            raise ValueError("device_changed")
        if original is None:
            wake_store.save(voice.word, examples)
        else:
            wake_store.save(voice.word, examples, root=device_folder(name))
        return ("end", f"{counts[1]} von 3 erkannt", f"Klangmuster gespeichert. Audioausgabe {counts[2]} von 3.")


def main():
    import tkinter as tk
    from tkinter import messagebox
    from skydive_pipeline.studio_launcher import identify_windows_process
    identify_windows_process()
    root = tk.Tk()
    root.title("SkyUse Mikrofon testen")
    root.attributes("-topmost", True)
    root.resizable(False,False)
    bg = "#10192c"
    root.configure(background=bg,padx=25,pady=21)
    messages = queue.SimpleQueue()
    stop = threading.Event()
    work = expiry = None
    voice = live_voice.load()
    try:
        selected = selected_input()
        equivalent = wake_trial.freefall_equivalent(selected)
    except Exception:
        messagebox.showerror("SkyUse", "Richte zunächst das Aktivierungswort ein und prüfe das Standardmikrofon.",parent=root)
        root.destroy()
        return
    def label(text,size,color,bold=False):
        result=tk.Label(root,text=text,font=("Segoe UI",size,"bold" if bold else "normal"),
                        wraplength=500,justify="left",anchor="w",bg=bg,fg=color)
        result.pack(fill="x",pady=4)
        return result
    label("SKYUSE    /    "+selected[2],11,"#99bfff",True)
    head=label("„"+voice.word+"“ prüfen",19,"#71ead6",True)
    intro = ("„Freefall vergleichen“ prüft beide Eingänge desselben Mikrofons. " if equivalent else "")
    intro += "„Modelle vergleichen“ prüft die passenden lokalen Erkenner. "
    detail=label(intro + "Je Vergleich drei Sekunden. „Nur testen“ macht drei Versuche mit Antwort.",12,"white")
    label("Die Ergebnisse des Vergleichs verschwinden nach 45 Sekunden. Nur beim Einlernen wird ein geprüftes Klangmuster gespeichert. Keine Tondateien oder Aufträge. Esc bricht ab.",10,"#c0cde0")
    row=tk.Frame(root,bg=bg)
    row.pack(fill="x",pady=(13,0))
    def run(learn):
        try:
            if learn == "routes":
                result = asyncio.run(wake_trial.compare_routes(selected, equivalent, messages.put, stop, voice))
                if not result:
                    return
            elif learn == "trial":
                result = asyncio.run(wake_trial.trial(selected, messages.put, stop, voice))
                if not result:
                    return
            elif learn is None:
                from skydive_pipeline.local_speech_output import speak
                ok = voice.mode != "off" and asyncio.run(speak(voice.acknowledgment("de"),voice,"de"))
                result = ("end","Audioausgabe beendet" if ok else "Keine Audioausgabe",
                          "Das Mikrofon blieb aus." if ok else "Prüfe Stimme, Sprachmodus und Ausgabegerät.")
            else:
                result = asyncio.run(calibrate(selected,voice,messages.put,stop,learn))
        except Cancelled:
            return
        except VoiceBusy:
            result=("end","Mikrofon belegt","Bitte die andere Sprachsitzung beenden.")
        except Exception as exc:
            print("headset error",type(exc).__name__,flush=True)
            result=("end","Test unterbrochen","Bitte Verbindung und Standardmikrofon prüfen.")
        messages.put(result)
    def start(learn=False):
        nonlocal work, expiry
        if work and work.is_alive():
            return
        if expiry:
            root.after_cancel(expiry)
            expiry = None
        comparison.configure(state="disabled")
        trial.configure(state="disabled")
        launch.configure(state="disabled")
        teach.configure(state="disabled")
        sound.configure(state="disabled")
        remove.configure(state="disabled")
        head.configure(text="Vorbereitung …")
        detail.configure(text="Das Mikrofon bleibt aus." if learn is None else
                         "Bei „Jetzt“ einmal sprechen. Drei Sekunden, keine Speicherung." if learn in ("trial","routes") else
                         "Das Mikrofon startet gleich. Bitte kurz warten.")
        work=threading.Thread(target=run,args=(learn,),daemon=True)
        work.start()
    def close(*_):
        stop.set()
        if work and work.is_alive():
            root.after(100,close)
        else:
            root.destroy()
    def clear():
        if messagebox.askyesno("SkyUse","Nur das zusätzliche Muster für dieses Mikrofon entfernen?",parent=root):
            wake_store.forget(root=device_folder(selected[2]))
            remove.configure(state="disabled")
            head.configure(text="Gerätemuster entfernt")
    def forget_result():
        nonlocal expiry
        expiry = None
        head.configure(text="Mikrofon aus")
        detail.configure(text="Vergleich beendet. Dein Profil ist unverändert.")

    def poll():
        nonlocal expiry
        while not messages.empty() and not stop.is_set():
            kind,h,d=messages.get()
            head.configure(text=h)
            detail.configure(text=d)
            if kind=="trial":
                expiry = root.after(45000, forget_result)
            if kind in ("end","trial"):
                comparison.configure(state="normal")
                trial.configure(state="normal")
                launch.configure(state="normal")
                teach.configure(state="normal")
                sound.configure(state="normal")
                if wake_store.has(voice.word,root=device_folder(selected[2])):
                    remove.configure(state="normal")
        root.after(90,poll)
    def button(text,command,color):
        b=tk.Button(row,text=text,command=command,bg=color,fg="#ffffff",relief="flat",padx=14,pady=6,font=("Segoe UI",10,"bold"))
        b.pack(side="left",padx=(0,8))
        return b
    comparison=button("Freefall vergleichen",lambda:start("routes"),"#1656ac")
    if not equivalent:
        comparison.pack_forget()
    trial=button("Modelle vergleichen",lambda:start("trial"),"#1656ac")
    row=tk.Frame(root,bg=bg)
    row.pack(fill="x",pady=(8,0))
    launch=button("Nur testen",start,"#1656ac")
    teach=button("Muster lernen",lambda:start(True),"#33415b")
    button("Schließen",close,"#33415b")
    row=tk.Frame(root,bg=bg)
    row.pack(fill="x",pady=(8,0))
    sound=button("Antwort anhören",lambda: start(None),"#33415b")
    remove=button("Muster entfernen",clear,"#33415b")
    if not wake_store.has(voice.word,root=device_folder(selected[2])):
        remove.configure(state="disabled")
    root.protocol("WM_DELETE_WINDOW",close)
    root.bind("<Escape>",close)
    root.after(100,poll)
    root.after(180000,lambda: close() if not work else None)
    root.mainloop()


if __name__=="__main__":
    main()
