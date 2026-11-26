# Local Voice

Design a character from a written description, audition a line, and render a cast's dialogue to one 48 kHz mono PCM16 WAV. Each line is a separate take. A revision can reuse the performances you already like.

## Setup

Voice uses the same audio.cpp Vulkan executable as SFX and music, plus its own 2.96 GB VoxCPM2 Q8_0 model. From the repository root on Linux, install and verify the voice files with the shared setup tool.

```sh
python3 scripts/setup_audio.py --only voice
python3 scripts/setup_audio.py --only voice --verify-only
```

The verification command checks the installed files offline. A design audition exercises the GPU. Both `design` and `render` default to Vulkan device 0. On a multi-GPU host, add `--device N` to select a Vulkan device by index, for example `--device 1`. The renderer checks that both the language model and audio decoder use the selected GPU. On the tested RX 9060 XT, Mesa RADV supplies the driver. The launcher respects an existing `VK_DRIVER_FILES` or `VK_ICD_FILENAMES` setting. Exit 75 means another cooperating job holds the repository's GPU lock. See the [root README](../README.md) for host requirements and installation details.

## Design and audition

```sh
python3 scripts/audio.py voice design outputs/voices/rowan \
  --description 'A low baritone, slightly gravelly. Measured pace and dry humor.' \
  --seed 123 --text 'We can still catch the last ferry.'
```

Listen to `preview.wav`. Reuse `voice.json` in as many scenes as needed. The profile contains the design description and seed. A fixed profile guides each new performance, and the voice can vary across lines. Each design run also saves the audition text, model settings, backend, timing and WAV hash in its manifest.

## Render and revise

[The Last Ferry](requests/ferry.json) is a complete two-character scene in the same format as the trial. Copy it into the project's staging directory before editing it.

```sh
mkdir -p outputs/ferry
cp voice/requests/ferry.json outputs/ferry/scene.json
python3 scripts/audio.py voice render outputs/ferry/scene.json outputs/ferry/v1
cp outputs/ferry/scene.json outputs/ferry/revised.json
# Edit the third line in revised.json, then render the new version.
python3 scripts/audio.py voice render outputs/ferry/revised.json outputs/ferry/v2 --reuse outputs/ferry/v1
```

In this example, setting the `rowan` entry under `voices` to `"../voices/rowan/voice.json"` assigns the auditioned voice. Paths resolve from the input scene's directory. Inline profiles use the same `description` and `seed` fields. Saved runs contain a self-contained `scene.json` with all profiles expanded.

| Scene field | Meaning |
|---|---|
| `voices` | Map speaker names to a profile object or a path to a profile JSON file. |
| `lines` | Ordered array. Each entry requires `speaker` and `text`. |
| `id` on a line | Optional unique, stable name. Give repeated lines distinct IDs to preserve the intended take after reordering. |
| `direction`, `seed` on a line | Optional delivery note or seed override for an individual performance. Seeds are integers from 0 to 2147483647. |
| `pause_after_ms` on a line | Silence after this line, including after the final line if specified. Defaults to zero, up to 10000 ms. |
| `title`, `max_steps` | Optional scene title and per-line decode ceiling. The trial default is 100 steps (about 16 seconds). Split a long line or raise the ceiling, up to 2000. The engine may stop sooner. |

`--reuse` accepts completed audio.cpp runs and earlier VoxCPM2 renders. When the speaker, effective profile, and text match, it verifies the prior WAV's SHA-256 and copies that performance byte for byte. The per-take synthesis record retains the engine, model, device and settings used to create it. Changing `--device` during a revision assigns new takes to that GPU. Reused takes retain their original device. An edited line uses the currently installed engine and can sound different from an older take.

The guidance scale and diffusion step count must match. Increasing the decode ceiling preserves previously completed short takes. Position and pauses affect assembly only. For identical lines without IDs, the tool matches previous takes in occurrence order. Omit `--reuse` to generate every performance afresh.

Each run requires an unused output directory. A successful render writes the following files.

- `dialogue.wav` contains the complete dialogue with sample-exact pauses.
- `lines/01.wav`, `lines/02.wav`, and subsequent files contain the individual takes. Newly synthesized takes also have native engine logs.
- `scene.json` saves the resolved voices and lines. `manifest.json` records model and engine provenance, per-take hashes, reuse status, timing and the final WAV hash. Frame offsets start at zero, and each end frame is exclusive.

Keep the complete run to revise it later. CPU regression tests run with `python3 -m unittest discover -s tests -v` and require only the Python standard library.
