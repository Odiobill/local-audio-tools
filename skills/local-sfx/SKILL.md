---
name: local-sfx
description: Use when a user requests new local sound effects or effect variations for a game, video, app, or other project using the installed audio.cpp Vulkan tools. Excludes music or songs and playback-only debugging.
---

# Local SFX

Generate sound-effect candidates with the installed Stable Audio Open 1.0 model on audio.cpp Vulkan. Follow the project's audio brief.

## Project and output

Read applicable project instructions and any existing audio brief or asset conventions. Use an absolute, task-owned staging destination under the project or an agreed scratch area. Keep each WAV with its same-stem JSON; choose unused names. Generate candidates without changing scenes, code, import settings or accepted assets unless the task includes integration.

## Installed command

Use the bundled `scripts/run.py` through Python, resolving its absolute path from this skill's location. It finds the checkout through installed symlinks. If this skill was copied separately, set `LOCAL_AUDIO_TOOLS_ROOT` to the checkout root. The dependencies must already be installed; see the checkout README.

The wrapper takes the shared `/tmp/local-audio-radeon.lock` for SFX, music and voice. Run variations sequentially. Exit 75 means another cooperating job holds the GPU: leave it running and wait/retry. Defer for known already-running unwrapped generations too; do not stop another task's job.

```bash
python3 /absolute/path/to/local-sfx/scripts/run.py generate \
  'One short dry tyre impact against a concrete kerb, isolated, rapid decay' \
  --negative-prompt 'Music, speech, ambience, reverb, repeated impacts' \
  --seconds 1.2 --seed 11 --steps 100 --offline \
  --output /absolute/project/work/audio-candidates/kerb-11.wav
```

Replace the example skill-script path with the real path of this skill, and adapt the prompt and destination. Use `scripts/run.py --help` for options or `--dry-run` before the subcommand to inspect the launcher. `--seconds` supports one 44.1 kHz frame through 47 seconds. The DPM++ 3M SDE sampler uses the pinned native Open 1.0 weights locally. Generation always runs offline. Vary seeds for alternatives and audition the results, since levels can differ. Output is stereo 44.1 kHz PCM24. Preserve the original when a project needs a downstream conversion.

For edge-silence removal, add `--trim-silence`. Defaults are -60 dBFS and 20 ms retained padding per side; adjust `--trim-threshold-db` and `--trim-padding-ms` when needed. Internal pauses remain. `seconds` is the generation target; `output_seconds` and `trim_silence` describe the saved clip.

## Verify and hand over

Require successful exit and both output files. Check saved duration (`output_seconds`, or `frames / sample_rate` for older files), non-silence and the recorded Vulkan GPU placements. Compare the prompt and seed to the task. Provide playable previews plus the settings/provenance locations. Describe sonic fit as a listening judgment, not something waveform checks prove. If assets are imported, follow project conventions, preserve provenance and record source-to-destination mapping/hash when renamed or processed.

If a filesystem or device sandbox hides the skill link, checkout runtime/models, Vulkan GPU, or `/tmp/local-audio-radeon.lock` (for example, path-not-found when running from another workspace), use the normal unsandboxed execution-permission mechanism rather than treating the tool as uninstalled. Use `doctor` for an offline GPU smoke render. For missing models, authorization or dependencies, report the specific problem and consult the repository setup.
