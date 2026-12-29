"""Exercise the feature extractor and time alignment without a microphone or WAV file."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.wake_pattern import Detector, features

try:
    import numpy as np
except ImportError:
    np = None


def signal(bands, volume=1., length=1.):
    t = np.arange(int(2360 * length)) / 16000
    y = np.concatenate([np.sin(2*np.pi*fr*t)*np.hanning(len(t)) for fr in bands])
    return (12000*y*volume).astype("<i2").tobytes()


A = (300, 410, 460, 370)
B = (1540, 1860, 2210, 2360)


@unittest.skipIf(np is None, "Install the local speech extra for numerical checks")
class Pattern(unittest.TestCase):
    def test_short_profile_requires_five_distinct_consistent_samples(self):
        bank = [features(signal(A, .7, 1 + .015*i)) for i in range(-2,3)]
        model = Detector(bank)
        self.assertTrue(model.matches(signal(A, .25, 1.04)))
        self.assertFalse(model.matches(signal(B)))
        self.assertFalse(model.matches(signal(A + A)))
        for bad in ([bank[0]]*5, bank[:4]+[features(signal(B))]):
            with self.assertRaisesRegex(ValueError, "inconsistent_wake_samples"):
                Detector(bad)
        for size in (4, 6, 7, 8, 9):
            with self.assertRaisesRegex(ValueError, "invalid_wake_profile"):
                Detector((bank*2)[:size])

    def test_amplitude_and_timing_change_preserve_an_ordered_pattern(self):
        bank = [features(signal(A, .8, 1 + .015*i)) for i in range(-5,5)]
        model = Detector(bank)
        self.assertTrue(model.matches(signal(A, .35, 1.1)))
        self.assertFalse(model.matches(signal(B)))
        self.assertFalse(model.matches(signal(A + A)))
        self.assertTrue(all(8 <= len(ex) <= 128 and all(len(row)==16 and
                        all(type(x) is int and -127 <= x <= 127 for x in row) for row in ex) for ex in bank))

    def test_consistent_examples_can_reject_a_near_match_with_a_different_final_sound(self):
        model = Detector([features(signal(A))] * 10)
        other = signal((300, 410, 460, 415))
        self.assertTrue(model.matches(signal(A, .48)))
        self.assertLess(model.score(features(other)), .14)
        self.assertFalse(model.matches(other))

    def test_two_outliers_do_not_become_a_second_trigger(self):
        x, y = features(signal(A)), features(signal(B))
        model = Detector([x]*8 + [y]*2)
        self.assertTrue(model.matches(signal(A)))
        self.assertFalse(model.matches(signal(B)))
        for n in (3,4,5,6,7):
            with self.assertRaisesRegex(ValueError, "inconsistent_wake_samples"):
                Detector([x]*n + [y]*(10-n))
        with self.assertRaisesRegex(ValueError, "invalid_wake_profile"):
            Detector([x]*9)

    def test_long_phrase_keeps_the_whole_sequence_in_the_existing_format(self):
        phrase = A + B + A + B
        bank = [features(signal(phrase, .7, 1 + .014*i)) for i in range(-2,3)]
        self.assertEqual([len(x) for x in bank], [128]*5)
        model = Detector(bank)
        self.assertTrue(model.matches(signal(phrase, .5, 1.04)))
        self.assertFalse(model.matches(signal(B + A + B + A)))
        self.assertFalse(model.matches(signal(A)))
        self.assertIsNone(features(signal(phrase + phrase)))

    def test_constant_noise_does_not_double_the_word_or_authorize_another_sound(self):
        from skydive_pipeline import wake_signal, wake_pattern

        def padded(pattern, length=1., background=False):
            samples = np.frombuffer(signal(pattern, .28, length), "<i2")
            samples = np.pad(samples, (3360, 8160))
            if background:
                hum = 180 * np.sin(np.arange(len(samples)) * 2 * np.pi * 90 / 16000)
                samples = np.rint(samples + hum).astype("<i2")
            return samples.tobytes()

        model = Detector([features(padded(A, 1 + .015*i)) for i in range(-2, 3)])
        clean, noisy = padded(A), padded(A, background=True)
        self.assertGreater(len(features(noisy)), 1.5 * model.length)
        corrected, changed = wake_pattern.analyze(noisy)
        self.assertTrue(changed)
        self.assertEqual(len(corrected), len(features(clean)))
        self.assertEqual(len(wake_signal.prepare(noisy)), len(noisy))
        self.assertTrue(model.matches(noisy))
        for pattern in (B, A + A, (300, 410, 460, 438)):
            self.assertFalse(model.matches(padded(pattern, background=True)))
        for raw in (clean, noisy[:4800], clean[:4800] + noisy[4800:], b"\xff\x7f" * 8000):
            self.assertEqual(wake_signal.prepare(raw), raw)

    def test_steady_floor_does_not_reset_mid_phrase(self):
        from skydive_pipeline import wake_audio, wake_signal
        time = np.arange(16000) / 16000
        hum = np.rint(368 * np.sin(time * 2 * np.pi * 90)).astype("<i2").tobytes()
        high = np.rint(368 * np.sin(time * 2 * np.pi * 1800)).astype("<i2").tobytes()
        self.assertIsNotNone(wake_signal.steady_floor(hum))
        self.assertIsNone(wake_signal.steady_floor(high[:16000] + hum[16000:]))
        self.assertIsNone(wake_signal.steady_floor(bytes(32000)))
        data = high[:16000] + hum * 5 + bytes(32000)
        segment = wake_audio.Segments(verify=True)
        results = [segment.feed(data[i:i+960], fast=False) for i in range(0, len(data)-959, 960)]
        self.assertEqual([x for x in results if x is not None], [b""])

    def test_wake_preroll_uses_time_and_ignores_clicks_over_a_steady_floor(self):
        from skydive_pipeline import wake_audio
        segment = wake_audio.Segments(verify=True)
        for ms in (100, 25, 30, 5, 100, 90, 8):
            segment.feed(bytes(ms * 32), fast=False)
        self.assertEqual(len(segment.pre), 300 * 32)
        fan = np.full(16000, 256, dtype="<i2")
        fan[8000:9600] = 9000
        self.assertFalse(wake_audio.speech_present(fan.tobytes()))
        fan[9600:11200] = 3000
        self.assertTrue(wake_audio.speech_present(fan.tobytes()))

    def test_silence_clipping_bad_frames_and_sustained_hum(self):
        hum = (np.sin(np.arange(16000)/10)*15000).astype("<i2").tobytes()
        for pcm in (bytes(16000), bytes(1201), bytes(4201*32), b"\xff\x7f"*11000, hum):
            self.assertIsNone(features(pcm))
