# Sound effects

Run these commands from the repository root after the [main setup](../README.md#sound-effects).

```bash
python3 scripts/audio.py sfx doctor
python3 scripts/audio.py sfx generate \
  'One short dry wooden knock, isolated' \
  --negative-prompt 'Music, speech, ambience, reverb' \
  --seconds 1.5 --seed 42 --steps 100 \
  --trim-silence --output outputs/knock.wav
python3 scripts/audio.py sfx generate --help
```

The output parent is created if necessary. The WAV and same-stem JSON must both be unused; existing assets are not overwritten. Each result is stereo 44.1 kHz PCM24. The Stable Audio Open snapshot is pinned in `sfx.py`; add `--offline` to require cached model files. Authentication uses the normal Hugging Face login.

`--seconds` is a generation target between one 44.1 kHz sample and 47 seconds. Default guidance is 7, steps 100, and seed 42. `--cpu-offload` reduces GPU memory pressure at a possible speed cost; it still requires GPU inference. `doctor` reports the actual Torch/ROCm device. PyTorch uses the name `cuda` for its HIP device API too.

## Edge silence

`--trim-silence` removes quiet leading and trailing frames after applying any protective peak attenuation. Defaults are an absolute -60 dBFS threshold and 20 ms of retained padding at each end:

```bash
python3 scripts/audio.py sfx generate 'A single metal clink' \
  --seconds 3 --seed 17 --trim-silence \
  --trim-threshold-db -45 --trim-padding-ms 15 \
  --output outputs/clink.wav
```

Detection uses the maximum absolute sample across stereo channels, so activity on either side is preserved. Interior pauses remain; the retained samples are not faded or otherwise altered by trimming. A higher threshold can cut quiet decays: choose it for the effect and listen. Silence or all-below-threshold audio fails instead of saving an empty clip. Trimming is opt-in and does not itself regenerate the model output.

The sidecar records requested and generated duration, saved `frames` and `output_seconds`, trim bounds/padding/removed times, seed, prompt, model revision, runtime versions and GPU provenance. `seconds` remains the target, so use `output_seconds` for the saved clip's length.

## Troubleshooting

A download 401/403 requires checking the Hugging Face account, token access and accepted model agreement. If the GPU is invisible, check `rocminfo`, device permissions and sandbox access. Keep the locked ROCm environment when diagnosing; the CLI sets `MIOPEN_FIND_MODE=FAST` unless already configured. Model terms are linked in [third-party notices](../THIRD_PARTY.md).
