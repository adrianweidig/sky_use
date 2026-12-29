"""Synthetic RGB fragments and PCM buffers. No network, window or audio device."""
from dataclasses import replace
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.encoded_video import VideoPacket, VideoOptions
from skydive_pipeline.media_audio import Mixer, OpusClip
from skydive_pipeline.media_packets import Packetizer, unpack_opus, unpack_video
from skydive_pipeline.speech_cache import Reply

_START=b"\0\0\0\1"


def picture(codec):
    data=(_START+b"\x40\x01\x08"+_START+b"\x26\x01" if codec=="hevc" else
          _START+b"\x67\x44\x11"+_START+b"\x65")
    return VideoPacket(8,3,(640,360),0,1.4,codec,"d3d",True,1_000_000,None,data+b"\x55"*4100)


class VideoTests(unittest.TestCase):
    def test_fragment_marker_clock_rollover_and_roundtrip(self):
        for codec in ("h264","hevc","h264_baseline"):
            tx=Packetizer(codec,96,ssrc=16,sequence=65534,origin=0xffffffff,mtu=350)
            frame=picture(codec)
            result=tx.video(frame)
            self.assertEqual(unpack_video(result,ssrc=16,payload_type=96),frame.data)
            self.assertTrue(all(len(p)<=350 for p in result.packets))
            self.assertEqual(struct.unpack_from("!H",result.packets[2],2)[0],0)
            self.assertEqual(len([p for p in result.packets if p[1]&128]),1)
            self.assertEqual(tx.video(replace(frame,frame=9,pts_100ns=333333)).timestamp,2999)
            with self.assertRaises(ValueError):
                tx.video(replace(frame,generation=11,frame=10,pts_100ns=666667))

    def test_gaps_unknown_sender_and_truncated_fragments(self):
        for codec in ("h264","hevc"):
            tx=Packetizer(codec,97,ssrc=19)
            result=tx.video(picture(codec))
            packets=result.packets
            for bad in (packets[:2]+packets[3:],packets[2:],packets[:-1],packets+(packets[2],),
                        (b"bad",)+packets[1:]):
                with self.assertRaises(ValueError):
                    unpack_video(replace(result,packets=bad),ssrc=19,payload_type=97)
            with self.assertRaises(ValueError):
                unpack_video(result,ssrc=21,payload_type=97)

    def test_feedback_and_no_partial_commit(self):
        tx=Packetizer("h264",116,ssrc=16,sequence=9)
        frame=picture("h264")
        with self.assertRaises(ValueError):
            tx.video(replace(frame,data=frame.data+_START))
        self.assertEqual((tx.sequence,tx.sent),(9,0))
        tx.video(frame)
        server=SimpleNamespace(generation=8,options=VideoOptions(),request_keyframe=Mock())
        with self.assertRaises(ValueError):
            tx.feedback(struct.pack("!BBHII",0x81,206,2,310,17),server)
        server.request_keyframe.assert_not_called()
        tx.feedback(struct.pack("!BBHII",0x81,206,2,310,16),server)
        server.request_keyframe.assert_called_once_with()


class AudioTests(unittest.TestCase):
    def test_audio_rollovers_lacing_and_loss(self):
        from dataclasses import replace
        # Structural 20 ms frames, including a 255-byte lace boundary.
        packets=tuple(b"\xf8"+bytes(n-1) for n in (255,510,1275))
        audio=OpusClip.from_packets(packets,pre_skip=160,samples_48k=2550,serial=23)
        sender=Packetizer("opus",111,ssrc=23,sequence=65535,origin=0xffffff00,mtu=1500)
        batch=sender.opus(audio)
        def receive(b):
            return unpack_opus(b,ssrc=23,payload_type=111,pre_skip=160,samples_48k=2550)
        self.assertEqual(OpusClip.from_ogg(receive(batch).ogg),audio)
        a,b,c=batch.packets
        for bad in ((a,c),(a,b),(b,c),(b,a,c),(a,b,b,c),(a,b,c,c)):
            with self.assertRaises(ValueError):
                receive(replace(batch,packets=bad))
        for idx in (0,1,2,4,8,12):
            damaged=bytearray(b)
            damaged[idx]^=1
            with self.assertRaises(ValueError):
                receive(replace(batch,packets=(a,bytes(damaged),c)))
        broken=bytearray(audio.ogg)
        broken[-1]^=1
        with self.assertRaisesRegex(ValueError,"checksum"):
            OpusClip.from_ogg(bytes(broken))
        for skip,end in ((-1,2400),(0,1920),(160,2881),(True,2500)):
            with self.assertRaises(ValueError):
                unpack_opus(batch,ssrc=23,payload_type=111,pre_skip=skip,samples_48k=end)

    def test_alignment_reordering_source_policy_and_clipping(self):
        mixer=Mixer(rate=16000,levels={"system":1,"microphone":.5})
        pcm=struct.pack("<h",30000)*320
        self.assertFalse(mixer.push("system",320,pcm))
        self.assertFalse(mixer.push("microphone",0,pcm))
        with self.assertRaises(ValueError):
            mixer.push("microphone",0,pcm)
        first,=mixer.push("system",0,pcm)
        self.assertEqual(first.data,struct.pack("<h",32767)*320)
        self.assertEqual(mixer.clipped,320)
        self.assertFalse(mixer.push("system",0,pcm))
        self.assertEqual(mixer.dropped,1)
        final,=mixer.finish()
        self.assertEqual(final.sample,320)
        self.assertEqual(final.data,pcm)
        self.assertEqual(mixer.missing,1)
        self.assertFalse(mixer.pending)
        limited=Mixer(rate=16000,levels={"microphone":1})
        with self.assertRaises(ValueError):
            limited.push("system",0,pcm)
        with self.assertRaises(ValueError):
            limited.push("microphone",160000,pcm)

    def test_no_carry_over_after_close(self):
        mixer=Mixer(rate=48000,levels={"system":1,"microphone":1},reorder=1)
        blocks=mixer.push("system",960,bytes(1920))
        self.assertEqual(len(blocks),1)
        self.assertEqual(blocks[0].data,bytes(1920))
        mixer.close()
        self.assertFalse(mixer.pending)
        with self.assertRaises(ValueError):
            mixer.push("microphone",960,bytes(1920))

    @unittest.skipUnless(shutil.which("ffmpeg"),"optional locally installed FFmpeg")
    def test_actual_opus_clip_and_independent_decode(self):
        ffmpeg=shutil.which("ffmpeg")
        # Aperiodic bounded test values only. Nothing is played or written to disk.
        pcm=b"".join(struct.pack("<h",((i*i*73+i*19)%12001)-6000) for i in range(22050))
        clip=Reply(pcm).opus(ffmpeg=ffmpeg)
        self.assertEqual(clip.samples_48k,48000)
        self.assertNotIn("OggS",repr(clip))
        decoded=subprocess.run([ffmpeg,"-nostdin","-hide_banner","-loglevel","error",
                                "-protocol_whitelist","pipe","-f","ogg","-i","pipe:0","-ar","48000",
                                "-ac","1","-f","s16le","pipe:1"],input=clip.ogg,stdout=subprocess.PIPE,
                               check=True,timeout=10).stdout
        self.assertEqual(len(decoded),96000)
        self.assertTrue(any(decoded))
        tx=Packetizer("opus",111,ssrc=17,origin=2)
        batch=tx.opus(clip)
        self.assertEqual([p[12:] for p in batch.packets],list(clip.packets))
        self.assertEqual(struct.unpack_from("!I",batch.packets[1],4)[0],962)
        rx=unpack_opus(batch,ssrc=17,payload_type=111,pre_skip=clip.pre_skip,samples_48k=clip.samples_48k)
        self.assertEqual(rx.packets,clip.packets)
        result=subprocess.run([ffmpeg,"-nostdin","-hide_banner","-loglevel","error",
                               "-protocol_whitelist","pipe","-f","ogg","-i","pipe:0","-ar","48000",
                               "-ac","1","-f","s16le","pipe:1"],input=rx.ogg,stdout=subprocess.PIPE,
                              check=True,timeout=10).stdout
        self.assertEqual(result,decoded)
        with self.assertRaises(ValueError):
            tx.opus(clip)
        for data in (b"",clip.ogg[:-1],clip.ogg+b"A",clip.ogg[:50]):
            with self.assertRaises(ValueError):
                OpusClip.from_ogg(data)


if __name__=="__main__":
    unittest.main()
