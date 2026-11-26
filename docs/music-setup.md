# Music setup on Linux with Vulkan

Run these commands from the repository root. The shared installer downloads the pinned audio.cpp Linux Vulkan release and the 6.19 GB ACE-Step 1.5 Turbo Q8 GGUF bundle, which includes the 1.7B planner, text encoder and stereo VAE. The model runs locally after installation. Check the [third-party notices](../THIRD_PARTY.md) for source and license information.

```bash
python3 scripts/setup_audio.py --only music
python3 scripts/setup_audio.py --only music --verify-only
python3 scripts/audio.py music music/requests/instrumental.json outputs/track-001
```

Use a fresh output directory for each render. Ordinary music and song generation need standard-library Python, the shared runtime and a working Vulkan driver. The CPU loop editor also needs the locked DSP environment.

```bash
uv sync --project music/loop-tools --python 3.12 --frozen
python3 scripts/audio.py music music/requests/loop.json outputs/loop-001 --loop-bars 8
```

The default GPU is Vulkan device 0. Select another with `--device N`. If the host cannot enumerate the GPU, check the installed Vulkan ICD and access to `/dev/dri/renderD*` in the process environment. Planner prompt prefill uses CPU, while the planner decode, text encoder, diffusion model and VAE use Vulkan on the tested Radeon RX 9060 XT. See the [music guide](../music/README.md) for request and output formats.
