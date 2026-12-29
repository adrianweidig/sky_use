"""Bounded local event receipts and ordered, host-supplied data parts."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from io import BytesIO
import wave

from PIL import Image

from .annotations import identifier, require

EVENTS=frozenset(("created","attachmentRequest","attachmentChunk","attachmentUnavailable",
                  "historyRequest","memoryUpdate","memoryUpdateChunk","accepted","commands",
                  "label","safetyStarted","safetyFinished","tool","inspectStarted","frameTelemetry",
                  "error","closed"))


@dataclass(frozen=True)
class Event:
    sequence: int
    kind: str
    frame: int | None = None
    outcome: str | None = None


class Receipts:
    """Only sequence numbers, event category, local frame ID and an allowlisted result."""
    def __init__(self):
        self._rows=deque(maxlen=256)
        self._counts=Counter()
        self._total=0
        self._closed=False
        self.add("created")

    def add(self, kind, *, frame=None, outcome=None):
        require(type(kind) is str and kind in EVENTS, "unknown_event")
        require(frame is None or type(frame) is int and frame>0)
        require(outcome is None or type(outcome) is str and outcome in
                ("allowed","blocked","cancelled","unavailable","dispatched","uncertain","rejected"))
        if self._closed:
            return
        self._total+=1
        self._counts[kind]+=1
        self._rows.append(Event(self._total,kind,frame,outcome))
        self._closed=kind=="closed"

    def read(self, after=0):
        require(type(after) is int and 0<=after<=self._total,"invalid_event_cursor")
        return tuple(row for row in self._rows if row.sequence>after)

    def summary(self):
        return dict(total=self._total,omitted=self._total-len(self._rows),counts=dict(self._counts),
                    closed=self._closed)


@dataclass(frozen=True)
class Part:
    transfer: str = field(repr=False)
    index: int
    count: int
    data: bytes = field(repr=False)


def parts(transfer, data, *, size=32768):
    identifier(transfer)
    require(type(data) is bytes and 0<len(data)<=2_000_000 and type(size) is int
            and 1<=size<=65536,"invalid_part_size")
    count=(len(data)+size-1)//size
    require(count<=256,"part_limit")
    return tuple(Part(transfer,i,count,data[i*size:(i+1)*size]) for i in range(count))


def assemble(transfer, chunks, *, expected_bytes, limit=2_000_000):
    """Strictly ordered, single-transfer assembly. Never yield an incomplete body."""
    identifier(transfer)
    require(type(expected_bytes) is int and 0<expected_bytes<=limit<=2_000_000 and
            type(chunks) in (tuple,list) and 1<=len(chunks)<=256,"invalid_transfer")
    buf=bytearray()
    for i,chunk in enumerate(chunks):
        require(type(chunk) is Part and type(chunk.transfer) is str and chunk.transfer==transfer
                and type(chunk.count) is int and chunk.count==len(chunks)
                and type(chunk.index) is int and chunk.index==i and type(chunk.data) is bytes
                and 0<len(chunk.data)<=65536 and len(buf)+len(chunk.data)<=expected_bytes,
                "invalid_part")
        buf.extend(chunk.data)
    require(len(buf)==expected_bytes,"truncated_transfer")
    return bytes(buf)


def attachment_kind(data):
    """Accept an explicit bounded JPEG or uncompressed mono PCM16 WAV only."""
    require(type(data) is bytes and 0<len(data)<=2_000_000,"attachment_limit")
    try:
        if data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
            with Image.open(BytesIO(data),formats=("JPEG",)) as image:
                require(max(image.size)<=2048 and image.width*image.height<=2_000_000,
                        "attachment_size")
                image.load()
            return "image"
        if data.startswith(b"RIFF") and data[8:12]==b"WAVE":
            with wave.open(BytesIO(data),"rb") as audio:
                require(audio.getnchannels()==1 and audio.getsampwidth()==2
                        and 8000<=audio.getframerate()<=48000 and audio.getcomptype()=="NONE"
                        and 0<audio.getnframes()<=30*audio.getframerate(),"invalid_wave")
                count=audio.getnframes()
                require(len(audio.readframes(count))==2*count,"invalid_wave")
            return "audio"
    except (OSError, EOFError, SyntaxError, wave.Error, Image.DecompressionBombError):
        pass
    raise ValueError("invalid_attachment")
