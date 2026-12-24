"""Opt-in local test recording. No audio, global input hook or desktop capture.

A trusted caller supplies a window-local RegionStream and a scope check. A
failure closes the writer. Only keys successfully sent by control() are logged.
No prompt, OCR string, title, process identity or user keystroke is logged.
"""
from pathlib import Path
import json
import shutil
import subprocess
import threading
from time import perf_counter as clock


class Recording:
    def __init__(self, path, source, check, status, *, fps=25, encoder="libx264"):
        self.path, self.source, self.check, self.status = Path(path), source, check, status
        if type(fps) is not int or not 1<=fps<=60 or any(n%2 for n in source.size):
            raise ValueError("Choose 1–60 fps and even output dimensions.")
        if self.path.suffix != ".mkv" or self.path.exists() or self.path.with_suffix(".json").exists():
            raise ValueError("Use a new MKV output path.")
        self.encoder, self.fps = encoder, fps
        self.ready, self.end = threading.Event(),threading.Event()
        self.thread = threading.Thread(target=self.pump,name="SkyUse capture",daemon=True)
        self.writes, self.states, self.events = [],[],[]
        self.error, self.latest = None, None
        self.count = self.copies = self.largest_gap = 0
        self.started = self.ended = None

    def on_input(self, at, chord, ttl_ms):
        self.writes.append((self.ms(at),list(chord),ttl_ms))

    def event(self, name):
        if name not in ("start","control","goal","pause","verify","stop","end"):
            raise ValueError("Unknown event.")
        self.events.append([self.ms(clock()),name])

    def ms(self, at):
        return max(0,round((at-self.started)*1000))

    def __enter__(self):
        binary = shutil.which("ffmpeg")
        if not binary:
            raise RuntimeError("FFmpeg ist nicht verfügbar.")
        w,h = self.source.size
        codec = {"h264_nvenc":["-preset","p3","-rc","constqp","-qp","15"],
                 "libx264":["-preset","ultrafast","-crf","15"]}[self.encoder]
        command = [binary,"-hide_banner","-loglevel","error","-nostdin","-n",
                   "-f","rawvideo","-pix_fmt","bgra","-video_size",f"{w}x{h}",
                   "-framerate",str(self.fps),"-i","pipe:0","-an","-map_metadata","-1",
                   "-pix_fmt","yuv420p","-c:v",self.encoder,*codec,"-g",str(self.fps*2),
                   "-bf","0",str(self.path)]
        self.writer = subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,
                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.thread.start()
        if not self.ready.wait(6) or self.error or self.count == 0:
            self.finish()
            raise RuntimeError(self.error or "Kein freigegebenes Videobild.")
        return self

    def pump(self):
        image = previous = None
        try:
            while not self.end.is_set():
                if self.started is not None:
                    until = self.started + self.count/self.fps
                    if self.end.wait(max(0,until-clock())):
                        break
                self.check()
                pixels = self.source.next()
                self.check()
                if pixels is not None:
                    image = bytes(pixels)
                    self.latest = (clock(),image)
                if image is None:
                    continue
                now = clock()
                if self.started is None:
                    self.started = now
                state = self.status()
                if not state or state=="background":
                    raise RuntimeError("SkyUse-Anzeige oder Fokus verloren.")
                if not self.states or self.states[-1][1] != state:
                    self.states.append([self.ms(now),state])
                # Fixed timeline tied to monotonic time, not the number of
                # updates delivered. Never synthesize a missing intermediate view.
                wanted = max(self.count+1, 1+round((now-self.started)*self.fps))
                if wanted-self.count > self.fps:
                    raise RuntimeError("Aufzeichnung über eine Sekunde im Rückstand.")
                self.largest_gap = max(self.largest_gap,wanted-self.count-1)
                while self.count+1 < wanted and previous is not None:
                    self.writer.stdin.write(previous)
                    self.copies += 1
                    self.count += 1
                self.writer.stdin.write(image)
                self.count += 1
                self.copies += int(pixels is None)
                previous = image
                self.ready.set()
        except BaseException as exc:
            self.error = str(exc)[:240] or "Stream unterbrochen."
            self.ready.set()
        finally:
            self.ended = clock()
            self.end.set()

    def finish(self):
        self.end.set()
        self.thread.join(6)
        if self.thread.is_alive():
            self.writer.terminate()
            self.thread.join(3)
            self.error = "Encoder reagiert nicht."
        try:
            self.writer.stdin.close()
        except BrokenPipeError:
            self.error = self.error or "Encoder beendet."
        try:
            code = self.writer.wait(timeout=12)
        except subprocess.TimeoutExpired:
            self.writer.kill()
            code = self.writer.wait()
        if code:
            self.error = self.error or "Videoencoder fehlgeschlagen."
        if self.started is None:
            return
        output=dict(size=self.source.size, fps=self.fps, encoder=self.encoder, frames=self.count,
                    duplicate_frames=self.copies, max_gap_frames=self.largest_gap,
                    elapsed_ms=self.ms(self.ended), input=self.writes, states=self.states, events=self.events,
                    complete=not self.error)
        with self.path.with_suffix(".json").open("x",encoding="utf-8") as file:
            json.dump(output,file,separators=(",",":"))

    def __exit__(self, kind, value, tb):
        if kind:
            self.error = self.error or "Abbruch."
        self.finish()
        if not kind and self.error:
            raise RuntimeError(self.error)
