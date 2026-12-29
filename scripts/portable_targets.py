"""Local and window-relative OCR, accessibility and color target lookup."""
from dataclasses import dataclass
from io import BytesIO
import os
import re
import shutil
import subprocess

from PIL import ImageChops, ImageStat

from portable_input import require
from portable_stream import region_for
from skydive_pipeline.anchors import check_match, normalized
from skydive_pipeline.targets import visible


def difference(first, second):
    if first.size != second.size:
        raise ValueError("Bildgröße geändert.")
    return sum(ImageStat.Stat(ImageChops.difference(first, second)).mean) / 765


def jpeg(image, limit):
    image.thumbnail((limit, limit))
    out = BytesIO()
    image.save(out, format="JPEG", quality=86)
    return out.getvalue()


def ocr(image, offset):
    binary = shutil.which("tesseract")
    if not binary:
        raise RuntimeError("Lokale Texterkennung benötigt Tesseract im Suchpfad.")
    language = os.environ.get("SKYUSE_OCR_LANG", "eng")
    require(re.fullmatch(r"[a-zA-Z_]{3,30}(?:\+[a-zA-Z_]{3,30}){0,3}", language), "Ungültige OCR-Sprache.")
    buf = BytesIO()
    image.save(buf, format="PNG", compress_level=1)
    proc = subprocess.run([binary, "stdin", "stdout", "-l", language, "--psm", "11", "tsv"],
                          input=buf.getvalue(), capture_output=True, timeout=5,
                          env=dict(os.environ, OMP_THREAD_LIMIT="1"))
    if proc.returncode:
        raise RuntimeError("Texterkennung gescheitert. Tesseract-Sprachpaket prüfen.")
    groups = {}
    for line in proc.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cols = line.split("\t", 11)
        if len(cols) != 12 or cols[0] != "5" or not cols[11].strip():
            continue
        x, y, w, h = map(int, cols[6:10])
        words = groups.setdefault(tuple(cols[1:5]), [])
        words.append((cols[11].strip(), x, y, x+w, y+h, float(cols[10])))
    found = []
    for line in groups.values():
        x, y = min(r[1] for r in line), min(r[2] for r in line)
        w, h = max(r[3] for r in line)-x, max(r[4] for r in line)-y
        found.append(dict(label=" ".join(r[0] for r in line), role="text",
                          confidence=round(min(r[5] for r in line), 1),
                          box=[x+offset[0], y+offset[1], w, h]))
    return found


def solid_patch(patch):
    """Only one filled, centred patch. Allow rounded controls and disks."""
    w, h = patch.size
    if min(w, h) < 4:
        return False
    if patch.getextrema() == (255, 255):
        return True
    # Every row must contain one run across the centre. Above and below
    # it the outline can only taper. A gap, hole, satellite or second
    # object must never steer the pointer to an empty midpoint.
    pixels = patch.tobytes()
    total = 0
    previous = None
    for y in range(h):
        row = pixels[y*w:(y+1)*w]
        left, right = row.find(b"\xff"), row.rfind(b"\xff")
        if (not left <= w // 2 <= right or abs(left + right - (w-1)) > 1
                or row.find(b"\x00", left, right) >= 0):
            return False
        if previous is not None:
            a, b = previous
            if (y <= h // 2 and (left > a or right < b)) or (y > h // 2 and (left < a or right > b)):
                return False
        previous = left, right
        total += right - left + 1
    return total * 3 >= 2 * w * h


def color(image, offset, step):
    goal = step["target"]
    channels = bytes.fromhex(step["colors"][goal][1:])
    tol = step.get("tolerance", 14)
    parts = [c.point([255 if abs(v-d) <= tol else 0 for v in range(256)])
             for c, d in zip(image.split(), channels)]
    mask = ImageChops.darker(ImageChops.darker(*parts[:2]), parts[2])
    bbox = mask.getbbox()
    require(bbox, "Farbe im Ausschnitt nicht sichtbar.")
    l,t,r,b = bbox
    require(solid_patch(mask.crop(bbox)),
            "Keine eindeutige einfarbige Fläche. Ausschnitt eingrenzen.")
    return dict(label=goal, role="color", box=[l+offset[0],t+offset[1],r-l,b-t])


@dataclass
class Lookup:
    driver: object
    window: object
    feed: object
    task: object

    def scan(self, rect, source):
        region = region_for(rect, self.feed.size)
        if source == "ocr":
            frame = self.feed.read()
            targets = ocr(frame.crop(region), region)
        else:
            targets = self.driver.access(self.window)
            frame = self.feed.read()
        return visible(visible(targets, (0,0,*self.feed.size)), region), frame

    def search(self, options, exact=False):
        rect = options.get("region")
        via = options.get("via", "auto") if exact else (
            "ocr" if options.get("ocr") else "accessibility" if "ocr" in options else "auto")
        label = normalized(options["target"] if exact else options.get("match", ""))
        if via == "color":
            region = region_for(rect, self.feed.size)
            frame = self.feed.read()
            return [color(frame.crop(region), region, options)], frame, "color"
        for source in (("accessibility","ocr") if via == "auto" else (via,)):
            try:
                targets, frame = self.scan(rect, source)
            except RuntimeError:
                if via == "auto" and source == "accessibility":
                    continue
                raise
            matches = [t for t in targets if (normalized(t["label"]) == label if exact
                                               else label in normalized(t["label"]))]
            if matches or source == "ocr" or via != "auto" or (targets and not label):
                return matches, frame, source
        raise RuntimeError("Kein eindeutig prüfbares Ziel.")

    def inspect(self, state, opts):
        targets, frame, source = self.search(opts)
        shown = self.task.anchors.issue(state, targets[:16], source, opts.get("region"))
        return dict(stream=state, count=len(targets), source=source, frame=frame.frame,
                    targets=shown, truncated=len(shown)<len(targets))

    def resolve(self, state, step, *, permit=None,route=None):
        expected = None
        if step.get("via")=="preview":
            view=self.task.anchors.reference(state,step)
            frame=self.feed.read()
            point,end=view.verify(jpeg(frame.crop(view.region),1024),step)
            return point,dict(source="preview",frame=frame.frame,checked_frame=frame.frame,
                              **({"route_points":view.route_points} if step.get("waypoints") else {}),
                              **({"end_point":list(end)} if end else {}))
        if "anchor" in step:
            step, expected = self.task.anchors.restrict(state, step)
        if permit or route:
            source = "ocr"
            rows,frame = self.scan(step["region"],source)
            if route:route.recheck(rows)
            if permit:context = permit.verify(step,rows)
            matches = [r for r in rows if normalized(r["label"])==normalized(step["target"])]
        else:
            matches, frame, source = self.search(step, exact=True)
        require(len(matches) < 2, "Ziel mehrfach sichtbar. Ausschnitt eingrenzen.")
        require(bool(matches), "Keine eindeutige sichtbare Beschriftung gefunden.")
        match = matches[0]
        check_match(expected, match)
        require(match.get("confidence", 100) >= 50, "OCR-Treffer zu unsicher.")
        x, y, w, h = match["box"]
        point = x+w//2, y+h//2
        a, b = max(0,point[0]-46), max(0,point[1]-46)
        roi = a, b, min(93,frame.size[0]-a), min(93,frame.size[1]-b)
        before = frame.crop(roi)
        latest = self.feed.read()
        if permit:
            require(before.tobytes()==latest.crop(roi).tobytes() and
                    frame.crop(context).tobytes()==latest.crop(context).tobytes(),
                    "Ziel oder Kontext hat sich verändert.")
        require(difference(before, latest.crop(roi)) < .025, "Ziel hat sich verändert.")
        return point, dict(source=source, frame=frame.frame, checked_frame=latest.frame)
