import io
import tempfile
import struct
import unittest
from pathlib import Path
import numpy as np
import soundfile as sf
import make_loop


def rhythm(seconds=28, sr=22050):
    t=np.arange(round(seconds*sr))/sr
    mono=.04*np.sin(2*np.pi*146.832*t)+.025*np.sin(2*np.pi*220*t)
    rng=np.random.default_rng(7)
    for beat in np.arange(.25,seconds-.1,.5):
        start=round(beat*sr);n=min(round(.09*sr),len(mono)-start)
        x=np.arange(n)/sr
        mono[start:start+n]+=.4*np.exp(-x*55)*(np.sin(2*np.pi*65*x)+.4*rng.normal(size=n))
    return np.column_stack([mono,mono*.95])


class CrossfadeChecks(unittest.TestCase):
    def test_wrap_preserves_period_and_follows_real_postroll(self):
        rng=np.random.default_rng(1);audio=rng.uniform(-.5,.5,(3000,2))
        loop=make_loop.crossfade_region(audio,500,2500,100)
        self.assertEqual(loop.shape,(2000,2))
        np.testing.assert_array_equal(loop[0],audio[2500])
        np.testing.assert_array_equal(loop[-1],audio[2499])
        np.testing.assert_array_equal(loop[99],audio[599])
        np.testing.assert_array_equal(loop[100:],audio[600:2500])
        self.assertLessEqual(np.max(np.abs(loop)),np.max(np.abs(audio)))

    def test_invalid_bounds_and_nonfinite_samples_are_rejected(self):
        audio=np.zeros((1000,2))
        for bounds in [(0,1000,20),(100,200,200),(-1,500,20)]:
            with self.assertRaises(ValueError):make_loop.crossfade_region(audio,*bounds)
        audio[500,0]=np.nan
        with self.assertRaises(ValueError):make_loop.crossfade_region(audio,100,700,20)


class LoopExportChecks(unittest.TestCase):
    def test_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source.wav';out=root/'out';out.mkdir()
            sf.write(source,rhythm(),22050,subtype='PCM_24')
            (out/'loop.wav').write_bytes(b'preserve')
            with self.assertRaises(FileExistsError):make_loop.export_loop(source,out,bars=8,bpm=120)
            self.assertEqual((out/'loop.wav').read_bytes(),b'preserve')

    def test_known_rhythm_and_preview_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source.wav';out=root/'out';out.mkdir()
            sf.write(source,rhythm(),22050,subtype='PCM_24')
            report=make_loop.export_loop(source,out,bars=8,bpm=120)
            loop,sr=sf.read(out/'loop.wav',always_2d=True)
            preview,pr=sf.read(out/'preview.wav',always_2d=True)
            self.assertEqual(sr,22050);self.assertEqual(pr,sr)
            self.assertEqual(report['beat_intervals'],32)
            self.assertAlmostEqual(len(loop)/sr,16,delta=.12)
            self.assertAlmostEqual(report['effective_loop_bpm'],120,delta=1.5)
            np.testing.assert_array_equal(preview,np.tile(loop,(3,1)))
            self.assertLess(np.max(np.abs(loop)),1)
            self.assertTrue((out/'loop.json').is_file())

    def test_truncated_source_header_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'truncated.wav';out=root/'out';out.mkdir()
            sf.write(source,rhythm(),22050,subtype='PCM_24')
            data=bytearray(source.read_bytes());position=data.index(b'data')+4
            size=struct.unpack_from('<I',data,position)[0]
            struct.pack_into('<I',data,position,size*2)
            struct.pack_into('<I',data,4,len(data)-8+size)
            source.write_bytes(data)
            with self.assertRaises(ValueError):make_loop.export_loop(source,out,bars=8,bpm=120)
            self.assertFalse((out/'loop.wav').exists())

    def test_beatless_audio_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'silence.wav';out=root/'out';out.mkdir()
            sf.write(source,np.zeros((48000*24,2)),48000,subtype='PCM_24')
            with self.assertRaises(ValueError):make_loop.export_loop(source,out,bars=8,bpm=120)
            self.assertFalse((out/'loop.wav').exists())


if __name__=='__main__':unittest.main()
