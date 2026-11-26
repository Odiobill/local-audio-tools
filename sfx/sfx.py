#!/usr/bin/env python3
"""Generate Stable Audio Open sound effects with the shared audio.cpp Vulkan runtime."""
import argparse
import importlib.metadata
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import audio_runtime

RATE = 44100
SAMPLER = 'dpmpp-3m-sde'


def frame_count(seconds, sample_rate):
    """Preserve the CLI's sample-boundary convention for fractional durations."""
    return int(seconds * sample_rate)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Generate sound effects locally on a Vulkan GPU.')
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('doctor', help='Run a short local Vulkan inference check.')
    check.add_argument('--device', type=int, default=0, help='Vulkan device index (default 0).')
    gen = commands.add_parser('generate', help='Generate a stereo WAV and metadata JSON.')
    gen.add_argument('prompt')
    gen.add_argument('--negative-prompt', default='Low quality, distortion, music, speech')
    gen.add_argument('--seconds', type=float, default=5.0)
    gen.add_argument('--seed', type=int, default=42)
    gen.add_argument('--steps', type=int, default=100)
    gen.add_argument('--guidance', type=float, default=7.0)
    gen.add_argument('--output', type=Path, default=Path('outputs/sound.wav'))
    gen.add_argument('--device', type=int, default=0, help='Vulkan device index (default 0).')
    gen.add_argument('--offline', action='store_true', help='Accepted for compatibility. Inference always uses installed files.')
    gen.add_argument('--revision', help='Require this exact installed model revision.')
    gen.add_argument('--cpu-offload', action='store_true', help=argparse.SUPPRESS)
    gen.add_argument('--trim-silence', action='store_true', help='Remove only leading/trailing audio below the silence threshold.')
    gen.add_argument('--trim-threshold-db', type=float, default=-60.0, help='Absolute silence threshold in dBFS, -120 to below 0 (default: -60).')
    gen.add_argument('--trim-padding-ms', type=float, default=20.0, help='Padding to retain around detected sound, in milliseconds (default: 20).')
    args = parser.parse_args(argv)
    if args.device < 0:
        parser.error('--device must be a nonnegative Vulkan device index')
    if args.command == 'generate':
        if args.cpu_offload:
            parser.error('--cpu-offload was a Diffusers option. audio.cpp uses the selected Vulkan device.')
        if not args.prompt.strip():
            parser.error('prompt must not be blank')
        if not math.isfinite(args.seconds) or not 0 < args.seconds <= 47:
            parser.error('--seconds must be greater than 0 and at most 47')
        if frame_count(args.seconds, 44100) < 1:
            parser.error('--seconds must span at least one sample at 44100 Hz')
        if args.steps < 1:
            parser.error('--steps must be positive')
        if not 0 <= args.seed < 2**63:
            parser.error('--seed must be between 0 and 2**63 - 1')
        if not math.isfinite(args.guidance) or args.guidance < 1:
            parser.error('--guidance must be finite and at least 1')
        try:
            validate_trim_options(args.trim_threshold_db, args.trim_padding_ms)
        except ValueError as error:
            parser.error(str(error))
        if args.output.suffix.lower() != '.wav':
            parser.error('--output must end in .wav')
        for path in (args.output, args.output.with_suffix('.json')):
            if os.path.lexists(path):
                parser.error(f'refusing to overwrite {path}; choose a new output filename')
    return args


def validate_trim_options(threshold_dbfs, padding_ms):
    if not math.isfinite(threshold_dbfs) or not -120 <= threshold_dbfs < 0:
        raise ValueError('--trim-threshold-db must be finite, at least -120 and below 0 dBFS.')
    if not math.isfinite(padding_ms) or padding_ms < 0:
        raise ValueError('--trim-padding-ms must be finite and nonnegative.')


def prepare_audio(audio, sample_rate, *, trim=False, threshold_dbfs=-60.0, padding_ms=20.0):
    """Apply existing peak attenuation and optional stereo edge-silence trimming."""
    import numpy as np
    validate_trim_options(threshold_dbfs, padding_ms)
    samples = np.asarray(audio, dtype=np.float32)
    if type(sample_rate) is not int or sample_rate <= 0:
        raise ValueError('Sample rate must be a positive integer.')
    if samples.ndim != 2 or samples.shape[1] != 2 or not len(samples) or not np.isfinite(samples).all():
        raise RuntimeError('Expected nonempty, finite stereo audio.')
    generated_frames = len(samples)
    peak = float(np.max(np.abs(samples)))
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    if peak < 1e-6 or rms < 1e-7:
        raise RuntimeError('Generated waveform is effectively silent; no output was saved.')
    gain = min(1.0, 0.98 / peak)
    processed = samples * gain
    start, end = 0, generated_frames
    if trim:
        # A brief event in either channel is sufficient; never mix channels or remove internal pauses.
        activity = np.flatnonzero(np.max(np.abs(processed), axis=1) > 10 ** (threshold_dbfs / 20))
        if not len(activity):
            raise RuntimeError('No audio exceeds the trim threshold; lower --trim-threshold-db. No output was saved.')
        padding = round(min(padding_ms / 1000, generated_frames / sample_rate) * sample_rate)
        start = max(0, int(activity[0]) - padding)
        end = min(generated_frames, int(activity[-1]) + 1 + padding)
        processed = processed[start:end]
    metadata = {
        'generated_frames': generated_frames, 'generated_seconds': generated_frames / sample_rate,
        'frames': len(processed), 'output_seconds': len(processed) / sample_rate,
        'peak_before_gain': peak, 'rms_before_gain': rms, 'output_gain': gain,
        'output_peak': float(np.max(np.abs(processed))),
        'output_rms': float(np.sqrt(np.mean(np.square(processed, dtype=np.float64)))),
        'trim_silence': {
            'enabled': bool(trim), 'threshold_dbfs': threshold_dbfs, 'padding_ms': padding_ms,
            'activity_measure': 'per-frame maximum absolute sample across both channels after output attenuation',
            'kept_start_frame': start, 'kept_end_frame_exclusive': end,
            'removed_leading_frames': start, 'removed_trailing_frames': generated_frames - end,
            'removed_leading_seconds': start / sample_rate,
            'removed_trailing_seconds': (generated_frames - end) / sample_rate,
        },
    }
    return processed, metadata


def render(args, workdir):
    """Render to a private float file and verify the device and exact output dimensions."""
    import soundfile as sf
    command = audio_runtime.command('sfx', device=args.device)
    provenance = audio_runtime.provenance('sfx')
    if args.revision is not None and args.revision != provenance['model_revision']:
        raise ValueError(f"--revision must match the installed pin {provenance['model_revision']}.")
    device = next(d for d in audio_runtime.devices()['devices']
                  if d['backend'] == 'vulkan' and d['index'] == args.device)

    intermediate = workdir / 'render.wav'
    trace = workdir / 'engine.log'
    # Keep the native padding until Python can slice the exact requested frame
    # count. The release truncates using 32-bit float duration arithmetic.
    # The native API reserves "|" for batches. Expose a single prompt per CLI call.
    command += ['--task', 'gen', '--family', 'stable_audio', '--mode', 'offline',
                '--text', args.prompt.replace('|', ','),
                '--duration-seconds', str(args.seconds), '--seed', str(args.seed),
                '--num-inference-steps', str(args.steps), '--guidance-scale', str(args.guidance),
                '--request-option', 'sampler_mode=' + SAMPLER, '--request-option', 'sigma_min=0.3',
                '--request-option', 'sigma_max=500', '--request-option', 'rho=1',
                '--request-option', 'truncate_output_to_duration=false',
                '--session-option', 'stable_audio.weight_type=f16', '--out-format', 'float32',
                '--metrics', '--log-file', str(trace), '--out', str(intermediate)]
    if args.negative_prompt.strip():
        command += ['--request-option', 'negative_prompt=' + args.negative_prompt.replace('|', ',')]
    started = time.perf_counter()
    native = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            pass_fds=audio_runtime.lock_fds())
    wall_seconds = time.perf_counter() - started
    if native.returncode:
        raise RuntimeError(f'audio.cpp exited with {native.returncode}.\n{native.stdout[-4000:].strip()}')
    logs = trace.read_text()
    placements = dict(re.findall(r'stable_audio\.foundation\.(\w+)\.weights\.buffer_name (\S+)', logs))
    if any(placements.get(part) != device['name'] for part in ('t5_base', 'rf_dit', 'oobleck')):
        raise RuntimeError(f'Expected all Foundation weight buffers on {device["name"]}, got {placements}.')
    timings = {key: float(value) for key, value in re.findall(
        r'\] (session\.wall_ms|stable_audio\.foundation\.(?:conditioner_ms|rf_dit_ms|oobleck_decode_ms)) ([\d.eE+-]+)',
        logs)}
    if 'session.wall_ms' not in timings:
        raise RuntimeError('audio.cpp omitted its session timing.')
    frames = frame_count(args.seconds, RATE)
    with sf.SoundFile(intermediate) as wav:
        if (wav.samplerate, wav.channels, wav.subtype) != (RATE, 2, 'FLOAT') or wav.frames < frames:
            raise RuntimeError(f'Unexpected native output: {wav.frames} frames, {wav.samplerate} Hz, '
                               f'{wav.channels} channels, {wav.subtype}; expected at least {frames} stereo float frames at {RATE} Hz.')
        audio = wav.read(frames, dtype='float32', always_2d=True)
    metadata = {
        **provenance, 'model': provenance['model_repo'], 'backend': 'vulkan', 'gpu': device,
        'weight_buffer_placements': placements, 'dtype': 'float16', 'sampler': SAMPLER,
        'sigma_min': 0.3, 'sigma_max': 500, 'rho': 1, 'duration_padding_seconds': 6,
        'offline': True, 'native_command': command, 'native_wall_seconds': round(wall_seconds, 3),
        'generation_seconds': round(timings['session.wall_ms'] / 1000, 3),
        'native_timings_ms': timings,
        'versions': {name: importlib.metadata.version(name) for name in ('numpy', 'soundfile')},
    }
    return audio, metadata


def doctor(device):
    import numpy as np
    with tempfile.TemporaryDirectory(prefix='sfx-doctor-') as folder:
        args = argparse.Namespace(device=device, revision=None, prompt='A short wooden knock.',
                                  negative_prompt='Music, speech', seconds=0.1, seed=42, steps=1, guidance=1.0)
        audio, metadata = render(args, Path(folder))
        if not np.isfinite(audio).all() or not np.any(audio):
            raise RuntimeError('The native Vulkan smoke render produced silent or nonfinite samples.')
    print(json.dumps({'status': 'passed', 'frames': len(audio), **metadata}, indent=2))


def generate(args):
    import soundfile as sf
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix='.sfx-') as folder:
        workdir = Path(folder)
        audio, native_metadata = render(args, workdir)
        audio, audio_metadata = prepare_audio(audio, RATE, trim=args.trim_silence,
                                              threshold_dbfs=args.trim_threshold_db, padding_ms=args.trim_padding_ms)
        staged_wav = workdir / 'result.wav'
        sf.write(staged_wav, audio, RATE, format='WAV', subtype='PCM_24')
        metadata = {
            'created_utc': datetime.now(timezone.utc).isoformat(), **native_metadata,
            'prompt': args.prompt, 'negative_prompt': args.negative_prompt,
            'seconds': args.seconds, 'requested_seconds': args.seconds, 'seed': args.seed, 'steps': args.steps,
            'guidance_scale': args.guidance, 'sample_rate': RATE, 'channels': 2, 'subtype': 'PCM_24',
            **audio_metadata, 'output_sha256': audio_runtime.digest(staged_wav),
        }
        staged_json = workdir / 'result.json'
        staged_json.write_text(json.dumps(metadata, indent=2) + '\n')
        # An exclusive hard link publishes each complete file without replacing
        # another writer's output. A visible WAV always has its sidecar.
        sidecar = args.output.with_suffix('.json')
        os.link(staged_json, sidecar)
        try:
            os.link(staged_wav, args.output)
        except OSError:
            sidecar.unlink()
            raise
    print(json.dumps({'output': str(args.output.resolve()), **metadata}, indent=2))


def main():
    args = parse_args()
    try:
        if args.command == 'doctor':
            doctor(args.device)
        else:
            generate(args)
    except Exception as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
