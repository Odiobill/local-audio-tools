# Instrumental loops

Start from a task-owned copy of `music/requests/loop.json` under the located checkout. Adapt its musical style to the project. Prompt for a steady pulse, recurring phrase/progression, stable instrumentation, and no intro/outro/fade. Lyrics must be `[Instrumental]`.

Choose a source longer than the desired loop. For eight bars of 4/4 near 120 BPM, use a 48-second source for several interior candidates; a 16-second source is insufficient. The nominal minimum is `(bars + 2) * beats_per_bar * 60 / bpm + crossfade_ms / 1000` seconds. Meter numerators 2, 3 and 4 are supported. Crossfade is 1–500 ms (default 100) and must be shorter than the loop period.

Append `--loop-bars 8` to the skill's normal locked generation command. Optionally append `--loop-crossfade-ms 100`. The output directory must be fresh, as for ordinary generation.

Loop mode additionally writes:

- `loop.wav`: the edited stereo 48 kHz PCM_24 asset, with exact sample-count period.
- `preview.wav`: three sample-identical repeats for checking the joins.
- `loop.json`: source hash/selection, beat analysis, crossfade, metrics and loop points.
- `loop.log`: CPU analysis output.

Use `loop.json.seconds`, `frames` and **`effective_loop_bpm`** when reporting or synchronizing the asset. The requested BPM and the global tempo estimate are different fields. No time stretching is applied: eight estimated bars around 120 BPM may be approximately 16 seconds rather than exactly 16.000. If exact grid timing is required, identify the remaining timing difference instead of claiming the current editor retimes it.

The exported loop starts at frame 0 and ends at **`loop_end_frame_exclusive`**. Source-selection offsets refer to the longer raw recording, not these exported playback points. The game engine can repeat the whole loop WAV; the preview is for listening. Beat phase/downbeats, harmonic matching and perceived seam quality remain estimates even when continuity metrics pass.

If processing an existing complete stereo PCM WAV, use the CPU-only postprocessor without generating a new source. Create a fresh destination directory, then run:

```bash
python3 /absolute/path/to/local-music/scripts/run.py --postprocess \
  /absolute/project/source.wav /absolute/project/work/new-loop \
  --bars 8 --bpm 120 --beats-per-bar 4 --crossfade-ms 100
```

This CPU-only step needs no GPU lock. Inspect the installed README if the loop environment is missing; ordinary music generation does not require it. The postprocessor refuses existing loop/preview/JSON filenames and rejects silent, truncated, too-short or untrackable sources.
