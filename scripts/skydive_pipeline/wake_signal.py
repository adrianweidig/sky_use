"""Attenuate stationary background sound in a complete 16 kHz wake candidate.

Only use the quiet context already collected around the word. No saved noise
profile, voice-specific parameters, added gain, time cuts or input devices.
"""
from __future__ import annotations


def steady_floor(first_second: bytes) -> float | None:
    """Catch only a low, uninterrupted noise floor from the very first frame."""
    if len(first_second) != 32000:
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    frames = np.frombuffer(first_second, "<i2").astype("f").reshape(20, 800) / 32768
    power = (frames ** 2).mean(axis=1)
    if (power.min() < 10**(-45/10) or power.max() > 10**(-35/10)
            or power.max() > 2 * power.min()):
        return None
    # Compare four successive quarter seconds. Modulated speech and a
    # changing sound spectrum must not make us discard an utterance prefix.
    energy = np.abs(np.fft.rfft(frames * np.hanning(800))) ** 2
    bands = energy[:, :-1].reshape(4, 5, 16, -1).sum(axis=(1, 3))
    bands /= np.maximum(np.linalg.norm(bands, axis=1, keepdims=True), 1e-12)
    if np.min(bands @ bands.T) < .94:
        return None
    return float(10 * np.log10(power.mean()))


def prepare(pcm: bytes) -> bytes:
    """Return original bytes when the edges cannot support one noise estimate."""
    if len(pcm) % 2 or not 12800 <= len(pcm) <= 128000:
        return pcm
    try:
        import numpy as np
    except ImportError:
        # CLI-only installs can still use a standalone speech recognizer.
        return pcm

    samples = np.frombuffer(pcm, "<i2").astype("f") / 32768
    if np.mean(np.abs(samples) > .998) > .005:
        return pcm
    # 30 ms windows, 50% overlap. Require quiet and stable leading AND
    # trailing context. A syllable or handling noise at either end opts out.
    hop = 240
    padded = np.pad(samples, (hop, hop + (-len(samples)) % hop))
    frames = np.lib.stride_tricks.sliding_window_view(padded, 2 * hop)[::hop]
    power = (frames ** 2).mean(axis=1)
    edges = np.r_[1:6, -7:-2]
    levels = power[edges]
    floor = float(levels.mean())
    if (not 4e-7 <= floor <= 3.2e-4 or levels.min() < floor * .5
            or levels.max() > floor * 2 or power.max() < floor * 32):
        return pcm

    # A periodic Hann window sums to one across adjacent frames.
    window = np.hanning(2 * hop + 1)[:-1].astype("f")
    spectra = np.fft.rfft(frames * window)
    energy = np.abs(spectra) ** 2
    # Similar loudness alone is insufficient. Check the distribution of
    # energy in 16 frequency bands before trusting both noise margins.
    bands = energy[edges, :-1].reshape(10, 16, -1).sum(axis=2)
    start, end = bands[:5].mean(axis=0), bands[5:].mean(axis=0)
    if np.dot(start, end) < .85 * np.linalg.norm(start) * np.linalg.norm(end):
        return pcm
    # A local energy estimate avoids reacting to isolated spectral peaks.
    smooth = np.pad(energy, ((0, 0), (1, 1)), mode="edge")
    smooth = (smooth[:, :-2] + smooth[:, 1:-1] + smooth[:, 2:]) / 3
    noise = smooth[edges].mean(axis=0)
    gain = np.clip(1 - 2.5 * noise / np.maximum(smooth, 1e-12), .08, 1)
    clean = np.fft.irfft(spectra * gain)
    wave = (clean[1:, :hop] + clean[:-1, hop:]).reshape(-1)[:len(samples)]
    if np.max(np.abs(wave)) >= .999:
        return pcm
    return np.rint(wave * 32768).astype("<i2").tobytes()
