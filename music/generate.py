#!/usr/bin/env python3
"""Run the local ACE-Step CLI pipeline in a fresh output directory."""
import argparse
import json
import math
import subprocess
import sys
import time
import wave
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def check_loop_request(data, bars, crossfade_ms):
    if type(bars) is not int or not 1 <= bars <= 64:
        raise ValueError('--loop-bars must be between 1 and 64.')
    if not math.isfinite(crossfade_ms) or not 1 <= crossfade_ms <= 500:
        raise ValueError('--loop-crossfade-ms must be finite and between 1 and 500.')
    bpm = data.get('bpm')
    if type(bpm) is not int or not 30 <= bpm <= 300:
        raise ValueError('Loop mode requires an integer request bpm between 30 and 300.')
    if data.get('lyrics') != '[Instrumental]':
        raise ValueError('Loop mode currently requires lyrics set to [Instrumental].')
    meter = str(data.get('timesignature', '4'))
    if meter not in ('2', '3', '4'):
        raise ValueError('Loop mode currently supports 2/4, 3/4 or 4/4.')
    minimum = (bars + 2) * int(meter) * 60 / bpm + crossfade_ms / 1000
    if data['duration'] < minimum:
        raise ValueError(f'Generate at least {minimum:.2f} seconds to leave context around this loop.')


def prepare_run(source, output, *, loop_bars=None, crossfade_ms=100):
    data = json.loads(source.read_text())
    if not isinstance(data, dict) or not isinstance(data.get('caption'), str) or not data['caption'].strip():
        raise ValueError('Request must contain a nonblank caption.')
    duration = data.get('duration')
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 10 <= duration <= 600:
        raise ValueError('Set duration to a finite number between 10 and 600 seconds.')
    if data.get('task_type', 'text2music') != 'text2music':
        raise ValueError('This launcher handles text2music. Use the native tools for editing tasks.')
    for key in ('lm_batch_size', 'synth_batch_size'):
        if data.get(key, 1) != 1:
            raise ValueError('This launcher generates one track per run; batch sizes must be 1.')
    data.setdefault('output_format', 'wav24')
    if data['output_format'] != 'wav24':
        raise ValueError('This launcher validates wav24 output. Other formats are available through the native CLI.')
    for key in ('seed', 'lm_seed'):
        data.setdefault(key, 42)
        if type(data[key]) is not int or not 0 <= data[key] <= 2**32 - 1:
            raise ValueError(f'{key} must be an integer between 0 and 2**32 - 1.')
    if loop_bars is not None:
        check_loop_request(data, loop_bars, crossfade_ms)
    output.mkdir(parents=True, exist_ok=False)
    (output / 'request.json').write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    return data


def gpu_device_path():
    for card in sorted(Path('/sys/class/drm').glob('card[0-9]*')):
        p = card / 'device'
        try:
            if (p / 'vendor').read_text().strip() == '0x1002' and (p / 'mem_info_vram_used').exists():
                return p
        except OSError:
            pass
    return None


def read_counter(device, name):
    try:
        return int((device / name).read_text()) if device else None
    except (OSError, ValueError):
        return None


def run_stage(name, command, output, device):
    baseline = read_counter(device, 'mem_info_vram_used')
    peak = baseline
    busy = 0
    start = time.perf_counter()
    print(f'{name}: running on the selected device; log: {output / (name + ".log")}', flush=True)
    with (output / (name + '.log')).open('w') as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        try:
            while True:
                used = read_counter(device, 'mem_info_vram_used')
                if used is not None:
                    peak = max(peak or 0, used)
                busy = max(busy, read_counter(device, 'gpu_busy_percent') or 0)
                try:
                    code = process.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise
    result = {'command': command, 'exit_code': code, 'seconds': round(time.perf_counter() - start, 3),
              'vram_baseline_bytes': baseline, 'peak_observed_total_vram_bytes': peak,
              'peak_observed_gpu_busy_percent': busy, 'telemetry_device': str(device) if device else None,
              'telemetry_note': '0.5-second samples of total GPU use, including desktop and other processes; not a process allocation peak.'}
    if code:
        raise RuntimeError(f'{name} exited with {code}; inspect {output / (name + ".log")}')
    return result


def expected_audio_seconds(request):
    # Each LM audio code covers 0.2 seconds; synthesis follows the code count.
    codes = request.get('audio_codes', '')
    if codes.strip():
        return len([code for code in codes.split(',') if code.strip()]) / 5
    return float(request['duration'])


def validate_wav(path, expected_seconds):
    peak = 0
    sum_squares = 0
    count = 0
    with wave.open(str(path), 'rb') as f:
        if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (2, 48000, 3):
            raise RuntimeError('Expected stereo 48000 Hz, 24-bit PCM WAV.')
        frames = f.getnframes()
        if abs(frames / 48000 - expected_seconds) > 0.1:
            raise RuntimeError(f'Unexpected WAV duration: {frames / 48000} seconds.')
        while raw := f.readframes(16384):
            if len(raw) % 6:
                raise RuntimeError('WAV contains an incomplete stereo frame.')
            for i in range(0, len(raw), 3):
                value = int.from_bytes(raw[i:i+3], 'little', signed=True)
                peak = max(peak, abs(value))
                sum_squares += value * value
                count += 1
    if count != frames * 2:
        raise RuntimeError(f'Truncated WAV: read {count // 2} of {frames} declared frames.')
    rms = math.sqrt(sum_squares / count) / 2**23 if count else 0
    if peak / 2**23 < 1e-6 or rms < 1e-7:
        raise RuntimeError('Generated audio is effectively silent.')
    return {'file': str(path), 'seconds': frames / 48000, 'frames': frames, 'channels': 2,
            'sample_rate': 48000, 'subtype': 'PCM_24', 'peak': peak / 2**23, 'rms': rms,
            'note': 'PCM sample and format checks passed. Musical quality and lyric accuracy require listening.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request', type=Path, help='ACE-Step text2music request JSON')
    parser.add_argument('output_dir', type=Path, help='New directory for one track, settings and logs')
    parser.add_argument('--device', default='ROCm0', help='Explicit GGML device; default: ROCm0')
    parser.add_argument('--loop-bars', type=int, help='Export an instrumental loop of this many estimated bars, plus a three-repeat preview')
    parser.add_argument('--loop-crossfade-ms', type=float, default=100, help='Loop seam blend, 1–500 ms (default: 100)')
    args = parser.parse_args(argv)
    output = args.output_dir.resolve()
    metadata = None
    try:
        for name in ('ace-lm', 'ace-synth'):
            if not (ROOT / 'build-hip' / name).is_file():
                raise RuntimeError(f'Missing build-hip/{name}; see README.md for the build command.')
        loop_python = ROOT / 'loop-tools' / '.venv' / 'bin' / 'python'
        if args.loop_bars is not None and not loop_python.is_file():
            raise RuntimeError('Loop tools are missing. Run `uv sync --project loop-tools --python 3.12 --frozen`.')
        data = prepare_run(args.request.resolve(), output, loop_bars=args.loop_bars, crossfade_ms=args.loop_crossfade_ms)
        metadata = {'created_utc': datetime.now(timezone.utc).isoformat(), 'device': args.device,
                    'status': 'running', 'stages': {}, 'request': data,
                    'installation': json.loads((ROOT / 'installation.json').read_text())}
        device = gpu_device_path()
        for stage, binary, request in [('lm', 'ace-lm', 'request.json'), ('synth', 'ace-synth', 'request0.json')]:
            command = [str(ROOT / 'build-hip' / binary), '--device', args.device,
                       '--models', str(ROOT / 'models'), '--request', str(output / request)]
            metadata['stages'][stage] = run_stage(stage, command, output, device)
            (output / 'run.json').write_text(json.dumps(metadata, indent=2) + '\n')
        enriched = json.loads((output / 'request0.json').read_text())
        metadata['audio'] = validate_wav(output / 'request00.wav', expected_audio_seconds(enriched))
        metadata['audio']['requested_seconds'] = data['duration']
        metadata['audio']['target_difference_seconds'] = round(metadata['audio']['seconds'] - data['duration'], 6)
        if args.loop_bars is not None:
            command = [str(loop_python), str(ROOT / 'make_loop.py'), str(output / 'request00.wav'), str(output),
                       '--bars', str(args.loop_bars), '--bpm', str(data['bpm']),
                       '--beats-per-bar', str(data.get('timesignature', '4')),
                       '--crossfade-ms', str(args.loop_crossfade_ms)]
            metadata['stages']['loop'] = run_stage('loop', command, output, None)
            metadata['loop'] = json.loads((output / 'loop.json').read_text())
        metadata['status'] = 'passed'
        metadata['total_stage_seconds'] = round(sum(s['seconds'] for s in metadata['stages'].values()), 3)
        (output / 'run.json').write_text(json.dumps(metadata, indent=2) + '\n')
        print(json.dumps({'output': str(output / 'request00.wav'), 'seconds': metadata['audio']['seconds'],
                          'total_stage_seconds': metadata['total_stage_seconds'],
                          **({'loop': str(output / 'loop.wav'), 'preview': str(output / 'preview.wav')} if args.loop_bars is not None else {})}, indent=2))
        return 0
    except (Exception, KeyboardInterrupt) as error:
        if metadata is not None:
            metadata['status'] = 'failed'
            metadata['error'] = str(error) or type(error).__name__
            (output / 'run.json').write_text(json.dumps(metadata, indent=2) + '\n')
        print(f'Error: {error or type(error).__name__}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
