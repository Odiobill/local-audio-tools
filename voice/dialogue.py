#!/usr/bin/env python3
"""Design character voices and render editable dialogue with local VoxCPM2/Vulkan."""
import argparse
from collections import defaultdict, deque
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "scripts"))
import audio_runtime
from audio_runtime import digest

RATE = 48000
DEFAULT_STEPS = 100
FRAMES_PER_STEP = 7680  # 6.25 latent patches per second at 48 kHz.


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def runtime_settings(device=0):
    integer(device, "Vulkan device index", 0, 2**31 - 1)
    return {**audio_runtime.provenance("voice"), "family": "voxcpm2", "task": "tts", "mode": "offline",
            "device": "vulkan", "device_index": device, "threads": 4, "sample_format": "pcm16",
            "cfg": 2.0, "timesteps": 10, "max_steps": DEFAULT_STEPS}


def fields(value, allowed, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    extra = value.keys() - allowed
    if extra:
        raise ValueError(f"Unknown {label} field(s): {', '.join(sorted(extra))}")
    return value


def text_value(value, label):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be nonblank text without NUL characters")
    return value.strip()


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer from {low} to {high}")
    return value


def profile(value):
    fields(value, {"description", "seed"}, "voice profile")
    return {"description": text_value(value.get("description"), "voice description"),
            "seed": integer(value.get("seed"), "voice seed", 0, 2**31 - 1)}


def read_scene(path):
    data = fields(read_json(path), {"title", "voices", "lines", "max_steps"}, "scene")
    if not isinstance(data.get("voices"), dict) or not data["voices"]:
        raise ValueError("Scene needs named voices")
    voices = {}
    for name, value in data["voices"].items():
        text_value(name, "voice name")
        if isinstance(value, str):
            value = read_json(path.parent / value)
        voices[name] = profile(value)
    if not isinstance(data.get("lines"), list) or not data["lines"]:
        raise ValueError("Scene needs at least one line")
    lines = []
    ids = set()
    for i, line in enumerate(data["lines"], 1):
        fields(line, {"speaker", "text", "pause_after_ms", "id", "seed", "direction"}, f"line {i}")
        speaker = text_value(line.get("speaker"), f"line {i} speaker")
        if speaker not in voices:
            raise ValueError(f"Unknown speaker {speaker!r} on line {i}")
        item = {"speaker": speaker, "text": text_value(line.get("text"), f"line {i} text"),
                "pause_after_ms": integer(line.get("pause_after_ms", 0), "pause_after_ms", 0, 10000)}
        if "id" in line:
            item["id"] = text_value(line["id"], "line id")
            if item["id"] in ids:
                raise ValueError(f"Duplicate line id: {item['id']}")
            ids.add(item["id"])
        if "seed" in line:
            item["seed"] = integer(line["seed"], "line seed", 0, 2**31 - 1)
        if "direction" in line:
            item["direction"] = text_value(line["direction"], "line direction")
        lines.append(item)
    return {"title": text_value(data.get("title", "Dialogue"), "title"), "voices": voices, "lines": lines,
            "max_steps": integer(data.get("max_steps", DEFAULT_STEPS), "max_steps", 1, 2000)}


def line_voice(line, voices):
    voice = voices[line["speaker"]].copy()
    if "direction" in line:
        voice["description"] += " " + line["direction"]
    if "seed" in line:
        voice["seed"] = line["seed"]
    return voice


def take_key(line, voices):
    # Keep the trial's content key. Pauses and position only affect assembly.
    data = [line["speaker"], line_voice(line, voices), line["text"]]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@contextmanager
def new_run(destination):
    if os.path.lexists(destination):
        raise FileExistsError(f"Choose an unused output directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".local-voice-", dir=destination.parent) as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        yield stage
        # GNU mv uses a no-replace rename on Linux. Staging on this filesystem
        # keeps publication atomic even if another writer creates an empty directory.
        result = subprocess.run(["mv", "-nT", "--", stage, destination], capture_output=True, text=True)
        if stage.exists() and os.path.lexists(destination):
            raise FileExistsError(f"Output already exists: {destination}")
        result.check_returncode()


def synthesize(text, voice, output, max_steps, device=0):
    argv = [*audio_runtime.command("voice", device), "--task", "tts", "--family", "voxcpm2", "--mode", "offline",
            "--threads", "4", "--seed", str(voice["seed"]), "--num-inference-steps", "10",
            "--guidance-scale", "2.0", "--max-tokens", str(max_steps), "--out-format", "pcm16",
            "--text", f"({voice['description']}){text}", "--out", str(output), "--log", "--metrics"]
    start = time.monotonic()
    log = output.with_suffix(".log")
    with log.open("x") as handle:
        proc = subprocess.run(argv, stdout=handle, stderr=subprocess.STDOUT, pass_fds=audio_runtime.lock_fds())
    report = log.read_text(errors="replace")
    if proc.returncode:
        raise RuntimeError(f"audio.cpp exited with {proc.returncode}:\n{report[-2000:]}")
    backend = f"Vulkan{device}"
    selected = re.search(rf"^ggml_vulkan: {device} = ([^\n|]+?) \|", report, re.M)
    buffers = dict(re.findall(r"\bvoxcpm2\.(model|audiovae)\.weights\.buffer_name (\S+)", report))
    if not selected or buffers != {"model": backend, "audiovae": backend} or re.search(
            r"llvmpipe|lavapipe|swiftshader|software rasterizer", selected[1], re.I):
        raise RuntimeError(f"audio.cpp did not confirm both VoxCPM2 weight buffers on hardware device {backend}.")
    with wave.open(str(output), "rb") as wav:
        if wav.getnframes() >= max_steps * FRAMES_PER_STEP:
            raise ValueError("Line reached its decode limit. Split it into shorter lines or raise the scene's max_steps.")
    return {"backend": backend, "device_name": selected[1], "wall_seconds": round(time.monotonic() - start, 3)}


def copy_audio(path, mix=None):
    """Validate a take and optionally append its original PCM frames to the mix."""
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, RATE, "NONE"):
            raise ValueError(f"Expected 48 kHz mono PCM16: {path}")
        size = 0
        audible = False
        while chunk := wav.readframes(65536):
            size += len(chunk)
            audible = audible or any(chunk)
            if mix is not None:
                mix.writeframesraw(chunk)
        if not audible or size != 2 * wav.getnframes():
            raise ValueError(f"Empty, silent or truncated take: {path}")
        return wav.getnframes()


def previous_takes(folder, settings):
    index = defaultdict(deque)
    if folder is None:
        return index
    old = read_json(folder / "manifest.json")
    scene = read_scene(folder / "scene.json")
    previous = old["settings"]
    for field in ("cfg", "timesteps"):
        if settings.get(field) != previous.get(field):
            raise ValueError(f"Prior run has incompatible {field}. Choose a compatible --reuse run.")
    if previous.get("family", "voxcpm2") != "voxcpm2":
        raise ValueError("Prior run has incompatible voice model family.")
    for i, (line, item) in enumerate(zip(scene["lines"], old["lines"], strict=True), 1):
        key = take_key(line, scene["voices"])
        filename = f"lines/{i:02}.wav"
        if item["take_key"] != key or item["file"] != filename:
            raise ValueError(f"Prior scene and manifest disagree on line {i}")
        source = (folder / filename).resolve()
        if not source.is_relative_to(folder.resolve()):
            raise ValueError(f"Prior take is outside its run: {filename}")
        synthesis = item["synthesis"]
        if "engine_commit" not in synthesis or "engine_binary_sha256" not in synthesis:
            # Older manifests stored shared provenance at run level. Per-take
            # fields take priority, including the binary used before a rebuild.
            synthesis = {**previous, **synthesis}
        # Finished short takes remain valid if a different line needs a higher ceiling.
        ceiling = min(synthesis["max_steps"], settings["max_steps"])
        if item["end_frame"] - item["start_frame"] < ceiling * FRAMES_PER_STEP:
            index[(line.get("id"), key)].append((source, item["sha256"], synthesis))
    return index


def render(scene_path, destination, reuse=None, *, device=None):
    scene = read_scene(scene_path)
    device_option = {} if device is None else {"device": device}
    settings = {**runtime_settings(**device_option), "max_steps": scene["max_steps"]}
    previous = previous_takes(reuse, settings)
    with new_run(destination) as output:
        (output / "lines").mkdir()
        write_json(output / "scene.json", scene)
        frame = 0
        rows = []
        with wave.open(str(output / "dialogue.wav"), "wb") as mix:
            mix.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for i, line in enumerate(scene["lines"], 1):
                filename = f"lines/{i:02}.wav"
                take = output / filename
                key = take_key(line, scene["voices"])
                candidates = previous[(line.get("id"), key)]
                reused = bool(candidates)
                if reused:
                    source, expected_hash, synthesis = candidates.popleft()
                    shutil.copyfile(source, take)
                    checksum = digest(take)
                    if checksum != expected_hash:
                        raise ValueError(f"Prior take checksum mismatch: {source}")
                else:
                    voice = line_voice(line, scene["voices"])
                    synthesis = {**settings, **synthesize(line["text"], voice, take, scene["max_steps"], **device_option)}
                    checksum = digest(take)
                length = copy_audio(take, mix)
                gap = line["pause_after_ms"] * RATE // 1000
                mix.writeframesraw(bytes(2 * gap))
                rows.append({**line, "file": filename, "take_key": key, "sha256": checksum, "reused": reused,
                             "start_frame": frame, "end_frame": frame + length, "synthesis": synthesis})
                frame += length + gap
                print(f"{i:02} {line['speaker']} {'reused' if reused else 'generated'} ({length/RATE:.2f}s)", flush=True)
        write_json(output / "manifest.json", {"title": scene["title"], "settings": settings, "sample_rate": RATE,
                   "lines": rows, "total_frames": frame, "dialogue_sha256": digest(output / "dialogue.wav")})
    return destination / "dialogue.wav"


def design(destination, description, seed, text, *, device=None):
    voice = profile({"description": description, "seed": seed})
    text = text_value(text, "audition text")
    device_option = {} if device is None else {"device": device}
    settings = runtime_settings(**device_option)
    with new_run(destination) as output:
        preview = output / "preview.wav"
        synthesis = synthesize(text, voice, preview, DEFAULT_STEPS, **device_option)
        frames = copy_audio(preview)
        write_json(output / "voice.json", voice)
        write_json(output / "manifest.json", {"voice": voice, "text": text, "settings": settings, "synthesis": synthesis,
                   "file": preview.name, "sha256": digest(preview), "sample_rate": RATE, "total_frames": frames})
    return destination / "preview.wav"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audition = commands.add_parser("design", help="Audition a designed voice and save its reusable profile")
    audition.add_argument("output", type=Path, help="Unused output directory")
    audition.add_argument("--description", required=True)
    audition.add_argument("--seed", type=int, default=42)
    audition.add_argument("--text", default="We have a little time. Tell me what happened.")
    scene = commands.add_parser("render", help="Render or revise a scene into one WAV")
    scene.add_argument("scene", type=Path)
    scene.add_argument("output", type=Path, help="Unused output directory")
    scene.add_argument("--reuse", type=Path, help="Prior render with verified takes to reuse")
    for command in (audition, scene):
        command.add_argument("--device", type=int, metavar="N", help="Vulkan device index for new takes (default 0)")
    args = parser.parse_args()
    try:
        if args.command == "design":
            path = design(args.output, args.description, args.seed, args.text, device=args.device)
        else:
            path = render(args.scene, args.output, args.reuse, device=args.device)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, EOFError, wave.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f"local-voice: {exc}\n")
    print(path.resolve())


if __name__ == "__main__":
    main()
