---
name: local-music
description: Use when a user requests local instrumental music, songs with vocals or lyrics, music variations, or music-loop candidates using the installed audio.cpp Vulkan tools. Excludes short sound effects and playback-only debugging.
---

# Local Music

Generate music through the installed audio.cpp Vulkan launcher and its pinned ACE-Step Turbo bundle. Use the project's audio direction and asset conventions; this skill supplies local tool knowledge.

## Prepare the request

Use this skill's bundled `scripts/run.py` through Python; resolve its absolute path from the skill location. Installed symlinks find the checkout automatically. For a standalone skill copy, set `LOCAL_AUDIO_TOOLS_ROOT` to the checkout root. The `music/` directory there is the installation; use its request templates. Dependencies must already be installed as described in the checkout README.
Read relevant project instructions and an existing audio brief. Choose an absolute task-owned staging location and a fresh run directory. Copy the appropriate installation template into staging, then adapt that copy; leave the installation's templates unchanged.

| Request | Template under the installation | Lyrics |
|---|---|---|
| Instrumental | `requests/instrumental.json` | `[Instrumental]` |
| Song with singing | `requests/vocal.json` | User's text verbatim, or original lyrics you draft when requested |
| Instrumental loop | `requests/loop.json` | `[Instrumental]`; read [loop guidance](references/loops.md) before running |

Adapt the caption, duration, BPM, key, meter, language and seed. Keep `output_format` set to `wav24`. The bundle has one 1.7B semantic planner and takes one integer `seed` from 0 through 4294967295. Duration is a 10–600-second target, subject to model and memory limits. For a sung track, put the complete lyrics in the request, preserving supplied spelling, line breaks and section markers. If asked to write a song, draft original lyrics for it and save those lyrics with the request.

## Run locally

The bundled wrapper shares `/tmp/local-audio-radeon.lock` with SFX and voice generation:

```bash
python3 /absolute/path/to/local-music/scripts/run.py \
  /absolute/project/work/audio-candidates/request.json \
  /absolute/project/work/audio-candidates/run-001 --device Vulkan0
```

Replace the example skill-script path with this skill's actual path. `--dry-run` as the first argument inspects the command without inference. Run variations sequentially. Exit 75 means a cooperating audio job holds the lock: wait/retry later without stopping that job. A lock does not cover a known already-running unwrapped generation; let it finish first. The launcher uses local weights and an explicit GPU device. Normal music generation requires only standard-library Python; loop analysis has its own locked environment.

## Verify and deliver

Require successful exit and `run.json` status `passed`. The source track is **`request00.wav`**; retain `request.json`, the effective settings in `request0.json`, `run.json` and `generate.log` as provenance. audio.cpp logs planner timings and keeps generated semantic codes internal. Report measured duration from `run.json.audio.seconds`, not just the request. Include playable previews and settings locations; sung lyric fidelity and musical quality require listening.

Import selected assets or edit game playback only within the task's scope, following project conventions. Preserve original audio and provenance when converting or renaming; record the destination mapping/hash. Consult installation `README.md` or CLI `--help` for diagnostics and additional options. If a filesystem or device sandbox hides the skill link, checkout templates/runtime/models, Vulkan GPU, or `/tmp/local-audio-radeon.lock` (for example, path-not-found when running from another workspace), use the normal unsandboxed execution-permission mechanism rather than treating the tool as uninstalled. Diagnose failures before retrying, and keep the pinned engine/models intact during generation tasks.
