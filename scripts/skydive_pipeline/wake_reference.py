"""On-device comparison of a configured wake phrase, independent of spelling.

The optional reference bank contains only synthetic examples. The installed
Canary encoder supplies short time sequences. No voice identity or commands.
"""
from functools import lru_cache
from dataclasses import replace

from . import live_voice

WIDTH = 1024


def encode(model, pcm):
    import numpy as np
    if not 6400 <= len(pcm) <= 64000 or len(pcm) % 2:
        return None
    samples = np.frombuffer(pcm, "<i2").astype("f") / 32768
    if np.mean(np.abs(samples) > .998) > .005:
        return None
    power = (samples[:len(samples)//160*160].reshape(-1,160)**2).mean(axis=1)
    peak = float(power.max())
    active = np.flatnonzero(power > max(.00001, peak * .003))
    if peak < 4e-5 or len(active) < 12:
        return None
    lo, hi = int(active[0]), int(active[-1])+1
    if not 24 <= hi-lo <= 132:
        return None
    # Match the leading and trailing context across Bluetooth and desktop inputs.
    wave = np.pad(samples[lo*160:hi*160], (2400,4400))
    asr = model.asr.asr
    features = asr._preprocessor(wave[None,:], np.array([len(wave)], dtype=np.int64))
    vectors, mask = asr._encode(*features)
    sequence = vectors[0, :int(mask.sum()), ::8].copy()
    if (sequence.ndim != 2 or sequence.shape[1] != WIDTH or
            not 5 <= len(sequence) <= 32 or not np.isfinite(sequence).all()):
        return None
    return sequence / np.maximum(np.linalg.norm(sequence,axis=1,keepdims=True), .001)


def build(file, *, positive, negative, styles, language):
    """Generate an optional, local-only bank from verified installed voice assets."""
    import numpy as np
    import threading
    from freefall.audio import local_speech
    from freefall.audio.sources import resample
    from . import neural_speech
    from .studio_launcher import _check_path

    if min(len(positive), len(negative)) * len(styles) < 3 or (len(positive)+len(negative))*len(styles) > 120:
        raise ValueError("Invalid reference count")
    model = local_speech.Model("canary:180m-flash")
    rows = []
    for word in (*positive, *negative):
        for style in styles:
            voice = live_voice.Voice(name="Supertonic 3 "+style, hear=language, volume=85)
            for rate in (0,-1,1):
                try:
                    reply = neural_speech.render(word+".", replace(voice,rate=rate), language, threading.Event())
                    pcm = resample(reply.pcm,reply.rate,16000)
                    sequence = encode(model,bytes(4800)+pcm+bytes(8800))
                except ValueError:
                    continue
                if sequence is not None:
                    break
            else:
                raise ValueError(f"No usable reference for {word}, {style}")
            rows.append(np.rint(sequence.clip(-.24,.24)*500).astype("i1"))
    _check_path(file)
    raw = bytes(map(len,rows))+np.concatenate(rows).tobytes()
    with file.open("xb") as stream:
        stream.write(raw)
    return len(raw)


@lru_cache(maxsize=1)
def _load(file, count):
    import numpy as np
    if type(count) is not int or not 6 <= count <= 120:
        raise ValueError("Invalid reference count")
    with file.open("rb") as stream:
        raw = stream.read(count*(1+32*WIDTH)+1)
    lengths = list(raw[:count])
    if len(lengths) != count or min(lengths)<5 or max(lengths)>32 or len(raw) != count+sum(lengths)*WIDTH:
        raise ValueError("Invalid reference bank")
    data = np.frombuffer(raw, dtype="i1", offset=count).reshape(-1,WIDTH).astype("f")
    data /= np.maximum(np.linalg.norm(data,axis=1,keepdims=True),1)
    return data, np.cumsum([0,*lengths[:-1]]), np.array(lengths)


def scores(model, pcm, row):
    import numpy as np
    from .wake_models import asset, base
    spec = row["canary"]
    count, cut = spec["total"], spec["positive"]
    if type(cut) is not int or type(count) is not int or not 3 <= cut <= count - 3:
        raise ValueError("Invalid reference split")
    bank, starts, lengths = _load(asset(row, "canary", base().parent), count)
    probe = encode(model, pcm)
    if probe is None:
        return 0., 0.
    similarity = bank @ probe.T
    # Both directions must align. A matching syllable within a longer
    # utterance cannot compensate for a poor match to the rest of the audio.
    a = np.add.reduceat(similarity.max(axis=1), starts) / lengths
    b = np.maximum.reduceat(similarity, starts, axis=0).mean(axis=1)
    combined = np.minimum(a,b)
    return float(np.sort(combined[:cut])[-3:].mean()), float(np.sort(combined[cut:])[-3:].mean())


def matches(model, pcm, row):
    # Cosine similarities, not confidence percentages. Require the three
    # nearest positives to beat the nearest confusable words by a margin.
    positive, negative = scores(model, pcm, row)
    return positive >= .86 and positive - negative >= .025
