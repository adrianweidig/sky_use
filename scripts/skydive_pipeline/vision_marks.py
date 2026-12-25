"""Opt-in local OCR tags for a single authorized preview. Never create input targets."""
import base64
from io import BytesIO

from .target_export import UNTRUSTED, inside, plain_text, protected


MAX_MARKS = 32
MAX_JPEG = 1_350_000
BAD_REPLY = "Markierte Vorschau nicht eindeutig. Sitzung und SkyUse-Version prüfen."
NEED_CROP = "Markierungen nur mit preview=true und expliziter region abrufen."


def validate_preview(opts):
    """Apply the same consent boundary to adapters and direct session requests."""
    preview = opts.get("preview", False)
    marks = opts.get("marks", False)
    if type(preview) is not bool or type(marks) is not bool or (marks and not preview):
        raise ValueError(NEED_CROP)
    if not preview:
        return
    region = opts.get("region")
    from .live_scope import permitted_size
    if (not inside(region, None) or min(region[2:]) < 8
            or (region[2] * region[3] > 4_000_000 and not permitted_size(region, marks=marks))
            or {"assess", "assessments", "facts"}.intersection(opts)
            or any(opts.get(k) for k in ("verify_goal", "include_targets", "match", "ocr"))):
        raise ValueError("Vorschau separat mit expliziter region bis vier Millionen Pixel abrufen.")


def _project(box, region, width, height):
    x, y, w, h = box
    rx, ry, rw, rh = region
    left, top = (x - rx) * width // rw, (y - ry) * height // rh
    right = ((x - rx + w) * width + rw - 1) // rw
    bottom = ((y - ry + h) * height + rh - 1) // rh
    return [left, top, right - left, bottom - top]


def _size_ok(region, width, height):
    w, h = region[2:]
    scale = min(1., 1024 / max(w, h))
    return (type(width) is int and type(height) is int and 1 <= min(width, height)
            and max(width, height) <= 1024 and abs(width - w * scale) < 1 and abs(height - h * scale) < 1)


def check_marked_reply(result, opts):
    """Reject mixed, stale or old-worker responses before returning any pixels or OCR."""
    state = result.get("stream")
    # A running session can have a separate, previously configured model
    # region. Its report or a whole-window change map must not ride along.
    fields = ("window", "bounds", "generation", "frames", "foreground", "portal_selected", "read_only")
    stream = {k: state[k] for k in fields if k in state} if type(state) is dict else {}
    if "error" in result or result.get("timed_out"):
        if {"preview", "_preview_jpeg", "targets", "marks"}.intersection(result):
            raise ValueError(BAD_REPLY)
        if "error" in result:
            return {k: v for k, v in result.items() if k in (
                "error", "code", "input_state", "stopped", "check_effect_before_retry", "requires_user_resume", "next")}
        return dict(stream=stream, timed_out=True, event=None,
                    next="Kein neues Bild bestätigt. Keine Eingabe wiederholen. Zustand erneut prüfen.")
    meta, image = result.get("preview"), result.get("_preview_jpeg")
    region = opts["region"]
    if (type(meta) is not dict or type(state) is not dict
            or not (state.get("foreground") is True or
                    (state.get("portal_selected") is True and state.get("read_only") is True))
            or set(meta) != {"region", "width", "height", "frame", "mimeType", "marks", "marks_truncated", "warning"}
            or not inside(meta["region"], None) or meta["region"] != region or meta["mimeType"] != "image/jpeg"
            or meta["warning"] != UNTRUSTED or type(meta["marks_truncated"]) is not bool
            or type(meta["frame"]) is not int or meta["frame"] <= opts.get("after_frame", 0)
            or not _size_ok(region, meta["width"], meta["height"])
            or type(image) is not str or not 0 < len(image) <= MAX_JPEG * 4 // 3
            or type(meta["marks"]) is not list or len(meta["marks"]) > MAX_MARKS
            or {"targets", "assessment", "verification", "marks"}.intersection(result)):
        raise ValueError(BAD_REPLY)
    for i, row in enumerate(meta["marks"], 1):
        if (type(row) is not dict or set(row) != {"number", "label", "box", "image_box"}
                or type(row["number"]) is not int or row["number"] != i
                or not plain_text(row["label"]) or row["label"] != plain_text(row["label"])[:120]
                or not inside(row["box"], region) or not inside(row["image_box"], None)
                or row["image_box"] != _project(row["box"], region, meta["width"], meta["height"])):
            raise ValueError(BAD_REPLY)
    # A worker may be older than the adapter. Only accept the stated crop size.
    from PIL import Image
    try:
        with Image.open(BytesIO(base64.b64decode(image, validate=True)), formats=("JPEG",)) as im:
            if im.size != (meta["width"], meta["height"]):
                raise ValueError(BAD_REPLY)
            im.verify()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError(BAD_REPLY) from None
    return dict(preview=meta, _preview_jpeg=image, stream=stream, frame=meta["frame"], timed_out=False)


def _reading_order(candidates):
    """Keep one table row together despite baseline or rounding differences."""
    line = []
    for candidate in sorted(candidates, key=lambda r: r[2][1] + r[2][3] / 2):
        _, y, _, h = candidate[2]
        center = y + h / 2
        if line and center - first > min(height, h) / 3:
            yield from sorted(line, key=lambda r: r[2][0])
            line.clear()
        if not line:
            first, height = center, h
        line.append(candidate)
    yield from sorted(line, key=lambda r: r[2][0])


def _placement(mask, box, tw, th):
    """Near the line, with a pointer. Never cover another tag or recognized text."""
    x, y, w, h = box
    midx, midy = x + w // 2, y + h // 2
    for px, py, direction in (
        (x - tw - 1, midy - th // 2, "right"), (x + w + 1, midy - th // 2, "left"),
        (midx - tw // 2, y - th - 1, "down"), (midx - tw // 2, y + h + 1, "up"),
    ):
        rect = (px, py, px + tw, py + th)
        if (px >= 0 and py >= 0 and rect[2] <= mask.width and rect[3] <= mask.height
                and mask.crop(rect).getbbox() is None):
            return px, py, direction
    return None


def _badge(font, text, w, h, direction):
    """Render at 4x, independent of host DPI and installed system fonts."""
    from PIL import Image, ImageDraw

    tag = Image.new("RGBA", (4 * w, 4 * h))
    draw = ImageDraw.Draw(tag)
    x, y, x2, y2 = 1, 1, 4 * w - 2, 4 * h - 2
    cx, cy = 2 * w, 2 * h
    if direction == "right":
        tip = [(x2 - 22, cy - 15), (x2, cy), (x2 - 22, cy + 15)]
        x2 -= 16
    elif direction == "left":
        tip = [(x + 22, cy - 15), (x, cy), (x + 22, cy + 15)]
        x += 16
    elif direction == "down":
        tip = [(cx - 15, y2 - 22), (cx, y2), (cx + 15, y2 - 22)]
        y2 -= 16
    else:
        tip = [(cx - 15, y + 22), (cx, y), (cx + 15, y + 22)]
        y += 16
    pink = "#ff69b5"
    draw.rounded_rectangle((x, y, x2, y2), radius=20, fill="#0b1835", outline=pink, width=6)
    draw.polygon(tip, fill=pink)
    l, t, r, b = font.getbbox(text)
    draw.text(((x + x2 - l - r) // 2, (y + y2 - t - b) // 2), text,
              font=font, fill="white", stroke_width=1, stroke_fill="white")
    return tag.resize((w, h), Image.Resampling.LANCZOS)


def mark_preview(data, region, rows):
    """Render new JPEG bytes. The OCR rows and bytes must share a single source crop."""
    from PIL import Image, ImageDraw, ImageFont

    if type(rows) is not list or not inside(region, None) or not 0 < len(data) <= MAX_JPEG:
        raise ValueError(BAD_REPLY)
    with Image.open(BytesIO(data), formats=("JPEG",)) as source:
        width, height = source.size
        if not _size_ok(region, width, height):
            raise ValueError(BAD_REPLY)
        frame = source.convert("RGB")
    mask = Image.new("1", frame.size)
    block = ImageDraw.Draw(mask)
    candidates = {}
    truncated = len(rows) >= 400
    for row in rows[:400]:
        if type(row) is not dict or not inside(row.get("box"), region):
            truncated = True
            continue
        box = list(row["box"])
        view = _project(box, region, width, height)
        x, y, w, h = view
        block.rectangle((x, y, x + w - 1, y + h - 1), fill=1)
        text = plain_text(row.get("label"))
        if row.get("role") != "text" or protected(row) or not text:
            truncated = True
            continue
        truncated |= len(text) > 120
        candidates.setdefault((tuple(box), text.casefold()), (text[:120], box, view))

    marks = []
    th = 20 + min(6, max(width, height) // 160)
    font = ImageFont.load_default(size=(th - 9) * 4)
    for label, box, view in _reading_order(candidates.values()):
        if len(marks) == MAX_MARKS:
            truncated = True
            break
        number = len(marks) + 1
        text = f"#{number}"
        tw = (font.getbbox(text)[2] + 3) // 4 + 14
        place = _placement(mask, view, tw, th)
        if not place:
            truncated = True
            continue
        x, y, direction = place
        tag = _badge(font, text, tw, th, direction)
        frame.paste(tag, (x, y), tag)
        block.rectangle((x - 1, y - 1, x + tw, y + th), fill=1)
        marks.append(dict(number=number, label=label, box=box, image_box=view))
    for quality in (92, 82):
        out = BytesIO()
        frame.save(out, format="JPEG", quality=quality, subsampling=0)
        if out.tell() <= MAX_JPEG:
            return out.getvalue(), dict(width=width, height=height, marks=marks,
                                        marks_truncated=truncated, warning=UNTRUSTED)
    raise ValueError("Vorschau zu groß. Ausschnitt verkleinern.")
