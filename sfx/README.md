# Sound effects

From the repository root, install the shared audio.cpp Vulkan release, the pinned Stable Audio Open 1.0 checkpoint and the CPU packages used to write and trim WAVs.

```bash
python3 scripts/setup_audio.py --only sfx
uv sync --project music/loop-tools --python 3.12 --frozen
python3 scripts/audio.py sfx doctor
python3 scripts/audio.py sfx generate \
  'One short dry wooden knock, isolated' \
  --negative-prompt 'Music, speech, ambience, reverb' \
  --seconds 1.5 --seed 42 --steps 50 --offline \
  --trim-silence --output outputs/knock.wav
python3 scripts/audio.py sfx generate --help
```

Model installation requires access to the original gated Stability AI checkpoint. Accept its agreement in your own Hugging Face account and use that account for setup. Generation and the doctor check use local files only. `--offline` is accepted for compatibility. An optional `--revision` must match the installed pin. To verify the installation, run `python3 scripts/setup_audio.py --only sfx --verify-only`. [Model access](https://huggingface.co/stabilityai/stable-audio-open-1.0) · [Model and runtime licenses](../THIRD_PARTY.md)

The generator uses the audio.cpp Foundation implementation, the DPM++ 3M SDE sampler and f16 weights. The defaults are 100 diffusion steps, guidance 7, seed 42 and device 0. Use `--device N` to select another Vulkan GPU. The doctor runs a disposable model inference and verifies the T5-base, RF-DiT and Oobleck weight buffers on the selected device. Former Diffusers seeds can yield different sounds with this sampler. The Vulkan runtime does not support the former `--cpu-offload` option.

The CLI generates one prompt per call. It passes vertical bars in either prompt to the native engine as commas because the engine reserves vertical bars for batch prompts. The sidecar keeps both the original text and native arguments.

The duration range is one 44.1 kHz frame through 47 seconds. The wrapper reads the native stereo float render, slices to the requested frame count and attenuates peaks above 0.98 before writing stereo PCM24. Audio.cpp's Foundation decoder itself clamps samples to ±1. The wrapper leaves quieter material at its generated level. Both the WAV and its same-stem JSON require unused names.

## Edge silence

`--trim-silence` removes leading and trailing quiet frames after peak attenuation. Defaults are an absolute −60 dBFS threshold and 20 ms of retained padding at each end.

```bash
python3 scripts/audio.py sfx generate 'A single metal clink' \
  --seconds 3 --seed 17 --trim-silence \
  --trim-threshold-db -45 --trim-padding-ms 15 \
  --output outputs/clink.wav
```

Detection uses the maximum absolute sample across stereo channels, preserving activity on either side and interior pauses. Choose the threshold by listening to the decay. Fully silent output and output entirely below the requested trim threshold fail validation.

The sidecar records the prompts, requested duration, seed, steps, guidance, sampler, installed engine and model hashes, selected device, verified component placements, generation and total native times, output checksum and audio measurements. `seconds` is the requested duration. `frames` and `output_seconds` describe the saved clip, and `trim_silence` gives the retained range.

## Troubleshooting

For a download 401 or 403, check model access and the login used during setup. If the doctor cannot find the GPU, check the Vulkan ICD and read/write access to the render device under `/dev/dri`. Return code 75 means another cooperating audio job holds the shared GPU lock. Retry after it finishes.
