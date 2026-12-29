"""Generated engineering signals only. No device, models or voice source."""
import math
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.audio_meter import AudioMeter
from skydive_pipeline.media_audio import AudioBlock,Mixer
from skydive_pipeline.speech_cache import Reply


def signal(rate,frequency,level=12000):
    return struct.pack("<%dh"%(rate//50),*(round(level*math.sin(2*math.pi*i*frequency/rate))
                                           for i in range(rate//50)))


class LevelTests(unittest.TestCase):
    def test_six_frequency_bands(self):
        for rate in (8000,16000,22050,48000):
            for index,hz in enumerate((120,250,500,1100,2000,3200)):
                meter=AudioMeter(rate)
                row=meter.push(AudioBlock(0,rate,signal(rate,hz)))
                self.assertEqual(row.bands.index(max(row.bands)),index,(rate,hz,row.bands))
                self.assertTrue(-13<row.rms_db<-10)
                self.assertFalse(row.active)

    def test_activity_attack_release_clipping_and_discontinuity(self):
        rate=16000
        meter=AudioMeter(rate)
        data=signal(rate,500)
        rows=[meter.push(AudioBlock(i*320,rate,data)) for i in range(5)]
        self.assertEqual([x.active for x in rows],[False,False,True,True,True])
        self.assertLess(rows[0].intensity,rows[4].intensity)
        self.assertTrue(meter.push(AudioBlock(1600,rate,b"\x00\x80"*320)).clipped)
        idle=[meter.push(AudioBlock(i*320,rate,bytes(640))) for i in range(6,42)]
        self.assertFalse(idle[-1].active)
        self.assertLess(idle[-1].intensity,.025)
        with self.assertRaisesRegex(ValueError,"repeated"):
            meter.push(AudioBlock(320,rate,data))
        self.assertFalse(meter.push(AudioBlock(50000,rate,data)).active)
        meter.clear()
        self.assertIsNone(meter.last)

    def test_mixer_identical_with_and_without_meter(self):
        rate=48000
        original=signal(rate,500)*4
        args=dict(rate=rate,levels={"system":1.})
        outputs=[]
        for enabled in (False,True):
            mixer=Mixer(**args,meter=enabled)
            outputs.append(b"".join(row.data for row in mixer.push("system",0,original)))
            if enabled:
                self.assertTrue(mixer.meter.last.active)
                mixer.close()
                self.assertIsNone(mixer.meter.last)
            else:
                self.assertIsNone(mixer.meter)
        self.assertEqual(outputs,[original,original])

    def test_reply_padding_and_invalid_rates(self):
        data=signal(22050,500)+b"\0\0"
        reply=Reply(data,22050)
        self.assertEqual([row.sample for row in reply.levels()],[0,441])
        self.assertEqual(reply.pcm,data)
        for rate in (0,-1,96_000,True):
            with self.assertRaises(ValueError):
                AudioMeter(rate)
        with self.assertRaises(ValueError):
            AudioMeter(16000,on_db=6,off_db=6)
        with self.assertRaises(ValueError):
            list(Reply(b"1").levels())


if __name__=="__main__":
    unittest.main()
