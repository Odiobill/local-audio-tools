# Local Audio Tools

Generate sound effects, songs, instrumental loops and editable spoken dialogue locally. The three CLIs and their agent skills (Codex and Antigravity) share one **audio.cpp v0.9.6 Vulkan installation** and a GPU lock. Each generator has its own pinned model.

| Tool | Model | Output |
|---|---|---|
| Sound effects | Stable Audio Open 1.0 | 44.1 kHz stereo PCM24 WAV, optional edge trimming and same-stem JSON |
| Music and vocals | ACE-Step 1.5 Turbo Q8_0 with a 1.7B planner | 48 kHz stereo PCM24 WAV, request, settings and logs. Loop mode also exports a sample-exact loop and a three-repeat preview |
| Voice | VoxCPM2 Q8_0 | Text-designed characters, editable line takes and one 48 kHz mono dialogue WAV |

## Setup

The pinned binary targets **x86-64 Linux**. Install a hardware Vulkan driver and loader, Python 3.12 or newer, util-linux (`flock`), GNU coreutils, and `uv` for the CPU audio dependencies. The release binary requires glibc 2.43 or newer, libstdc++ providing `GLIBCXX_3.4.32`, and libgomp. Setup checks that the binary starts before downloading models. The host process needs access to its GPU render device. The three generators have been tested on an AMD Radeon RX 9060 XT 16 GB with Mesa RADV on CachyOS.

```sh
git clone https://github.com/Odiobill/local-audio-tools.git
cd local-audio-tools
uv sync --project music/loop-tools --python 3.12 --frozen
python3 scripts/setup_audio.py
```

Before installing SFX, accept the Stable Audio Open access agreement in your Hugging Face account and authenticate with `hf auth login`, or supply `HF_TOKEN` in the process environment. The installer reads the existing Hugging Face token store. The music and voice packages are public. [Stable Audio Open model and access](https://huggingface.co/stabilityai/stable-audio-open-1.0)

The installer verifies the official release archive, its extracted files and each model against the pinned SHA-256 digests. It installs one runtime and roughly 14.4 GB of model data under `runtime/local/`. Generation runs offline. Install a single workflow with `python3 scripts/setup_audio.py --only voice`, `--only music`, or `--only sfx`. Re-running setup reuses verified files. The small Python environment above provides SFX formatting and music-loop analysis. [Runtime and model pins](runtime/installation.json)

```sh
python3 scripts/setup_audio.py --verify-only
python3 scripts/audio.py sfx doctor
```

The first command checks installation integrity offline. The doctor renders a short disposable effect and checks that the model components used the selected Vulkan GPU. To install from a local mirror, use `--from-dir /path/to/mirror` with the pinned release archive named `runtime.tar.gz` and model files under `models/{sfx,music,voice}/` using the local filenames in the pin file. All paths supplied to the generation commands below resolve from your working directory.

## Generate audio

```sh
mkdir -p outputs
python3 scripts/audio.py sfx generate 'A metal latch clicks shut' \
  --seconds 2 --seed 42 --trim-silence --output outputs/latch.wav
python3 scripts/audio.py music music/requests/vocal.json outputs/song-001
python3 scripts/audio.py music music/requests/instrumental.json outputs/track-001
python3 scripts/audio.py music music/requests/loop.json outputs/loop-001 --loop-bars 8
python3 scripts/audio.py voice design outputs/dispatcher --description 'Calm, resonant alto' --seed 18
python3 scripts/audio.py voice render voice/requests/ferry.json outputs/ferry-01
```

Edit a copy of the dialogue script, then run `python3 scripts/audio.py voice render edited.json outputs/ferry-02 --reuse outputs/ferry-01`. Unchanged takes retain their PCM and provenance. The output directory contains the individual takes, manifest and complete `dialogue.wav`. For music, edit a copy of a request template and use a new output directory. Keep the metadata with generated assets. [SFX options](sfx/README.md) · [Music and loops](music/README.md) · [Dialogue and revision](voice/README.md)

On a multi-GPU host, pass `--device N` to SFX generation, music generation, or voice design/render to select the Vulkan adapter. GPU commands use the shared `/tmp/local-audio-radeon.lock` for compatibility with existing callers. Exit 75 means a cooperating job is busy. The standalone `loop` command processes an existing WAV on CPU. Use `python3 scripts/audio.py --dry-run sfx generate ...` to inspect the launch command.

## Migrating an existing installation

Run the setup above from your existing checkout and verify the three workflows before retiring the old installations. The new inference paths are independent of the SFX PyTorch environment, the music HIP build and the voice-specific Vulkan build. Existing accepted audio can stay in place. Older shipped music templates are accepted with the new 1.7B planner, and voice revisions can reuse accepted takes from the previous engine. The music guide lists compatibility details for custom requests.

## Agent skills (Codex and Antigravity)

Install the skills as symlinks into the shared user skill directory (`~/.agents/skills`), which both Codex and Antigravity discover automatically across all workspaces:

```bash
python3 scripts/install_skills.py
```

If copies already exist, use `--replace` to move them into `work/skill-backups/` before linking. `--skills-dir /path/to/skills` selects another discovery directory (for example `~/.gemini/config/skills` for an Antigravity-only installation). Keep this checkout at its installed location; reinstall the links after moving it. Restart Codex if newly linked skills are not visible in the current chat; Antigravity picks them up automatically.

Example requests include “Use `$local-sfx` to generate three dry sci-fi button clicks,” “Use `$local-music` to create an eight-bar exploration loop,” and “Use `$local-voice` to revise the pilot’s second line and export the dialogue.” In Antigravity, you can ask in natural language (the skill descriptions trigger automatically) or mention `local-sfx`, `local-music`, or `local-voice` by name. Skills preserve project conventions and provenance; importing assets into a game remains part of the requested project task.

The linked skills find the checkout through their own real paths. If installing a skill as a standalone **copy**, set `LOCAL_AUDIO_TOOLS_ROOT` to the absolute path of this checkout in the environment used by the agent. The tools must still be installed separately.

When running from **another project workspace** inside a terminal sandbox (such as Antigravity's default sandbox), the sandbox mounts only the active workspace and hides `~/.agents/skills/` and this checkout's runtime/models. Allow the agent to run the skill's `scripts/run.py` command outside the sandbox when prompted so it can reach this installation, the Vulkan GPU, and the shared `/tmp/local-audio-radeon.lock` host lock.

## Tests

CPU checks need no model downloads or Torch. The loop environment supplies NumPy and the DSP dependencies used by the audio tests:

```bash
uv sync --project music/loop-tools --python 3.12 --frozen
music/loop-tools/.venv/bin/python -m unittest discover -s sfx -v
music/loop-tools/.venv/bin/python -m unittest discover -s music -v
python3 -m unittest discover -s tests -v
```

GitHub Actions runs these CPU tests. They verify validation, audio trimming, loop processing, voice revisions, dialogue assembly and portable commands; they do not test GPU inference or establish perceived audio quality.

## License

[MIT](LICENSE) covers the source, documentation and skills authored in this repository. Engines, libraries and models retain their own licenses; see [third-party notices](THIRD_PARTY.md). This repository's MIT license does not relicense downloaded model weights or automatically determine the terms for generated audio.
