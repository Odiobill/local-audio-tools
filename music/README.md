# Music, songs and instrumental loops

[Install the pinned audio.cpp Vulkan runtime and ACE-Step bundle](../docs/music-setup.md) first. Run commands from the repository root.

```bash
python3 scripts/audio.py music music/requests/instrumental.json outputs/track-001
python3 scripts/audio.py music music/requests/vocal.json outputs/song-001
python3 scripts/audio.py music --help
```

Choose a fresh output directory. Copy a request template and adapt its caption, lyrics, duration, BPM, key, meter and vocal language. Use the literal `[Instrumental]` marker for an instrumental, or supply song lyrics with section markers and line breaks. The bundled planner conditions on these lyrics. To commission original lyrics, have the local-music skill draft them into the request. The vocal template contains an original example verse and chorus.

The launcher selects ACE-Step 1.5 Turbo Q8 with its bundled 1.7B semantic planner. It uses one unsigned 32-bit `seed` (default 42) for planning and synthesis. `duration` is a 10–600-second target, subject to available memory and model context. Start with 30–60 seconds. The default device is Vulkan 0. Use `--device 1` or `--device Vulkan1` to select another. Prompt prefill runs on CPU, and each run records the Vulkan device and native weight placements.

Each run keeps these files together.

- `request.json` records the input and its normalized defaults.
- `request0.json` holds reusable effective request settings. audio.cpp keeps its generated semantic tokens internal. Previously exported comma-separated `audio_codes` can be supplied for replay.
- `request00.wav` is the stereo 48 kHz PCM24 source track at the native output gain.
- `generate.log` contains the native load, planner, diffusion, VAE and timing diagnostics.
- `run.json` records the command, engine and model pins, device, stage times, telemetry, measured WAV properties and any migration notices. The AMD sysfs samples measure whole-device use at 0.5-second intervals where available.

### Requests from the earlier music launcher

Existing copies of all three shipped templates are accepted. The previous component filenames select the shared bundle, including the 1.7B planner. A legacy `--device ROCm0` selects Vulkan device 0. Equal `seed` and `lm_seed` values use the same seed. For unequal values, keep the desired `seed` and remove `lm_seed`. Legacy `peak_clip: 0` uses the native PCM24 gain and records the change. For percentile normalization or mastering, process the retained WAV in an audio editor. The launcher reports unsupported custom fields before creating the destination.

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
