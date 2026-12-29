"""Private, closed-set keyword detector for the optional two-turn listener.

Only the local speech extra needs NumPy. Keep it out of Studio, core and CLI
startup. The decision is one bit. This is not a voice identity check.
"""
from __future__ import annotations

from functools import lru_cache

RATE = 16000
QUICK_REPETITIONS = 5
REPETITIONS = 10
STEPS = 32
FRAME = 480  # 30 ms, 50% overlap
HOP = FRAME // 2


@lru_cache(maxsize=1)
def _basis():
    import numpy as np

    # 32 overlapping mel filters. Ignore DC, rumble and the microphone edge.
    edges = np.geomspace(700 + 110, 700 + 7400, 34) - 700
    bins = np.fft.rfftfreq(512, 1 / RATE)[:, None]
    left = (bins - edges[:-2]) / (edges[1:-1] - edges[:-2])
    right = (edges[2:] - bins) / (edges[2:] - edges[1:-1])
    filters = np.maximum(0, np.minimum(left, right))
    filters /= filters.sum(axis=0)
    # Omit the gain coefficient. Preserve 16 coefficients of the spectral shape.
    basis = np.cos(np.pi / 32 * (np.arange(32)[:, None] + .5) * np.arange(1, 17))
    return np.hanning(FRAME).astype('f'), filters.astype('f'), basis.astype('f')


def features(pcm):
    """16 kHz PCM16 mono. Return quantized cepstra, never audio or a transcript."""
    import numpy as np

    if not 6400 <= len(pcm) <= RATE * 2 * 4 or len(pcm) % 2:
        return None
    samples = np.frombuffer(pcm, dtype="<i2").astype('f') / 32768
    if np.mean(np.abs(samples) > .998) > .005:
        return None
    raw = np.lib.stride_tricks.sliding_window_view(samples, FRAME)[::HOP]
    power = (raw ** 2).mean(axis=1)
    peak = float(power.max())
    if peak < 4e-5:
        return None
    active = np.flatnonzero(power > max(8e-6, peak * .0016))
    if len(active) < 8:
        return None
    first = max(0, active[0] - 1)
    last = min(len(power), active[-1] + 2)
    window, filters, basis = _basis()
    emphasized = samples.copy()
    emphasized[1:] -= .96 * samples[:-1]
    chunks = np.lib.stride_tricks.sliding_window_view(emphasized, FRAME)[::HOP][first:last]
    spectrum = np.abs(np.fft.rfft(chunks * window, 512)) ** 2
    mel = spectrum @ filters
    mel = np.log(np.maximum(mel, mel.max() * 1e-5))
    vectors = mel @ basis
    # Retain part of the mean for distinctive vowel shapes. Limit loudness bias.
    vectors -= .65 * vectors.mean(axis=0)
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.median(lengths) < 4 or np.mean(np.std(vectors, axis=0)) < 1:
        return None
    scaled = vectors / np.maximum(lengths, 5)
    # Keep both ends of a longer phrase within the existing on-disk bound.
    # Previously the entire sample was discarded at about 1.94 seconds.
    if len(scaled) > 128:
        scaled = scaled[np.linspace(0, len(scaled)-1, 128).round().astype(int)]
    return np.rint(120 * scaled).astype(np.int8).tolist()


def analyze(pcm):
    """Use one sample per utterance. Keep the enrollment format unchanged."""
    from .wake_signal import prepare
    clean = prepare(pcm)
    return features(clean), clean != pcm


def accepts(detector, sample, *, filtered=False):
    # Filtered speech must clear the learned distance by an extra margin.
    # Never vote twice for raw and filtered versions of the same word.
    margin = .90 if filtered else 1.
    if detector.score(sample) <= detector.threshold * margin:
        return True
    second = getattr(detector, "device", None)
    return second is not None and second.score(sample) <= second.threshold * margin


def _rescale(sample):
    """Compare equal fractions of a syllable across small speed differences."""
    import numpy as np

    pattern = np.asarray(sample, dtype='f')
    idx = np.linspace(0, len(pattern) - 1, STEPS, dtype='f')
    lo = idx.astype(np.int32)
    hi = np.minimum(lo + 1, len(pattern) - 1)
    sequence = pattern[lo] + (idx - lo)[:, None] * (pattern[hi] - pattern[lo])
    return (sequence / np.maximum(5, np.linalg.norm(sequence, axis=1, keepdims=True))).astype('f')


def _distance(templates, probe):
    """One bounded alignment over a batch of short templates, with a warp penalty."""
    import numpy as np

    costs = (1 - (templates @ probe.T)).clip(0, 2)
    # Keep both ends pinned. A cheap match to part of a longer phrase is unsafe.
    previous = np.full((STEPS + 1, len(templates)), np.inf, dtype='f')
    previous[0] = 0
    current = previous.copy()
    for i in range(1, STEPS + 1):
        current.fill(np.inf)
        for j in range(max(1, i - 4), min(STEPS, i + 4) + 1):
            warp = .07 + np.minimum(previous[j], current[j - 1])
            current[j] = costs[:, i - 1, j - 1] + np.minimum(previous[j - 1], warp)
        previous, current = current, previous
    return previous[-1] / STEPS


def _envelope(sample):
    """Pool adjacent 15 ms frames before aligning a small set of real examples."""
    import numpy as np

    frames = np.asarray(sample, dtype='f')[:, :10]
    radius = min(5, len(frames) // 8)
    window = 2 * radius + 1
    extended = np.pad(frames, ((radius, radius), (0, 0)), mode="edge")
    total = np.vstack((np.zeros((1, frames.shape[1]), dtype='f'), extended.cumsum(axis=0)))
    return _rescale((total[window:] - total[:-window]) / window)


class Detector:
    def __init__(self, examples):
        import numpy as np

        quick = len(examples) == QUICK_REPETITIONS
        if not quick and len(examples) != REPETITIONS:
            raise ValueError("invalid_wake_profile")
        # A short bank must pass with *every* sample held out. Ten-example
        # profiles retain their original features, thresholds and outlier rule.
        minimum = QUICK_REPETITIONS if quick else 8
        self._prepare = _envelope if quick else _rescale
        self.length = float(np.median([len(e) for e in examples]))
        self.templates = np.stack([self._prepare(e) for e in examples])
        if quick and len({t.tobytes() for t in self.templates}) != minimum:
            raise ValueError("inconsistent_wake_samples")
        # Each example has to resemble at least three *other* samples. Discard
        # outliers and reject an inconsistent set rather than widening the gate.
        scores = np.stack([_distance(self.templates, t) for t in self.templates])
        np.fill_diagonal(scores, np.inf)
        neighbours = np.sort(scores, axis=1)[:, :3]
        keep = (neighbours[:, 2] <= .32) & np.asarray([.65 <= len(e)/self.length <= 1.50 for e in examples])
        if keep.sum() < minimum:
            raise ValueError("inconsistent_wake_samples")
        # Two unrelated groups of five can each pass the neighbour check.
        # Require a single connected set before accepting a new wake pattern.
        while keep.sum() >= minimum:
            connected = np.zeros_like(keep)
            connected[np.flatnonzero(keep)[0]] = True
            while True:
                more = keep & ~connected & np.any(scores[connected] <= .32, axis=0)
                if not more.any():
                    break
                connected |= more
            if connected.sum() >= minimum:
                keep = connected
                break
            keep &= ~connected
        else:
            raise ValueError("inconsistent_wake_samples")
        self.templates = self.templates[keep]
        # A high minimum masked final consonant changes in very consistent
        # examples. More varied voices keep their own learned distance limit.
        self.threshold = float(np.clip(np.median(neighbours[keep].mean(axis=1)) * 1.50 + .035, .11, .24))
        if quick and np.any(neighbours.mean(axis=1) > self.threshold):
            raise ValueError("inconsistent_wake_samples")

    def score(self, sample):
        if not sample or not .65 <= len(sample)/self.length <= 1.50:
            return 2.
        best = sorted(_distance(self.templates, self._prepare(sample)))[:3]
        return float(sum(best) / 3) if best[-1] <= .32 else 2.

    device = None
    short_name = False

    def matches(self, pcm):
        sample, filtered = analyze(pcm)
        return accepts(self, sample, filtered=filtered)


def shortlist(pool):
    """Choose five consistent examples for a later, independent listening test."""
    if not QUICK_REPETITIONS <= len(pool) <= 7 or any(not 16 <= len(e) <= 128 for e in pool):
        raise ValueError("inconsistent_wake_samples")
    import numpy as np
    from itertools import combinations
    templates = np.stack([_envelope(e) for e in pool])
    scores = np.stack([_distance(templates, t) for t in templates])
    def spread(ids):
        return float(scores[np.ix_(ids, ids)].sum())

    for ids in sorted(combinations(range(len(pool)), QUICK_REPETITIONS), key=spread):
        selected = [pool[i] for i in ids]
        try:
            model = Detector(selected)
        except ValueError:
            continue
        return selected, model, ids
    raise ValueError("inconsistent_wake_samples")


def training_bank(examples):
    """Retain the original bank where possible. Recover a short profile only
    when additional samples independently support the same smoothed pattern.
    """
    try:
        Detector(examples)
        return examples
    except ValueError:
        if len(examples) != REPETITIONS or min(map(len, examples)) < 16:
            raise

    # Reserve the last three attempts exclusively for validation.
    selected, model, ids = shortlist(examples[:7])
    seen = {t.tobytes() for t in model.templates}
    hits = held_out = 0
    for i, example in enumerate(examples):
        if i in ids:
            continue
        key = _envelope(example).tobytes()
        if key not in seen and model.score(example) <= model.threshold:
            hits += 1
            held_out += i >= 7
        seen.add(key)
    if hits < 3 or held_out < 2:
        raise ValueError("inconsistent_wake_samples")
    return selected
