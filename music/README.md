# Music, songs and instrumental loops

[Build the pinned engine and download the models](../docs/music-setup.md) first. Commands here run from the repository root. Inference is native C++/HIP; the launcher uses standard-library Python. Only loop analysis needs the separate Python DSP environment.

```bash
python3 scripts/audio.py music music/requests/instrumental.json outputs/track-001
python3 scripts/audio.py music music/requests/vocal.json outputs/song-001
python3 scripts/audio.py music --help
```

Choose a new output directory each run. Copy and adapt a request template for your project. Set `caption`, `duration`, `bpm`, `keyscale`, `vocal_language` and `lyrics`. `[Instrumental]` selects instrumental music; for singing supply your own lyrics with section markers, or an empty string for automatic lyrics. The sample lyrics are original example text. Keep the exact `.gguf` model filenames, `lm_mode: generate`, batch sizes of 1 and `output_format: wav24`.

Both `seed` and `lm_seed` are unsigned 32-bit integers, defaulting to 42. Duration is a 10–600-second target, subject to model context/memory limits; start with 30–60 seconds. Audio-code count controls actual duration at five codes/second, so report the measured result rather than assuming the request duration. Seeds aid repeatability within the pinned stack but do not guarantee bit-identical results across different hardware/software.

Each run retains:

- `request.json`: normalized input including both seeds.
- `request0.json`: language-model enrichment and audio codes.
- `request00.wav`: stereo 48 kHz PCM24 source track.
- `lm.log`, `synth.log`: native logs.
- `run.json`: status, stage times, source/model provenance and WAV measurements.

Default device is explicit `ROCm0`; `--device` selects another GGML device. Some unsupported operations can still use CPU. Native inference uses local weights. Sampled VRAM telemetry polls AMD sysfs every 0.5 seconds and includes desktop/other processes; it is not a precise process allocation peak. Failed stages retain logs and a failed record where available; partial-stage timing is not retained.

## Instrumental loops

```bash
uv sync --project music/loop-tools --python 3.12 --frozen
python3 scripts/audio.py music music/requests/loop.json outputs/loop-001 \
  --loop-bars 8 --loop-crossfade-ms 100
```

The example generates a 48-second source at a requested 120 BPM in 4/4 and selects 32 detected beat intervals from its interior. Loop mode requires `[Instrumental]`, integer BPM 30–300, meter numerator 2, 3 or 4, and 1–64 bars. The nominal source minimum is `(bars + 2) * beats_per_bar * 60 / bpm + crossfade_ms / 1000` seconds; leave extra context for candidate selection. Crossfade is 1–500 ms and must be shorter than the selected loop period. Very short loops with long fades can fail the latter check after generation.

Additional outputs are `loop.wav`, `preview.wav` (three sample-identical repeats), `loop.json` and `loop.log`. The editor ranks interior regions using beat stability, timbre, energy and waveform matching. A complementary raised-cosine blend uses source post-roll at the loop head, with shared stereo weights, without shortening the period. Quantize once; the preview repeats the exported PCM samples exactly.

Use `loop.json.seconds`, `frames` and `effective_loop_bpm` for playback/synchronization. Requested BPM and the global estimate are separate. No time stretching is applied, so eight bars near 120 BPM may be close to, rather than exactly, 16 seconds. Beat phase, harmonic matching and subjective seam quality remain estimates: audition the preview.

Playback begins at exported frame 0 and ends at `loop_end_frame_exclusive`; repeat the whole loop WAV in your engine. Source-selection offsets refer to the longer source, not playback points. The WAV has no engine-specific loop flags.

To process an existing complete stereo PCM WAV on CPU, create a fresh destination directory first:

```bash
mkdir -p outputs/edited-loop
python3 scripts/audio.py loop /absolute/path/source.wav outputs/edited-loop \
  --bars 8 --bpm 120 --beats-per-bar 4 --crossfade-ms 100
```

The postprocessor rejects silent, truncated, too-short or untrackable input, and existing loop/preview/metadata files. Keep source and provenance when importing or converting the result.

## Native tools

For advanced upstream operations, inspect `music/engine/docs/ARCHITECTURE.md` and binary help. Direct native calls bypass the shared wrapper lock and can overwrite numbered outputs; use fresh task-owned directories. Engine/GGML and model revisions plus file checksums are in `installation.json`; model downloads also produce `models/manifest.json`.
