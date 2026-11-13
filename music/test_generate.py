import json
import tempfile
import struct
import wave
import unittest
from pathlib import Path
import generate

class LauncherChecks(unittest.TestCase):
    def test_existing_run_directory_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'input.json'; src.write_text(json.dumps({'caption':'Acoustic guitar','duration':30}))
            out=root/'existing';out.mkdir();marker=out/'keep';marker.write_text('preserve')
            with self.assertRaises(FileExistsError): generate.prepare_run(src,out)
            self.assertEqual(marker.read_text(),'preserve')

    def test_invalid_requests_do_not_create_output_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'input.json';out=root/'run'
            for data in [{'caption':'','duration':30},{'caption':'Piano','duration':float('nan')},{'caption':'Piano','duration':0},{'caption':'Piano','duration':601},{'caption':'Piano','duration':30,'lm_batch_size':2}]:
                src.write_text(json.dumps(data))
                with self.assertRaises(ValueError):generate.prepare_run(src,out)
                self.assertFalse(out.exists())

    def test_request_keeps_lyrics_and_records_both_seeds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'input.json';out=root/'run'
            original={'caption':'Acoustic pop','duration':30,'lyrics':'A new day begins','seed':123,'lm_seed':456}
            src.write_text(json.dumps(original))
            data=generate.prepare_run(src,out)
            self.assertEqual(data['lyrics'],original['lyrics'])
            self.assertEqual((data['seed'],data['lm_seed']),(123,456))
            self.assertEqual(data['output_format'],'wav24')
            self.assertEqual(json.loads(src.read_text()),original)
            self.assertEqual(json.loads((out/'request.json').read_text()),data)

class LoopOptionChecks(unittest.TestCase):
    def test_invalid_loop_requests_fail_before_output_creation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'input.json';out=root/'run'
            base={'caption':'Fantasy exploration','duration':48,'lyrics':'[Instrumental]','bpm':120,'timesignature':'4'}
            cases=[({},0,100),({},8,float('nan')),({'duration':10},8,100),({'bpm':0},8,100),({'lyrics':'A song'},8,100),({'timesignature':'6'},8,100)]
            for updates,bars,fade in cases:
                src.write_text(json.dumps({**base,**updates}))
                with self.assertRaises(ValueError):generate.prepare_run(src,out,loop_bars=bars,crossfade_ms=fade)
                self.assertFalse(out.exists())

class AudioChecks(unittest.TestCase):
    def test_truncated_declared_audio_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'truncated.wav'
            with wave.open(str(p),'wb') as f:
                f.setnchannels(2);f.setsampwidth(3);f.setframerate(48000)
                f.writeframes((100000).to_bytes(3,'little',signed=True)*2)
            data=bytearray(p.read_bytes())
            struct.pack_into('<I',data,4,36+30*48000*6)
            struct.pack_into('<I',data,40,30*48000*6)
            p.write_bytes(data)
            with self.assertRaises(RuntimeError):generate.validate_wav(p,30)

    def test_audio_code_count_determines_rendered_duration(self):
        request={'duration':40,'audio_codes':','.join(['123']*198)}
        self.assertEqual(generate.expected_audio_seconds(request),39.6)
        self.assertEqual(generate.expected_audio_seconds({'duration':30}),30)

if __name__=='__main__':unittest.main()
