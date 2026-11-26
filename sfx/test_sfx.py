import contextlib
import io
import tempfile
import unittest
from pathlib import Path
import json
import sys
from unittest.mock import patch
import sfx
import numpy as np
import soundfile as sf

class CliValidationTests(unittest.TestCase):
    def rejected(self, *args):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                sfx.parse_args(['generate', *args])
        self.assertEqual(caught.exception.code, 2)

    def test_invalid_durations_are_rejected(self):
        for duration in ['0', '-1', '47.1', 'nan', 'inf', '0.000001']:
            with self.subTest(duration=duration):
                self.rejected('A door opening', '--seconds', duration)

    def test_blank_prompt_and_invalid_steps_or_seed_are_rejected(self):
        self.rejected('  ')
        self.rejected('A door opening', '--steps', '0')
        self.rejected('A door opening', '--seed', '-1')

    def test_existing_audio_and_metadata_are_protected(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/'sound.wav'
            for p in [out, out.with_suffix('.json')]:
                p.write_text('preserve me')
                self.rejected('A door opening', '--output', str(out))
                self.assertEqual(p.read_text(), 'preserve me')
                p.unlink()

    def test_fractional_duration_matches_pipeline_frame_count(self):
        self.assertEqual(sfx.frame_count(0.1234, 44100), 5441)
        self.assertEqual(sfx.frame_count(5, 44100), 220500)

    def test_normal_arguments_and_offline_mode(self):
        args=sfx.parse_args(['generate','A door opening','--offline','--seconds','5'])
        self.assertTrue(args.offline)
        self.assertEqual(args.seconds,5)
        self.assertEqual(args.seed,42)

    def test_legacy_cpu_offload_is_rejected(self):
        self.rejected('A click', '--cpu-offload')


class NativeOutputTests(unittest.TestCase):
    def test_float_render_is_trimmed_and_published_with_verified_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            out = root / 'knock.wav'
            fake_cli = root / 'native.py'
            fake_cli.write_text("""
import os
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
args = sys.argv[1:]
def option(name):
    return args[args.index(name) + 1]
assert option('--out-format') == 'float32'
assert option('--backend') == 'vulkan'
assert 'sampler_mode=dpmpp-3m-sde' in args
assert option('--text') == 'knock, rattle'
assert not any(a.startswith('negative_prompt=') for a in args)
assert os.read(int(option('--fixture-fd')), 1) == b'X'
audio = np.zeros((100, 2), dtype=np.float32)
audio[4:9, 1] = 1.0
sf.write(option('--out'), audio, 44100, subtype='FLOAT')
Path(option('--log-file')).write_text(''.join(
    '[TIMING ts=0] stable_audio.foundation.' + part + '.weights.buffer_name Vulkan0\\n'
    for part in ('t5_base', 'rf_dit', 'oobleck')) + '[TIMING ts=0] session.wall_ms 12.5\\n')
""")
            fixture = [sys.executable, str(fake_cli), '--backend', 'vulkan', '--device', '0', '--model', 'example']
            provenance = {'engine_release':'v0.9.6', 'model_repo':'stabilityai/stable-audio-open-1.0',
                          'model_revision':'fixture-revision', 'model_sha256':{'model.safetensors':'fixture'}}
            devices = {'devices':[{'backend':'vulkan', 'index':0, 'name':'Vulkan0', 'type':'gpu',
                                   'description':'Fixture Radeon'}]}
            args = sfx.parse_args(['generate', 'knock| rattle', '--negative-prompt', '', '--seconds', '0.001', '--trim-silence',
                                   '--trim-padding-ms', '0', '--output', str(out)])
            with tempfile.TemporaryFile() as descriptor:
                descriptor.write(b'X')
                descriptor.seek(0)
                fixture.extend(['--fixture-fd', str(descriptor.fileno())])
                with patch.object(sfx.audio_runtime, 'command', return_value=fixture), \
                     patch.object(sfx.audio_runtime, 'provenance', return_value=provenance), \
                     patch.object(sfx.audio_runtime, 'devices', return_value=devices), \
                     patch.object(sfx.audio_runtime, 'lock_fds', return_value=(descriptor.fileno(),)), \
                     contextlib.redirect_stdout(io.StringIO()):
                    sfx.generate(args)
            metadata = json.loads(out.with_suffix('.json').read_text())
            self.assertEqual(metadata['generated_frames'], 44)
            self.assertEqual(metadata['prompt'], 'knock| rattle')
            self.assertEqual(metadata['frames'], 5)
            self.assertEqual(metadata['model_revision'], 'fixture-revision')
            self.assertTrue(metadata['offline'])
            self.assertEqual(metadata['backend'], 'vulkan')
            self.assertEqual(metadata['sampler'], 'dpmpp-3m-sde')
            self.assertEqual(metadata['output_sha256'], sfx.audio_runtime.digest(out))
            self.assertEqual(sf.info(out).subtype, 'PCM_24')
            samples, rate = sf.read(out)
            self.assertEqual((samples.shape, rate), ((5, 2), 44100))
            np.testing.assert_allclose(samples[:, 1], 0.98, atol=2e-7)

class SilenceTrimTests(unittest.TestCase):
    def test_trim_keeps_both_channel_activity_padding_and_internal_pause(self):
        audio=np.zeros((1000,2),dtype=np.float32)
        audio[200:800,1]=.2
        audio[450:550]=0
        original=audio.copy()
        output,meta=sfx.prepare_audio(audio,1000,trim=True,threshold_dbfs=-60,padding_ms=10)
        np.testing.assert_array_equal(output,original[190:810])
        np.testing.assert_array_equal(output[260:360],np.zeros((100,2)))
        np.testing.assert_array_equal(audio,original)
        self.assertEqual(meta['generated_frames'],1000)
        self.assertEqual(meta['frames'],620)
        self.assertEqual(meta['output_seconds'],.62)
        trim=meta['trim_silence']
        self.assertEqual((trim['kept_start_frame'],trim['kept_end_frame_exclusive']),(190,810))
        self.assertEqual((trim['removed_leading_frames'],trim['removed_trailing_frames']),(190,190))

    def test_default_mode_keeps_the_requested_clip(self):
        audio=np.zeros((1000,2),dtype=np.float32);audio[200:800]=.2
        output,meta=sfx.prepare_audio(audio,1000)
        np.testing.assert_array_equal(output,audio)
        self.assertEqual(meta['frames'],1000)
        self.assertFalse(meta['trim_silence']['enabled'])

    def test_threshold_is_absolute_and_applies_after_output_attenuation(self):
        audio=np.zeros((1000,2),dtype=np.float32)
        audio[100:900]=.008
        audio[400:600]=2
        output,meta=sfx.prepare_audio(audio,1000,trim=True,threshold_dbfs=-46,padding_ms=0)
        self.assertEqual(meta['trim_silence']['kept_start_frame'],400)
        self.assertEqual(meta['frames'],200)
        self.assertAlmostEqual(float(np.max(output)),.98,places=6)

    def test_single_stereo_transient_is_not_cancelled_or_discarded(self):
        audio=np.zeros((1000,2),dtype=np.float32);audio[400]=[.2,-.2]
        output,meta=sfx.prepare_audio(audio,1000,trim=True,padding_ms=0)
        self.assertEqual(output.shape,(1,2))
        np.testing.assert_array_equal(output[0],audio[400])
        self.assertEqual(meta['trim_silence']['kept_end_frame_exclusive'],401)

    def test_padding_clamps_to_clip_boundaries(self):
        audio=np.array([[0,0],[.2,-.2],[0,0]],dtype=np.float32)
        output,meta=sfx.prepare_audio(audio,1000,trim=True,padding_ms=100)
        np.testing.assert_array_equal(output,audio)
        self.assertEqual(meta['frames'],3)

    def test_all_quiet_and_nonfinite_results_are_rejected(self):
        for audio in [np.zeros((1000,2),dtype=np.float32),np.full((1000,2),.0001,dtype=np.float32),np.full((1000,2),np.nan,dtype=np.float32)]:
            with self.subTest(value=audio[0,0]):
                with self.assertRaises((RuntimeError,ValueError)):
                    sfx.prepare_audio(audio,1000,trim=True)

    def test_cli_trim_controls_and_invalid_values(self):
        args=sfx.parse_args(['generate','A click','--trim-silence','--trim-threshold-db','-45','--trim-padding-ms','10'])
        self.assertTrue(args.trim_silence)
        self.assertEqual(args.trim_threshold_db,-45)
        self.assertEqual(args.trim_padding_ms,10)
        for option,value in [('--trim-threshold-db','nan'),('--trim-threshold-db','0'),('--trim-threshold-db','-121'),('--trim-padding-ms','-1'),('--trim-padding-ms','inf')]:
            with self.subTest(option=option,value=value):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        sfx.parse_args(['generate','A click',option,value])
                self.assertEqual(caught.exception.code,2)

if __name__=='__main__':
    unittest.main()
