---
name: local-sfx
description: Use when a user requests new local sound effects or effect variations for a game, video, app, or other project using the installed Radeon audio tools. Excludes music or songs and playback-only debugging.
---

# Local SFX

Generate sound-effect candidates with the installed Stable Audio Open CLI. Adapt to the project's audio brief; this skill supplies machine/tool knowledge, not a game's sound direction.

## Project and output

Read applicable project instructions and any existing audio brief or asset conventions. Use an absolute, task-owned staging destination under the project or an agreed scratch area. Keep each WAV with its same-stem JSON; choose unused names. Generate candidates without changing scenes, code, import settings or accepted assets unless the task includes integration.

## Installed command

Use the bundled `scripts/run.py` through Python, resolving its absolute path from this skill's location. It finds the checkout through installed symlinks. If this skill was copied separately, set `LOCAL_AUDIO_TOOLS_ROOT` to the checkout root. The dependencies must already be installed; see the checkout README.

The wrapper takes the shared `/tmp/local-audio-radeon.lock` for SFX and music. Run variations sequentially. Exit 75 means another cooperating job holds the GPU: leave it running and wait/retry. Defer for known already-running unwrapped generations too; do not stop another task's job.

```bash
python3 /absolute/path/to/local-sfx/scripts/run.py generate \
  'One short dry tyre impact against a concrete kerb, isolated, rapid decay' \
  --negative-prompt 'Music, speech, ambience, reverb, repeated impacts' \
  --seconds 1.2 --seed 11 --steps 100 --offline \
  --output /absolute/project/work/audio-candidates/kerb-11.wav
```

Replace the example skill-script path with the real path of this skill, and adapt the prompt and destination. Use `scripts/run.py --help` for CLI options or `--dry-run` before the subcommand to inspect paths without inference. `--seconds` supports one sample at 44.1 kHz through 47 seconds. Choose duration for the effect; vary seeds for requested alternatives. `--offline` uses cached weights. The CLI already pins its model snapshot and defaults MIOpen to FAST: retain that working environment. Output is stereo 44.1 kHz PCM_24; spatial mono or other game formats require an explicit downstream conversion, preserving the original.

For edge-silence removal, add `--trim-silence`. Defaults are -60 dBFS and 20 ms retained padding per side; adjust `--trim-threshold-db` and `--trim-padding-ms` when needed. Internal pauses remain. `seconds` is the generation target; `output_seconds` and `trim_silence` describe the saved clip.

## Verify and hand over

Require successful exit and both output files. Check saved duration (`output_seconds`, or `frames / sample_rate` for older files), non-silence and GPU metadata; compare the prompt and seed to the task. Provide playable previews plus the settings/provenance locations. Describe sonic fit as a listening judgment, not something waveform checks prove. If assets are imported, follow project conventions, preserve provenance and record source-to-destination mapping/hash when renamed or processed.

Use the normal execution-permission mechanism if GPU devices are hidden by a sandbox; this skill does not grant access. Diagnose a failed run before retrying. For missing models, authorization or dependencies, report the specific problem and consult the existing setup; do not silently switch to CPU or upgrade/reinstall the pinned stack during an asset-generation task.
