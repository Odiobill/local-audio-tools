# Working on Local Audio Tools

This repository contains three generators and their agent skills (Codex and Antigravity) backed by the same pinned audio.cpp Vulkan runtime. Keep model weights, environments, native engine checkouts/builds, credentials and generated media out of Git.

Use the root README for setup and CPU test commands. GPU inference is a separate host check and requires installed models plus Vulkan device access. Runtime and model pins live in `runtime/installation.json`. Do not download models or upgrade pinned dependencies as part of unrelated edits.

Use `python3 scripts/audio.py` for inference so SFX, music and voice share the GPU lock. Preserve same-stem SFX JSON and full music and dialogue run metadata when creating project assets. Output destinations must be task-owned and unused. Changes to another project's scenes/code or accepted assets require that project task's scope.

Skill sources are under `skills/`; installed links should refer back here. Keep their portable entry points and loop reference aligned with CLI behavior. Loop tests verify audio properties, not perceived musical quality. Retain explicit source/model pins and provenance when modifying setup or metadata.
