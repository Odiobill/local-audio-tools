# Music setup on Linux with ROCm

Run from the repository root. Prerequisites and tested hardware are in the root README. Model and engine pins live in `music/installation.json`.

## Native engine

Clone into a new `music/engine` directory. If it already exists, inspect its commit and local changes before changing it; these commands describe a fresh installation.

```bash
git clone https://github.com/ServeurpersoCom/acestep.cpp music/engine
git -C music/engine checkout --detach 07abf07da3a9c1c45bd85aabed401644f8eb7c72
git -C music/engine submodule update --init --recursive
cmake -S music/engine -B music/build-hip -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=/opt/rocm/llvm/bin/clang \
  -DCMAKE_CXX_COMPILER=/opt/rocm/llvm/bin/clang++ \
  -DCMAKE_HIP_COMPILER=/opt/rocm/llvm/bin/clang++ \
  -DCMAKE_HIP_ARCHITECTURES=gfx1200 \
  -DCMAKE_PREFIX_PATH=/opt/rocm \
  -DGGML_HIP=ON -DGGML_CUDA=OFF -DGGML_VULKAN=OFF \
  -DGGML_BUILD_TESTS=OFF -DGGML_BUILD_EXAMPLES=OFF
cmake --build music/build-hip --target ace-lm ace-synth -j 4
```

Adjust the ROCm prefix/compiler locations and HIP architecture for your system. The published configuration is the one tested on the RX 9060 XT; it is not a general GPU compatibility guarantee. The pinned GGML submodule is `210138933b22221ced02943b7b6e4308610ab530`.

## Models

The pinned four-file set uses about 8.13 GB of disk space, plus download cache and working space. Downloads use Hugging Face's normal cache/authentication mechanism. Read the linked model licenses before downloading (see `THIRD_PARTY.md`).

```bash
uv run --no-project --python 3.12 --with huggingface-hub==2.4.0 \
  python music/download_models.py
uv run --no-project --python 3.12 python music/download_models.py --verify-only
```

The downloader checks size and SHA-256 against `music/installation.json`, then writes a local manifest. Generation uses these files offline. Python ML packages are not required for native music inference.

## Loops and first run

```bash
uv sync --project music/loop-tools --python 3.12 --frozen
mkdir -p outputs
python3 scripts/audio.py music music/requests/loop.json outputs/loop-001 --loop-bars 8
```

The default device is explicitly `ROCm0`. A missing selected device should be diagnosed instead of silently choosing CPU. Some operations may still run on CPU within the native backend. Model quality, lyrics, phrase structure and loop seam quality require listening.

For a host GPU access failure, check `rocminfo` and device permissions first. A sandbox can hide GPU device nodes even when generation works from a host terminal. Do not use `HSA_OVERRIDE_GFX_VERSION` to disguise this tested GPU's architecture.
