#!/usr/bin/env python3
"""Local Stable Audio Open CLI. Run with `uv run --frozen python sfx.py`."""
import argparse
import importlib.metadata
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

MODEL = 'stabilityai/stable-audio-open-1.0'
REVISION = 'f21265c1e2710b3bd2386596943f0007f55f802e'


def frame_count(seconds, sample_rate):
    """Match the StableAudioPipeline sample-boundary convention."""
    return int(seconds * sample_rate)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Generate sound effects locally on an AMD GPU.')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('doctor', help='Verify ROCm GPU computation.')
    gen = commands.add_parser('generate', help='Generate a stereo WAV and metadata JSON.')
    gen.add_argument('prompt')
    gen.add_argument('--negative-prompt', default='Low quality, distortion, music, speech')
    gen.add_argument('--seconds', type=float, default=5.0)
    gen.add_argument('--seed', type=int, default=42)
    gen.add_argument('--steps', type=int, default=100)
    gen.add_argument('--guidance', type=float, default=7.0)
    gen.add_argument('--output', type=Path, default=Path('outputs/sound.wav'))
    gen.add_argument('--offline', action='store_true', help='Require cached model files; disable Hub access.')
    gen.add_argument('--revision', default=REVISION, help='Hub revision or pinned model commit.')
    gen.add_argument('--cpu-offload', action='store_true', help='Keep inactive components in RAM; inference still uses the GPU.')
    gen.add_argument('--trim-silence', action='store_true', help='Remove only leading/trailing audio below the silence threshold.')
    gen.add_argument('--trim-threshold-db', type=float, default=-60.0, help='Absolute silence threshold in dBFS, -120 to below 0 (default: -60).')
    gen.add_argument('--trim-padding-ms', type=float, default=20.0, help='Padding to retain around detected sound, in milliseconds (default: 20).')
    args = parser.parse_args(argv)
    if args.command == 'generate':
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
            if path.exists():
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


def gpu_info():
    import torch
    if not torch.version.hip:
        raise RuntimeError('This PyTorch is not a ROCm build. Restore the environment with `uv sync --frozen`.')
    if not torch.cuda.is_available():
        raise RuntimeError('ROCm GPU unavailable. Run rocminfo in a normal host terminal and check /dev/kfd access.')
    props = torch.cuda.get_device_properties(0)
    return {'name': props.name, 'architecture': props.gcnArchName,
            'vram_gib': round(props.total_memory / 2**30, 3),
            'torch': torch.__version__, 'hip': torch.version.hip}


def doctor():
    import torch
    import torch.nn.functional as functional
    info = gpu_info()
    with torch.inference_mode():
        a = torch.randn(1024, 1024, device='cuda', dtype=torch.float16)
        matrix = a @ a.T
        signal = torch.randn(1, 2, 8192, device='cuda', dtype=torch.float16)
        kernel = torch.randn(8, 2, 7, device='cuda', dtype=torch.float16)
        conv = functional.conv1d(signal, kernel)
        torch.cuda.synchronize()
        if not bool(torch.isfinite(matrix).all() and torch.isfinite(conv).all()):
            raise RuntimeError('GPU computation produced nonfinite results.')
    info.update(matrix_device=str(matrix.device), convolution_device=str(conv.device), status='passed')
    print(json.dumps(info, indent=2))


def generate(args):
    # Avoid lengthy first-use MIOpen solver searches on Radeon. Caller can override.
    os.environ.setdefault('MIOPEN_FIND_MODE', 'FAST')
    if args.offline:
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
    import numpy as np
    import soundfile as sf
    import torch
    from diffusers import StableAudioPipeline
    from huggingface_hub import snapshot_download

    info = gpu_info()
    print(f"GPU: {info['name']} ({info['architecture']})", flush=True)
    started = time.perf_counter()
    snapshot = snapshot_download(
        MODEL, revision=args.revision, local_files_only=args.offline,
        allow_patterns=['model_index.json', 'scheduler/*', 'tokenizer/*',
                        'text_encoder/*', 'projection_model/*', 'transformer/*', 'vae/*'],
        ignore_patterns=['*.bin', '*.ckpt', '*.msgpack', '*.h5'], max_workers=3,
    )
    torch.cuda.reset_peak_memory_stats()
    pipe = StableAudioPipeline.from_pretrained(
        snapshot, dtype=torch.float16, use_safetensors=True, local_files_only=True,
    )
    if args.cpu_offload:
        pipe.enable_model_cpu_offload()
    else:
        pipe.to('cuda')
    loaded = time.perf_counter()
    generator = torch.Generator(device='cuda').manual_seed(args.seed)
    with torch.inference_mode():
        result = pipe(
            prompt=args.prompt, negative_prompt=args.negative_prompt,
            audio_start_in_s=0.0, audio_end_in_s=args.seconds,
            num_inference_steps=args.steps, guidance_scale=args.guidance,
            num_waveforms_per_prompt=1, generator=generator,
        ).audios[0]
    torch.cuda.synchronize()
    finished = time.perf_counter()
    if hasattr(result, 'detach'):
        result = result.detach().float().cpu().numpy()
    audio = np.asarray(result, dtype=np.float32).T
    rate = int(pipe.vae.sampling_rate)
    frames = frame_count(args.seconds, rate)
    audio = audio[:frames]
    if audio.shape != (frames, 2) or not np.isfinite(audio).all():
        raise RuntimeError(f'Invalid generated waveform shape or samples: {audio.shape}, expected {(frames, 2)}')
    audio, audio_metadata = prepare_audio(
        audio, rate, trim=args.trim_silence,
        threshold_dbfs=args.trim_threshold_db, padding_ms=args.trim_padding_ms,
    )
    metadata = {
        'created_utc': datetime.now(timezone.utc).isoformat(),
        'model': MODEL, 'model_revision': Path(snapshot).name,
        'prompt': args.prompt, 'negative_prompt': args.negative_prompt,
        'seconds': args.seconds, 'requested_seconds': args.seconds, 'seed': args.seed, 'steps': args.steps,
        'guidance_scale': args.guidance, 'dtype': 'float16',
        'cpu_offload': args.cpu_offload, 'offline': args.offline,
        'miopen_find_mode': os.environ.get('MIOPEN_FIND_MODE'),
        'sample_rate': rate, 'channels': 2, 'subtype': 'PCM_24',
        **audio_metadata,
        'load_seconds': round(loaded-started, 3),
        'generation_seconds': round(finished-loaded, 3),
        'peak_gpu_allocated_gib': round(torch.cuda.max_memory_allocated()/2**30, 3),
        'peak_gpu_reserved_gib': round(torch.cuda.max_memory_reserved()/2**30, 3),
        'gpu': info,
        'versions': {name: importlib.metadata.version(name) for name in
                     ['torch', 'diffusers', 'transformers', 'accelerate', 'huggingface-hub', 'soundfile', 'torchsde']},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also protects against another process creating the files during inference.
    with args.output.with_suffix('.json').open('x') as handle:
        with args.output.open('xb') as audio_file:
            sf.write(audio_file, audio, rate, format='WAV', subtype='PCM_24')
        json.dump(metadata, handle, indent=2)
        handle.write('\n')
    print(json.dumps({'output': str(args.output.resolve()), **metadata}, indent=2))


def main():
    args = parse_args()
    try:
        if args.command == 'doctor':
            doctor()
        else:
            generate(args)
    except Exception as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
