#!/usr/bin/env python3
"""Run the local ACE-Step CLI pipeline in a fresh output directory."""
import argparse
import json
import math
import re
import subprocess
import sys
import time
import wave
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / 'scripts'))
import audio_runtime


# The previous installation accepted these four-file bundle selectors in requests.
LEGACY_SETTINGS = {
    'synth_model': 'acestep-v15-turbo-Q8_0.gguf',
    'lm_model': 'acestep-5Hz-lm-4B-Q8_0.gguf',
    'vae': 'vae-BF16.gguf',
    'lm_mode': 'generate', 'peak_clip': 0,
    'lm_batch_size': 1, 'synth_batch_size': 1,
}
REQUEST_OPTIONS = {
    'bpm': 'bpm', 'keyscale': 'keyscale', 'timesignature': 'timesignature',
    'use_cot_caption': 'use_cot_caption', 'shift': 'shift',
    'lm_temperature': 'lm_temperature', 'lm_top_k': 'lm_top_k',
    'lm_top_p': 'lm_top_p', 'lm_cfg_scale': 'lm_guidance_scale',
    'lm_negative_prompt': 'negative_prompt', 'solver': 'sampler_mode',
}


def device_index(value):
    match = re.fullmatch(r'(?:Vulkan|ROCm)?([0-9]+)', str(value), re.IGNORECASE)
    if not match:
        raise ValueError('Choose a Vulkan device index, for example --device 0 or --device Vulkan0.')
    return int(match[1])


def generation_args(data, output):
    codes = data.get('audio_codes', '')
    args = ['--family', 'ace_step', '--task', 'gen', '--task-route', 'text2music',
            '--text', data['caption'], '--lyrics', data['lyrics'],
            '--duration-seconds', str(expected_audio_seconds(data)), '--seed', str(data['seed']),
            '--num-inference-steps', str(data.get('inference_steps') or 8),
            '--guidance-scale', str(data.get('guidance_scale') or 1.0)]
    if data.get('vocal_language'):
        args.extend(['--language', data['vocal_language']])
    options = {'shift': 3.0, **data}
    if not options['shift']:
        options['shift'] = 3.0
    for field, native_name in REQUEST_OPTIONS.items():
        if field in options:
            value = options[field]
            if isinstance(value, bool):
                value = str(value).lower()
            args.extend(['--request-option', f'{native_name}={value}'])
    if codes:
        tokens = ''.join(f'<|audio_code_{int(code)}|>' for code in codes.split(','))
        args.extend(['--request-option', f'audio_codes={tokens}'])
    return args + ['--session-option', 'ace_step.mem_saver=true', '--metrics', '--log',
                   '--out-format', 'pcm24', '--out', str(output / 'request00.wav')]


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
    allowed = {'caption', 'lyrics', 'duration', 'seed', 'lm_seed', 'output_format', 'task_type',
               'inference_steps', 'guidance_scale', 'vocal_language', 'audio_codes',
               *LEGACY_SETTINGS, *REQUEST_OPTIONS}
    unexpected = sorted(set(data) - allowed)
    if unexpected:
        raise ValueError(f'Unsupported music options: {", ".join(unexpected)}. Remove them or use a request template.')
    for key, default in LEGACY_SETTINGS.items():
        if key in data and (type(data[key]) is not type(default) or data[key] != default):
            raise ValueError(f'Unsupported {key}={data[key]!r}. Remove {key} to use the pinned audio.cpp bundle.')
    data.setdefault('output_format', 'wav24')
    if data['output_format'] != 'wav24':
        raise ValueError('Set output_format to wav24 for stereo PCM24 output.')
    data.setdefault('seed', data.get('lm_seed', 42))
    for key in ('seed', 'lm_seed'):
        if key in data and (type(data[key]) is not int or not 0 <= data[key] <= 2**32 - 1):
            raise ValueError(f'{key} must be an integer between 0 and 2**32 - 1.')
    if data['seed'] != data.get('lm_seed', data['seed']):
        raise ValueError('audio.cpp uses one seed. Remove lm_seed or set it to the same value as seed.')
    if not isinstance(data.get('lyrics'), str) or not data['lyrics'].strip():
        raise ValueError('Supply the lyrics to sing, or [Instrumental]. The bundled planner does not write lyrics.')
    if 'use_cot_caption' in data and type(data['use_cot_caption']) is not bool:
        raise ValueError('use_cot_caption must be a JSON boolean.')
    for key in ('lm_top_k', 'bpm', 'inference_steps'):
        if key in data and (type(data[key]) is not int or data[key] < 0):
            raise ValueError(f'{key} must be a non-negative integer.')
    if data.get('inference_steps', 8) > 8:
        raise ValueError('The pinned Turbo checkpoint supports up to eight inference steps.')
    if data.get('guidance_scale', 1) not in (0, 1):
        raise ValueError('The pinned Turbo checkpoint ignores classifier-free guidance. Use guidance_scale 1.')
    for key in ('shift', 'guidance_scale', 'lm_temperature', 'lm_top_p', 'lm_cfg_scale'):
        if key in data and (type(data[key]) not in (int, float) or not math.isfinite(data[key])):
            raise ValueError(f'{key} must be a finite number.')
    for key in ('vocal_language', 'keyscale', 'lm_negative_prompt'):
        if key in data and not isinstance(data[key], str):
            raise ValueError(f'{key} must be a string.')
    if 'timesignature' in data and type(data['timesignature']) not in (str, int):
        raise ValueError('timesignature must be a meter numerator such as "4".')
    if data.get('solver', 'euler') not in ('euler', 'heun'):
        raise ValueError('Choose solver euler or heun for this runtime.')
    codes = data.get('audio_codes', '')
    if not isinstance(codes, str) or (codes and any(
        not re.fullmatch(r'[0-9]{1,5}', code.strip()) or int(code) >= 64000
        for code in codes.split(',')
    )):
        raise ValueError('audio_codes must contain comma-separated ACE-Step codes between 0 and 63999.')
    if loop_bars is not None:
        check_loop_request(data, loop_bars, crossfade_ms)
    output.mkdir(parents=True, exist_ok=False)
    (output / 'request.json').write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    return data


def gpu_device_path(index):
    devices = audio_runtime.devices()['devices']
    selected = next((entry for entry in devices if entry['backend'] == 'vulkan' and entry['index'] == index), None)
    if selected is None:
        raise ValueError(f'Vulkan device {index} is unavailable. Check the Vulkan driver and render-node access.')
    bus = selected.get('pci_bus_id')
    sysfs = Path('/sys/bus/pci/devices') / bus if bus else None
    return selected, sysfs if sysfs and (sysfs / 'mem_info_vram_used').exists() else None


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
        pass_fds = audio_runtime.lock_fds() if name == 'generate' else ()
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, pass_fds=pass_fds)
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
    return result


def record_stage(metadata, name, command, output, device):
    stage = run_stage(name, command, output, device)
    metadata['stages'][name] = stage
    if stage['exit_code']:
        raise RuntimeError(f'{name} exited with {stage["exit_code"]}. Inspect {output / (name + ".log")}.')


def native_metrics(log):
    timings = {}
    devices = {}
    metrics = {}
    planner = {}
    for line in log.read_text(errors='replace').splitlines():
        match = re.match(r'\[TIMING [^]]+\] (\S+) (.+)$', line)
        if match:
            key, value = match.groups()
            if key.endswith('_ms'):
                timings[key] = float(value)
            elif key.endswith('.weights.buffer_name'):
                devices.setdefault(key, []).append(value)
        elif line.startswith('[TRACE '):
            for key in ('ace_step.planner.code.desired_codes', 'ace_step.pre_dit.raw_target_latent_frames',
                        'ace_step.pre_dit.lyric_tokens'):
                label = '] ' + key + ' '
                if label in line:
                    planner[key] = int(line.split(label, 1)[1])
        elif line.startswith('metrics.') and '=' in line:
            key, value = line.split('=', 1)
            metrics[key[8:]] = value
    return {'timings_ms': timings, 'weight_buffers': devices, 'metrics': metrics, 'planner': planner}


def check_weight_buffers(buffers, device):
    for component in ('dit', 'vae.decoder', 'text_encoder'):
        key = f'ace_step.{component}.weights.buffer_name'
        if device not in buffers.get(key, []):
            raise RuntimeError(f'Native log did not confirm {component} weights on {device}. Inspect generate.log.')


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
    parser.add_argument('--device', default='0', help='Vulkan device index (default 0), e.g. 1 or Vulkan1')
    parser.add_argument('--loop-bars', type=int, help='Export an instrumental loop of this many estimated bars, plus a three-repeat preview')
    parser.add_argument('--loop-crossfade-ms', type=float, default=100, help='Loop seam blend, 1–500 ms (default: 100)')
    args = parser.parse_args(argv)
    output = args.output_dir.resolve()
    metadata = None
    try:
        index = device_index(args.device)
        base = audio_runtime.command('music', device=index)
        installation = audio_runtime.provenance('music')
        loop_python = ROOT / 'loop-tools' / '.venv' / 'bin' / 'python'
        if args.loop_bars is not None and not loop_python.is_file():
            raise RuntimeError('Run uv sync --project music/loop-tools --python 3.12 --frozen from the repository root.')
        data = prepare_run(args.request.resolve(), output, loop_bars=args.loop_bars, crossfade_ms=args.loop_crossfade_ms)
        metadata = {'created_utc': datetime.now(timezone.utc).isoformat(), 'device': f'Vulkan{index}',
                    'status': 'running', 'stages': {}, 'request': data,
                    'installation': installation, 'planner': 'acestep-5Hz-lm-1.7B'}
        notes = []
        if any(key in data for key in ('lm_model', 'synth_model', 'vae')):
            notes.append('Legacy component filenames map to the bundled Turbo model with the 1.7B planner.')
        if 'peak_clip' in data:
            notes.append('Legacy peak_clip=0 now uses the native PCM24 output gain. Apply peak normalization in your editor if needed.')
        if str(args.device).lower().startswith('rocm'):
            notes.append(f'Legacy {args.device} selects Vulkan device {index}.')
        metadata['compatibility_notes'] = notes
        for note in notes:
            print(note, file=sys.stderr)
        (output / 'run.json').write_text(json.dumps(metadata, indent=2) + '\n')
        metadata['gpu'], device = gpu_device_path(index)
        record_stage(metadata, 'generate', base + generation_args(data, output), output, device)
        metadata['native'] = native_metrics(output / 'generate.log')
        check_weight_buffers(metadata['native']['weight_buffers'], metadata['device'])
        # audio.cpp exports the waveform and stage metrics. Preserve reusable
        # effective settings separately from the original component selectors.
        effective = {key: value for key, value in data.items() if key not in LEGACY_SETTINGS and key != 'lm_seed'}
        (output / 'request0.json').write_text(json.dumps(effective, indent=2, ensure_ascii=False) + '\n')
        latent_frames = metadata['native']['planner'].get('ace_step.pre_dit.raw_target_latent_frames')
        expected_seconds = latent_frames / 25 if latent_frames else expected_audio_seconds(data)
        metadata['audio'] = validate_wav(output / 'request00.wav', expected_seconds)
        metadata['audio']['requested_seconds'] = data['duration']
        metadata['audio']['target_difference_seconds'] = round(metadata['audio']['seconds'] - data['duration'], 6)
        if args.loop_bars is not None:
            (output / 'run.json').write_text(json.dumps(metadata, indent=2) + '\n')
            command = [str(loop_python), str(ROOT / 'make_loop.py'), str(output / 'request00.wav'), str(output),
                       '--bars', str(args.loop_bars), '--bpm', str(data['bpm']),
                       '--beats-per-bar', str(data.get('timesignature', '4')),
                       '--crossfade-ms', str(args.loop_crossfade_ms)]
            record_stage(metadata, 'loop', command, output, None)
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
