# Third-party engines, libraries and models

Our MIT license covers the original wrapper scripts, audio postprocessing, tests, documentation and skills in this repository. External sources and model weights are not vendored or relicensed here.

| Component | Source and license | How it is used |
|---|---|---|
| Stable Audio Open 1.0 | [Model card and access agreement](https://huggingface.co/stabilityai/stable-audio-open-1.0), `stable-audio-community` | Gated download to the user's Hugging Face cache; review the model's own terms for your intended use |
| Diffusers | [Apache-2.0](https://github.com/huggingface/diffusers/blob/main/LICENSE) | SFX inference dependency |
| acestep.cpp | [MIT](https://github.com/ServeurpersoCom/acestep.cpp/blob/07abf07da3a9c1c45bd85aabed401644f8eb7c72/LICENSE) | Separately cloned native engine; preserve its bundled notices |
| GGML | [MIT](https://github.com/ggml-org/ggml/blob/210138933b22221ced02943b7b6e4308610ab530/LICENSE) | Native engine submodule; preserve upstream notices |
| ACE-Step 1.5 | [Model card, MIT](https://huggingface.co/ACE-Step/Ace-Step1.5) | Music model family |
| ACE-Step 1.5 GGUF distribution | [Model card, labeled MIT](https://huggingface.co/Serveurperso/ACE-Step-1.5-GGUF) | Four pinned files downloaded separately; component upstream terms still apply |
| Qwen3-Embedding-0.6B | [Upstream model card, Apache-2.0](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | Text embedding component, distributed here only by reference to its separately downloaded GGUF conversion |

Dependency lockfiles record the installed Python distributions. Each library retains its own license (including PyTorch, Transformers, NumPy, SciPy, Librosa and SoundFile). The ROCm installation and system packages remain separately installed dependencies.

Model and source revisions, filenames and checksums are recorded in `sfx/sfx.py`, dependency lockfiles and `music/installation.json`. Retain metadata with generated assets. Generated audio is not included in this repository, and our source-code license does not by itself settle rights or license conditions for generated assets.
