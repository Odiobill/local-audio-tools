---
name: local-voice
description: Use when a user requests synthetic speaking voices, character voice auditions, line revisions, or scripted spoken dialogue/voice-over rendered to a local WAV with VoxCPM2 on Vulkan. Excludes singing, sound effects, and cloning from recordings.
---

Use the bundled `scripts/run.py` via its absolute path. It resolves the checkout through its installed symlink. For a standalone skill copy, set `LOCAL_AUDIO_TOOLS_ROOT` to the installed checkout. Voice, SFX and music share the audio.cpp Vulkan runtime and GPU lock. Design and render default to device 0. Use `--device N` to put new takes on another Vulkan device. Exit 75 means another cooperating job holds the lock. Wait and retry.

**Design a voice.** Describe the vocal register, pacing, accent, and delivery. Use a short line from the actual scene to audition it. Each output directory must be new and task-owned.

```sh
python3 /absolute/path/to/local-voice/scripts/run.py design /project/work/voices/pilot \
  --description "Low alto, deliberate pace, lightly amused." --seed 73 \
  --text "You might want to hold on."
```

Play `preview.wav` and keep `voice.json` for later scenes. A profile stores a description and seed. Listen for consistency across separate lines.

**Render a scene.** Save a JSON script with named voices and ordered lines. A voice may be a profile path relative to the scene or an inline object. The following scene assumes it is saved in `/project/work/`.

```json
{
  "voices": {
    "pilot": "voices/pilot/voice.json",
    "passenger": {"description": "Bright tenor, slightly nervous.", "seed": 108}
  },
  "lines": [
    {"id": "warning", "speaker": "pilot", "text": "You might want to hold on.", "pause_after_ms": 180},
    {"id": "reply", "speaker": "passenger", "text": "To what?"}
  ]
}
```

```sh
python3 /absolute/path/to/local-voice/scripts/run.py render /project/work/scene.json /project/work/take-01
python3 /absolute/path/to/local-voice/scripts/run.py render /project/work/revised.json /project/work/take-02 --reuse /project/work/take-01
```

For a revision, edit a copy of the scene. Keep line IDs stable, especially for repeated lines. Use a line's `direction` or optional `seed` to request a different delivery. Text and performance edits regenerate the affected takes. Pauses and ordering change assembly. Voice profile edits affect that speaker across the scene.

Return the playable `dialogue.wav`. Preserve `scene.json`, `manifest.json`, and `lines/` so the next edit can reuse the takes. The manifest records each take's engine and model, checksum, reuse status and frame positions. Earlier VoxCPM2 runs can supply accepted WAVs for unchanged lines. Audition regenerated lines alongside them to check voice continuity. Output is mono 48 kHz PCM16. Use the checkout's `voice/README.md` for installation and format details. Keep source, runs and accepted project assets separate according to the project's instructions. If a filesystem or device sandbox hides the skill link, checkout runtime/models, Vulkan GPU, or `/tmp/local-audio-radeon.lock` (for example, path-not-found when running from another workspace), use the normal unsandboxed execution-permission mechanism rather than treating the tool as uninstalled.
