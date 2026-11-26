import json
import tempfile
import struct
import wave
import unittest
import sys
from unittest.mock import patch
from pathlib import Path
import generate

class LauncherChecks(unittest.TestCase):
    def test_existing_run_directory_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'input.json'; src.write_text(json.dumps({'caption':'Acoustic guitar','duration':30,'lyrics':'[Instrumental]'}))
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

    def test_request_keeps_lyrics_and_equal_legacy_seeds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'input.json';out=root/'run'
            original={'caption':'Acoustic pop','duration':30,'lyrics':'A new day begins','seed':123,'lm_seed':123}
            src.write_text(json.dumps(original))
            data=generate.prepare_run(src,out)
            self.assertEqual(data['lyrics'],original['lyrics'])
            self.assertEqual((data['seed'],data['lm_seed']),(123,123))
            self.assertEqual(data['output_format'],'wav24')
            self.assertEqual(json.loads(src.read_text()),original)
            self.assertEqual(json.loads((out/'request.json').read_text()),data)

    def test_custom_legacy_controls_fail_before_creating_output(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source, output = root / 'input.json', root / 'run'
            for option in ({'lm_seed': 7, 'seed': 9}, {'vae': 'different.gguf'},
                           {'lm_mode': 'format'}, {'peak_clip': 150}, {'latent_shift': 1}):
                with self.subTest(option=option):
                    source.write_text(json.dumps({'caption': 'Piano', 'duration': 12,
                                                  'lyrics': '[Instrumental]', **option}))
                    with self.assertRaises(ValueError):
                        generate.prepare_run(source, output)
                    self.assertFalse(output.exists())

    def test_native_command_preserves_lyrics_including_instrumental_marker(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name, lyrics in [('instrumental', '[Instrumental]'), ('vocal', '[Verse]\nWalking home')]:
                data = json.loads((generate.ROOT / 'requests' / (name + '.json')).read_text())
                data['lyrics'] = lyrics
                path = root / (name + '.json')
                path.write_text(json.dumps(data))
                request = generate.prepare_run(path, root / name)
                cmd = generate.generation_args(request, root / name)
                self.assertEqual(cmd[cmd.index('--lyrics') + 1], lyrics)
                self.assertEqual(cmd[cmd.index('--out-format') + 1], 'pcm24')
                self.assertEqual(cmd[cmd.index('--out') + 1], str(root / name / 'request00.wav'))
                self.assertIn('use_cot_caption=false', cmd)

    def test_unwritten_song_requests_require_lyrics_or_instrumental_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source, output = base / 'input.json', base / 'run'
            for extra in [{}, {'lyrics': ''}]:
                source.write_text(json.dumps({'caption': 'Sing about dawn', 'duration': 30, **extra}))
                with self.assertRaisesRegex(ValueError, 'lyrics'):
                    generate.prepare_run(source, output)
                self.assertFalse(output.exists())

    def test_wrong_device_weight_placement_is_rejected(self):
        buffers = {'ace_step.vae.decoder.weights.buffer_name': ['Vulkan0'],
                   'ace_step.dit.weights.buffer_name': ['CPU']}
        with self.assertRaisesRegex(RuntimeError, 'dit'):
            generate.check_weight_buffers(buffers, 'Vulkan0')

    def test_replays_legacy_audio_code_list_at_its_measured_duration(self):
        data = {'caption': 'Short riff', 'lyrics': '[Instrumental]', 'duration': 30,
                'seed': 42, 'audio_codes': '1,23,42'}
        cmd = generate.generation_args(data, Path('/tmp/test-track'))
        self.assertIn('audio_codes=<|audio_code_1|><|audio_code_23|><|audio_code_42|>', cmd)
        self.assertEqual(cmd[cmd.index('--duration-seconds') + 1], '0.6')

    def test_complete_run_keeps_observed_duration_and_native_settings(self):
        import audio_runtime
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / 'run'
            fake = root / 'native.py'
            fake.write_text(
                "import sys,wave\n"
                "args=sys.argv[1:]\n"
                "assert args[args.index('--lyrics')+1]=='[Instrumental]'\n"
                "with wave.open(args[args.index('--out')+1], 'wb') as f:\n"
                " f.setnchannels(2);f.setsampwidth(3);f.setframerate(48000)\n"
                " f.writeframes(bytes([1,2,3])*2*48000*10)\n"
                "print('[TRACE ts=example] ace_step.pre_dit.raw_target_latent_frames 250')\n"
                "print('[TIMING ts=example] ace_step.session.planner_generate_ms 250')\n"
                "for section in ['vae.decoder','dit','text_encoder']:\n"
                " print(f'[TIMING ts=example] ace_step.{section}.weights.buffer_name Vulkan1')\n"
            )
            source = root / 'request.json'
            source.write_text(json.dumps({'duration': 10.7, 'caption': 'Steady drums', 'lyrics': '[Instrumental]'}))
            gpu = {'backend': 'vulkan', 'index': 1, 'description': 'Hardware GPU', 'pci_bus_id': None}
            with patch.object(audio_runtime, 'command', return_value=[sys.executable, str(fake)]), \
                    patch.object(audio_runtime, 'provenance', return_value={'engine_release': 'test'}), \
                    patch.object(audio_runtime, 'devices', return_value={'devices': [gpu]}):
                self.assertEqual(generate.main([str(source), str(out), '--device', 'Vulkan1']), 0)
            run = json.loads((out / 'run.json').read_text())
            self.assertEqual(run['status'], 'passed')
            self.assertEqual(run['audio']['seconds'], 10)
            self.assertEqual(run['audio']['requested_seconds'], 10.7)
            self.assertEqual(run['native']['timings_ms']['ace_step.session.planner_generate_ms'], 250)
            self.assertEqual(run['gpu']['index'], 1)
            self.assertEqual(json.loads((out/'request0.json').read_text())['lyrics'], '[Instrumental]')

    def test_device_index_and_legacy_alias(self):
        for value in ['2', 'Vulkan2', 'ROCm2']:
            self.assertEqual(generate.device_index(value), 2)
        with self.assertRaises(ValueError):
            generate.device_index('cpu')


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
