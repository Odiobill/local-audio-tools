# Third-party software and models

The wrapper scripts, audio processing, documentation and skills in this repository use the MIT license. The shared runtime and model downloads retain their upstream terms. Keep the upstream notices when redistributing a binary or weights.

| Component | Use and upstream terms |
|---|---|
| audio.cpp v0.9.6 | Shared Linux x86-64 Vulkan release. Includes GGML and other dependencies with their respective notices. [Release](https://github.com/0xShug0/audio.cpp/releases/tag/v0.9.6) · [Apache-2.0 license](https://github.com/0xShug0/audio.cpp/blob/04a37f2e80ff2dbcdd84cc67848a970bd02a73e0/LICENSE) |
| Stable Audio Open 1.0 | SFX checkpoint and its matching encoder and tokenizer. Gated download under the Stability AI model agreement. [Model card and access terms](https://huggingface.co/stabilityai/stable-audio-open-1.0/tree/f21265c1e2710b3bd2386596943f0007f55f802e) |
| ACE-Step 1.5 Turbo | Music model, bundled planner, text encoder and VAE. [ACE-Step model card and MIT license](https://huggingface.co/ACE-Step/Ace-Step1.5) · [Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) · [Pinned audio.cpp GGUF distribution](https://huggingface.co/audio-cpp/audio.cpp-gguf/tree/dac3915042a8ddfbb79f87b108214fda57e4b753/ACE-Step1.5-GGUF/turbo) |
| VoxCPM2 | Text-designed dialogue, using the single Q8_0 package. [OpenBMB model card and Apache-2.0 license](https://huggingface.co/openbmb/VoxCPM2) · [Pinned GGUF distribution](https://huggingface.co/audio-cpp/audio.cpp-gguf/tree/dac3915042a8ddfbb79f87b108214fda57e4b753/VoxCPM2-GGUF) |

Engine and model URLs, revisions, filenames and checksums are pinned in [runtime/installation.json](runtime/installation.json). CPU audio processing uses NumPy, SciPy, Librosa and SoundFile with their own licenses. See the [Python dependency lock](music/loop-tools/uv.lock). Generated assets are subject to applicable model terms.
