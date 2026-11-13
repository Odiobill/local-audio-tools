# Local Audio Tools

CLI tools and Codex skills for generating sound effects, instrumental music, songs, and music-loop candidates locally on an AMD GPU.

- **SFX:** Stable Audio Open 1.0 through Diffusers/PyTorch ROCm. Stereo 44.1 kHz PCM24 WAV with a JSON sidecar; optional leading/trailing silence trimming.
- **Music and vocals:** ACE-Step 1.5 through a pinned `acestep.cpp` HIP build. Stereo 48 kHz PCM24 WAV, request files, logs and generation metadata.
- **Instrumental loops:** CPU beat analysis and a short crossfade; sample-exact loop boundaries plus a three-repeat listening preview. Tempo follows the generated performance; no time stretching.
- **Codex skills:** `local-sfx` and `local-music`, with portable entry points and a shared GPU lock.

Tested on CachyOS Linux, Radeon RX 9060 XT 16 GB (`gfx1200`), ROCm 7.2.4 and Python 3.12. Other hardware and platforms have not been validated. The repository contains source and dependency locks; models, native engine checkout, builds, environments and generated audio are downloaded or created locally.

## Setup

Prerequisites: Linux, a working ROCm installation with GPU access (`rocminfo`, `/dev/kfd`, `/dev/dri/render*`), Python 3.11 or newer for launcher commands, Git, CMake, Ninja, ROCm Clang, `uv`, `flock` (util-linux), and libsndfile. Install system packages using your distribution's instructions.

```bash
git clone https://github.com/Odiobill/local-audio-tools.git
cd local-audio-tools
```

Commands below run from the repository root. Relative request/output paths resolve from the current working directory; absolute paths are useful when invoking these tools from another project.

### Sound effects

```bash
uv sync --project sfx --python 3.12 --frozen
uv tool run --from huggingface-hub hf auth login
python3 scripts/audio.py sfx doctor
mkdir -p outputs
python3 scripts/audio.py sfx generate \
  'A metal latch clicks shut, clear isolated sound effect' \
  --negative-prompt 'Music, speech, background ambience' \
  --seconds 2 --seed 42 --trim-silence --output outputs/latch.wav
```

Accept the [Stable Audio Open model access agreement](https://huggingface.co/stabilityai/stable-audio-open-1.0) in the same Hugging Face account first. The first generation downloads the pinned model snapshot using your existing Hugging Face login. Tokens belong in the Hugging Face credential store, never in source or request files. Add `--offline` after the model is cached. See [SFX options](sfx/README.md).

### Music, songs and loops

[Build the pinned native engine and download the verified models](docs/music-setup.md). For loops, also install the small CPU analysis environment:

```bash
uv sync --project music/loop-tools --python 3.12 --frozen
python3 scripts/audio.py music music/requests/instrumental.json outputs/track-001
python3 scripts/audio.py music music/requests/vocal.json outputs/song-001
python3 scripts/audio.py music music/requests/loop.json outputs/loop-001 --loop-bars 8
```

Each music destination must be new. Copy a request template into your project's staging area and edit that copy for your audio brief. `request00.wav` is the generated source; loop mode additionally saves `loop.wav`, `preview.wav` and `loop.json`. Keep metadata with the audio. See [music and loop details](music/README.md).

GPU commands through `scripts/audio.py` use `/tmp/local-audio-radeon.lock`. Exit 75 means another cooperating job is running; wait and retry. This does not detect jobs started directly without the wrapper. CPU-only `loop` processing takes no GPU lock. Use `python3 scripts/audio.py --dry-run sfx generate ...` to inspect the command without running inference.

## Codex skills

Install the two skills as links into the standard user skill directory:

```bash
python3 scripts/install_skills.py
```

If copies already exist, use `--replace` to move them into `work/skill-backups/` before linking. `--skills-dir /path/to/skills` selects another discovery directory. Restart Codex if the skills are not visible in the current chat. Keep this checkout at its installed location; reinstall the links after moving it.

For example: “Use $local-sfx to generate three dry sci-fi button clicks in this project's audio staging directory” or “Use $local-music to create an eight-bar exploration loop candidate.” Skills preserve project conventions and provenance; importing assets into a game remains part of the requested project task.

The linked skills find the checkout through their own real paths. If installing a skill as a standalone **copy**, set `LOCAL_AUDIO_TOOLS_ROOT` to the absolute path of this checkout in the environment used by Codex. The tools must still be installed separately.

## Tests

CPU checks need no model downloads or Torch. The loop environment supplies NumPy and the DSP dependencies used by the audio tests:

```bash
uv sync --project music/loop-tools --python 3.12 --frozen
music/loop-tools/.venv/bin/python -m unittest discover -s sfx -v
music/loop-tools/.venv/bin/python -m unittest discover -s music -v
python3 -m unittest discover -s tests -v
```

GitHub Actions runs these CPU tests. They verify validation, audio trimming, loop processing and portable commands; they do not test GPU inference or establish perceived audio quality.

## License

[MIT](LICENSE) covers the source, documentation and skills authored in this repository. Engines, libraries and models retain their own licenses; see [third-party notices](THIRD_PARTY.md). This repository's MIT license does not relicense downloaded model weights or automatically determine the terms for generated audio.
