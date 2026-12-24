"""Latest-frame observer. Old frames are discarded; model calls never run in this loop."""
import base64
import io
import threading
import time

from PIL import Image, ImageChops

from .types import Element, Snapshot
from .targets import controls


class Observer:
    def __init__(self, native):
        self.native = native
        self.condition = threading.Condition()
        self.closed = threading.Event()
        self.latest = None
        self.error = None
        self.worker = threading.Thread(target=self._pump, daemon=True)

    def start(self):
        self.worker.start()
        return self

    def _pump(self):
        gen = seq = 0
        previous = None
        try:
            while not self.closed.is_set():
                self.native.check()
                packet = self.native.frame(gen, seq)
                if packet is None:
                    self.closed.wait(.002)
                    continue
                g, n, pixels = packet
                image = Image.frombytes("RGB", (320, 192), pixels, "raw", "RGBX")
                if previous is None or g != gen:
                    cells = [0.0] * 60
                else:
                    r, green, b = ImageChops.difference(image, previous).split()
                    delta = ImageChops.lighter(ImageChops.lighter(r, green), b)
                    cells = [v / 255 for v in delta.resize((10, 6), Image.Resampling.BOX).tobytes()]
                with self.condition:
                    self.latest = Snapshot(n, g, max(cells), cells)
                    self.condition.notify_all()
                gen, seq, previous = g, n, image
        except Exception as exc:
            with self.condition:
                self.error = exc
                self.condition.notify_all()

    def snapshot(self, after=0, timeout=3, generation=None):
        deadline = time.monotonic() + timeout
        with self.condition:
            while not self.closed.is_set():
                if self.error:
                    raise RuntimeError(f"Bildstrom unterbrochen ({type(self.error).__name__}) – {str(self.error)[:150]}") from self.error
                if (self.latest and self.latest.frame > after and
                        (generation is None or self.latest.generation == generation)):
                    return self.latest
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.condition.wait(remaining)
        return None

    def elements(self, source="controls", region=None):
        opts = {"region": list(region)} if region else {}
        result = self.native.call(source, **opts)
        raw = controls(result, region) if source == "controls" else result.get("targets", [])
        return [Element(x["label"], tuple(x["box"]), source, x.get("role", ""))
                for x in raw if x.get("label") and len(x.get("box", [])) == 4]

    def image(self, region=None):
        args = {"size": 1280}
        if region:
            args["region"] = list(region)
        result = self.native.call("vision", **args)
        return base64.b64decode(result["jpeg"], validate=True), result["box"]

    def close(self):
        self.closed.set()
        with self.condition:
            self.condition.notify_all()
        if self.worker.is_alive():
            self.worker.join(.5)
