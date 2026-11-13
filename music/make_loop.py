#!/usr/bin/env python3
"""Select a beat-aligned music region and export an exact-period loop and preview."""
import argparse
import hashlib
import importlib.metadata
import io
import json
import math
import os
import sys
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent


def check_options(bars, bpm, beats_per_bar, crossfade_ms):
    if type(bars) is not int or not 1 <= bars <= 64:
        raise ValueError('bars must be an integer between 1 and 64.')
    if not math.isfinite(bpm) or not 30 <= bpm <= 300:
        raise ValueError('bpm must be finite and between 30 and 300.')
    if beats_per_bar not in (2, 3, 4):
        raise ValueError('Loop mode supports 2, 3 or 4 beats per bar.')
    if not math.isfinite(crossfade_ms) or not 1 <= crossfade_ms <= 500:
        raise ValueError('crossfade_ms must be finite and between 1 and 500.')


def crossfade_region(audio, start, end, fade_frames):
    """Continue past the endpoint into the head, preserving the selected period."""
    audio = np.asarray(audio)
    if audio.ndim != 2 or audio.shape[1] != 2 or not np.isfinite(audio).all():
        raise ValueError('Expected finite stereo samples.')
    if not (0 <= start < end <= len(audio)) or not 2 <= fade_frames < end - start or end + fade_frames > len(audio):
        raise ValueError('Invalid region or insufficient post-roll for the crossfade.')
    loop = np.array(audio[start:end], dtype=np.float64, copy=True)
    weight = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fade_frames)))[:, None]
    loop[:fade_frames] = (1 - weight) * audio[end:end+fade_frames] + weight * audio[start:start+fade_frames]
    return loop


def _cosine(a, b):
    scale = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.clip(np.dot(a, b) / scale, -1, 1)) if scale > 1e-12 else 0.0


def analyse_region(audio, sr, bars, bpm, beats_per_bar, fade_frames):
    os.environ.setdefault('NUMBA_CACHE_DIR', str(ROOT / 'work' / 'numba-cache'))
    import librosa
    from scipy.signal import resample_poly
    from scipy.stats import lognorm

    print('Analysing onsets and beat timing from the waveform...', flush=True)
    analysis_sr = min(22050, sr)
    hop = 256
    mono = audio.mean(axis=1).astype(np.float32)
    if float(np.sqrt(np.mean(mono.astype(np.float64)**2))) < 1e-7:
        raise ValueError('No usable mono signal for beat analysis; source is silent or phase-cancelled.')
    if analysis_sr != sr:
        divisor = math.gcd(sr, analysis_sr)
        mono = resample_poly(mono, analysis_sr // divisor, sr // divisor).astype(np.float32)
    onsets = librosa.onset.onset_strength(y=mono, sr=analysis_sr, hop_length=hop)
    if float(np.max(onsets, initial=0)) < 1e-5:
        raise ValueError('No rhythmic onsets detected; use a source with a clearer pulse.')
    tempo, beat_frames = librosa.beat.beat_track(
        onset_envelope=onsets, sr=analysis_sr, hop_length=hop,
        tightness=100, trim=True, prior=lognorm(s=0.12, scale=bpm),
    )
    detected_tempo = float(np.asarray(tempo).reshape(-1)[0])
    beat_seconds = librosa.frames_to_time(beat_frames, sr=analysis_sr, hop_length=hop)
    n_beats = bars * beats_per_bar
    if len(beat_seconds) <= n_beats:
        raise ValueError(f'Only {len(beat_seconds)} beats detected; need more than {n_beats}. Generate a longer source.')
    print(f'Estimated tempo {detected_tempo:.2f} BPM; {len(beat_seconds)} beats detected. Comparing regions...', flush=True)
    chroma = librosa.feature.chroma_stft(y=mono, sr=analysis_sr, hop_length=hop, n_fft=2048, tuning=0.0)
    guard_seconds = max(1.0, beats_per_bar * 60 / bpm)
    candidates = []
    for i in range(len(beat_seconds) - n_beats):
        j = i + n_beats
        start, end = (int(round(float(beat_seconds[k]) * sr)) for k in (i, j))
        if start < guard_seconds * sr or end + max(fade_frames, round(guard_seconds * sr)) > len(audio):
            continue
        intervals = np.diff(beat_seconds[i:j+1])
        cv = float(np.std(intervals) / np.mean(intervals))
        if cv > 0.12:
            continue
        window_frames = max(1, round(min(0.4, 60 / bpm) * analysis_sr / hop))
        a = chroma[:, beat_frames[i]:beat_frames[i]+window_frames].mean(axis=1)
        b = chroma[:, beat_frames[j]:beat_frames[j]+window_frames].mean(axis=1)
        harmony = _cosine(a, b)
        head = audio[start:start+fade_frames]
        post = audio[end:end+fade_frames]
        head_rms = float(np.sqrt(np.mean(head**2)))
        post_rms = float(np.sqrt(np.mean(post**2)))
        if min(head_rms, post_rms) < 1e-6:
            continue
        energy_db = abs(20 * math.log10((head_rms + 1e-12) / (post_rms + 1e-12)))
        mismatch = float(np.sqrt(np.mean((head-post)**2)) / (math.sqrt(head_rms**2 + post_rms**2) + 1e-12))
        strength = float(onsets[beat_frames[i]] / np.max(onsets))
        score = 2 * (1 - harmony) + .05 * energy_db + .5 * mismatch + 2 * cv + .1 / (1 + strength)
        candidates.append({'start_frame': start, 'end_frame': end, 'first_detected_beat_index': i,
                           'last_detected_beat_index': j, 'beat_interval_cv': cv,
                           'harmonic_similarity': harmony, 'energy_difference_db': energy_db,
                           'crossfade_waveform_mismatch': mismatch, 'start_onset_strength_fraction': strength,
                           'score': score})
    if not candidates:
        raise ValueError('No stable interior region with sufficient context found; generate a longer or more rhythmic source.')
    candidates.sort(key=lambda c: c['score'])
    best = candidates[0]
    selection = {'detected_global_tempo_bpm': detected_tempo, 'requested_bpm_is_a_prior': True,
                 'tempo_prior_log_sigma': .12, 'detected_beat_count': len(beat_seconds),
                 'beat_times_seconds': beat_seconds.tolist(), 'analysis_sample_rate': analysis_sr,
                 'analysis_hop_frames': hop, 'candidate_count': len(candidates),
                 'top_candidates': candidates[:5], 'selected': best,
                 'method': 'Librosa dynamic-programming beats with a tempo prior; chroma, energy and waveform candidate scoring.',
                 'limitations': 'Beat and meter phase are estimates. No automatic downbeat or musical-quality guarantee; audition the repeated preview.'}
    return best['start_frame'], best['end_frame'], selection


def _wav_bytes(audio, sr):
    payload = io.BytesIO()
    sf.write(payload, audio, sr, format='WAV', subtype='PCM_24')
    return payload.getvalue()


def export_loop(source, output, *, bars, bpm, beats_per_bar=4, crossfade_ms=100):
    check_options(bars, bpm, beats_per_bar, crossfade_ms)
    source, output = Path(source), Path(output)
    if not output.is_dir():
        raise ValueError('Output directory must already exist.')
    paths = [output / name for name in ('loop.wav', 'preview.wav', 'loop.json')]
    for path in paths:
        if path.exists():
            raise FileExistsError(f'Refusing to overwrite {path}')
    started = time.perf_counter()
    with wave.open(str(source), 'rb') as header:
        declared_frames = header.getnframes()
        frame_bytes = header.getnchannels() * header.getsampwidth()
        if len(header.readframes(declared_frames + 1)) != declared_frames * frame_bytes:
            raise ValueError('Source WAV has an incomplete or misaligned sample payload.')
    info = sf.info(source)
    audio, sr = sf.read(source, dtype='float64', always_2d=True)
    if info.frames != declared_frames or audio.shape != (info.frames, 2) or len(audio) < 1 or not np.isfinite(audio).all():
        raise ValueError('Expected a complete, finite stereo source WAV.')
    if np.max(np.abs(audio)) < 1e-6:
        raise ValueError('Source audio is silent.')
    fade_frames = max(2, round(crossfade_ms * sr / 1000))
    minimum_seconds = (bars + 2) * beats_per_bar * 60 / bpm + crossfade_ms / 1000
    if len(audio) / sr < minimum_seconds:
        raise ValueError(f'Source is too short; provide at least {minimum_seconds:.2f} seconds for this loop and context.')
    start, end, analysis = analyse_region(audio, sr, bars, bpm, beats_per_bar, fade_frames)
    loop = crossfade_region(audio, start, end, fade_frames)
    gain = min(1.0, .98 / float(np.max(np.abs(loop))))
    loop *= gain
    loop_payload = _wav_bytes(loop, sr)
    decoded, _ = sf.read(io.BytesIO(loop_payload), dtype='float64', always_2d=True)
    preview_payload = _wav_bytes(np.tile(decoded, (3, 1)), sr)
    preview, _ = sf.read(io.BytesIO(preview_payload), dtype='float64', always_2d=True)
    if not np.array_equal(preview, np.tile(decoded, (3, 1))):
        raise RuntimeError('Preview encoding changed the loop samples.')
    reference = audio[max(0, end-round(.05*sr)):min(len(audio), end+round(.05*sr))] * gain
    derivative_p99 = float(np.quantile(np.abs(np.diff(reference, axis=0)), .99))
    wrap_step = float(np.max(np.abs(decoded[0]-decoded[-1])))
    raw_step = float(np.max(np.abs(audio[start]-audio[end-1])))
    native_step = float(np.max(np.abs((audio[end]-audio[end-1]) * gain)))
    report = {'created_utc': datetime.now(timezone.utc).isoformat(), 'source_file': str(source.resolve()),
              'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'bars': bars, 'beats_per_bar': beats_per_bar, 'beat_intervals': bars * beats_per_bar,
              'requested_bpm': bpm, 'effective_loop_bpm': bars * beats_per_bar * 60 * sr / len(decoded),
              'source_start_frame': start, 'source_end_frame_exclusive': end,
              'source_start_seconds': start/sr, 'source_end_seconds': end/sr,
              'frames': len(decoded), 'loop_start_frame': 0, 'loop_end_frame_exclusive': len(decoded),
              'seconds': len(decoded)/sr, 'sample_rate': sr, 'channels': 2,
              'subtype': 'PCM_24', 'preview_repeats': 3, 'preview_frames': len(preview),
              'crossfade': {'method': 'post-roll continuation blended into the head with complementary raised-cosine weights',
                            'frames': fade_frames, 'milliseconds': fade_frames * 1000 / sr,
                            'period_frames_preserved': len(decoded) == end-start, 'output_gain': gain},
              'metrics': {'peak': float(np.max(np.abs(decoded))), 'rms': float(np.sqrt(np.mean(decoded**2))),
                          'raw_wrap_step_peak': raw_step, 'processed_wrap_step_peak': wrap_step,
                          'matching_source_adjacent_step_peak': native_step,
                          'wrap_step_over_source_derivative_p99': wrap_step / max(derivative_p99, 1e-12),
                          'preview_sample_identical': True},
              'analysis': analysis, 'processing_seconds': round(time.perf_counter()-started, 3),
              'versions': {name: importlib.metadata.version(name) for name in ('numpy','scipy','librosa','soundfile')},
              'loop_sha256': hashlib.sha256(loop_payload).hexdigest(),
              'preview_sha256': hashlib.sha256(preview_payload).hexdigest()}
    payloads = [loop_payload, preview_payload, (json.dumps(report, indent=2)+'\n').encode()]
    created = []
    try:
        for path, payload in zip(paths, payloads):
            with path.open('xb') as handle:
                created.append(path)
                handle.write(payload)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    print(json.dumps({k: report[k] for k in ('seconds','effective_loop_bpm','frames','processing_seconds')}, indent=2), flush=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--bars', type=int, required=True)
    parser.add_argument('--bpm', type=float, required=True)
    parser.add_argument('--beats-per-bar', type=int, default=4)
    parser.add_argument('--crossfade-ms', type=float, default=100)
    args = parser.parse_args(argv)
    try:
        export_loop(args.source, args.output_dir, bars=args.bars, bpm=args.bpm,
                    beats_per_bar=args.beats_per_bar, crossfade_ms=args.crossfade_ms)
    except Exception as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
