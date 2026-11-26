"""Offline checks for designed profiles, line reuse and exact PCM assembly."""
import json
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import patch

from voice import dialogue


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.settings = {"engine_commit": "pin", "engine_binary_sha256": "binary", "device": "vulkan"}
        self.scene = {
            "title": "Exchange", "voices": {"a": {"description": "Low voice", "seed": 7}},
            "lines": [{"speaker": "a", "text": "One.", "pause_after_ms": 10},
                      {"speaker": "a", "text": "Two.", "pause_after_ms": 0}],
        }
        self.count = 0

    def synth(self, text, voice, output, max_steps, device=0):
        self.count += 1
        with wave.open(str(output), "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            wav.writeframes(struct.pack("<hh", self.count, -self.count))
        return {"backend": f"Vulkan{device}", "seconds": 0.1}

    def render(self, name, reuse=None):
        source = self.root / "scene.json"
        source.write_text(json.dumps(self.scene))
        out = self.root / name
        with patch.object(dialogue, "runtime_settings", return_value=self.settings), \
             patch.object(dialogue, "synthesize", side_effect=self.synth):
            dialogue.render(source, out, reuse)
        return out

    def test_edit_reuses_matching_take_and_writes_exact_pauses(self):
        old = self.render("old")
        self.scene["lines"][0]["pause_after_ms"] = 1
        self.scene["lines"][1]["text"] = "Changed."
        new = self.render("new", old)
        self.assertEqual(self.count, 3)
        self.assertEqual((old/"lines/01.wav").read_bytes(), (new/"lines/01.wav").read_bytes())
        with wave.open(str(new/"dialogue.wav")) as mix:
            self.assertEqual(mix.readframes(200), struct.pack("<hh", 1, -1) + bytes(96) + struct.pack("<hh", 3, -3))
        manifest = json.loads((new/"manifest.json").read_text())
        self.assertEqual([x["start_frame"] for x in manifest["lines"]], [0, 50])
        self.assertEqual([x["reused"] for x in manifest["lines"]], [True, False])

    def test_inherited_profile_is_saved_inline_and_direction_applies_only_to_one_line(self):
        profile = self.root/"voices/test.json"
        profile.parent.mkdir()
        profile.write_text(json.dumps(self.scene["voices"]["a"]))
        self.scene["voices"]["a"] = "voices/test.json"
        old = self.render("old")
        self.scene["lines"][0]["direction"] = "Whispered."
        new = self.render("new", old)
        self.assertEqual(self.count, 3)
        self.assertEqual(json.loads((new/"scene.json").read_text())["voices"]["a"]["seed"], 7)

    def test_changed_seed_regenerates_only_affected_voice(self):
        self.scene["voices"]["b"] = {"description": "Soft voice", "seed": 4}
        self.scene["lines"][1]["speaker"] = "b"
        old = self.render("old")
        self.scene["voices"]["a"]["seed"] = 5
        new = self.render("new", old)
        self.assertEqual(self.count, 3)
        self.assertEqual((new/"lines/02.wav").read_bytes(), (old/"lines/02.wav").read_bytes())

    def test_corrupt_reused_take_fails_without_publishing_output(self):
        old = self.render("old")
        (old/"lines/01.wav").write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.render("new", old)
        self.assertFalse((self.root/"new").exists())

    def test_no_clobber_and_invalid_input_before_inference(self):
        old = self.render("old")
        before = (old/"dialogue.wav").read_bytes()
        with self.assertRaises(FileExistsError):
            self.render("old")
        self.assertEqual(before, (old/"dialogue.wav").read_bytes())
        for bad in ({"speaker": "absent", "text": "hi"}, {"speaker": "a", "text": "   "},
                    {"speaker": "a", "text": "hi", "pause_after_ms": True},
                    {"speaker": "a", "text": "hi", "reference_audio": "x.wav"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.scene["lines"] = [bad]
                self.render("bad")
        self.assertEqual(self.count, 2)

    def test_reorder_preserves_distinct_takes_of_identical_lines(self):
        self.scene["lines"] = [dict(self.scene["lines"][0], id="first"),
                               dict(self.scene["lines"][0], id="echo")]
        old = self.render("old")
        self.scene["lines"].reverse()
        new = self.render("new", old)
        self.assertEqual(self.count, 2)
        self.assertEqual((new/"lines/01.wav").read_bytes(), (old/"lines/02.wav").read_bytes())

    def test_audition_profile_can_be_used_from_another_directory(self):
        audition = self.root / "cast/narrator"
        with patch.object(dialogue, "runtime_settings", return_value=self.settings), \
             patch.object(dialogue, "synthesize", side_effect=self.synth):
            preview = dialogue.design(audition, "Deep voice.", 23, "Testing.")
        self.assertTrue(preview.is_file())
        self.scene["voices"]["a"] = "cast/narrator/voice.json"
        out = self.render("scene")
        saved = json.loads((out / "scene.json").read_text())
        self.assertEqual(saved["voices"]["a"], {"description": "Deep voice.", "seed": 23})
        self.assertEqual(json.loads((audition / "manifest.json").read_text())["text"], "Testing.")

    def test_legacy_provenance_survives_rebuild_and_multiple_revisions(self):
        old = self.render("old")
        path = old / "manifest.json"
        legacy = json.loads(path.read_text())
        for row in legacy["lines"]:
            del row["synthesis"]["engine_binary_sha256"]
        path.write_text(json.dumps(legacy))
        self.settings["engine_binary_sha256"] = "rebuilt"
        self.scene["lines"][1]["text"] = "Revised."
        mid = self.render("mid", old)
        self.scene["lines"][0]["pause_after_ms"] = 5
        final = self.render("final", mid)
        rows = json.loads((final / "manifest.json").read_text())["lines"]
        self.assertEqual(self.count, 3)
        self.assertEqual([row["synthesis"]["engine_binary_sha256"] for row in rows], ["binary", "rebuilt"])

    def test_revising_a_pre_migration_scene_keeps_the_source_engine_and_model_per_take(self):
        self.settings.update(engine_url="https://github.com/tc-mb/llama.cpp-omni",
                             model_repo="legacy", model_revision="old-revision",
                             model_sha256={"acoustic.gguf": "old-hash"}, cfg=2.0, timesteps=10)
        old = self.render("old")
        path = old/"manifest.json"
        old_manifest = json.loads(path.read_text())
        for row in old_manifest["lines"]:
            row["synthesis"] = {"backend": "Vulkan0", "seconds": 0.1}
        path.write_text(json.dumps(old_manifest))
        self.settings.update(engine_commit="new-commit", engine_binary_sha256="new-binary",
                             engine_url="https://github.com/0xShug0/audio.cpp",
                             model_repo="native", model_revision="new-revision",
                             model_sha256={"native.gguf": "new-hash"})
        self.scene["lines"][1]["text"] = "Changed."
        mid = self.render("mid", old)
        final = self.render("final", mid)
        self.assertEqual(self.count, 3)
        self.assertEqual((old/"lines/01.wav").read_bytes(), (final/"lines/01.wav").read_bytes())
        rows = json.loads((final/"manifest.json").read_text())["lines"]
        for row, source in zip(rows, [old_manifest["settings"], self.settings], strict=True):
            for key in ("engine_url", "engine_commit", "engine_binary_sha256", "model_repo",
                        "model_revision", "model_sha256"):
                self.assertEqual(row["synthesis"][key], source[key])

    def test_native_design_uses_the_profile_and_requires_both_vulkan_weight_buffers(self):
        binary = ["audiocpp_cli", "--backend", "vulkan", "--device", "2", "--model", "native.gguf"]
        converter = SimpleNamespace(command=lambda tool, device=0: binary if (tool, device) == ("voice", 2) else [],
                                    lock_fds=lambda: (12,))
        voice = {"description": "Low voice.", "seed": 71}

        def engine(argv, *, stdout, stderr, pass_fds=()):
            self.assertEqual(pass_fds, (12,))
            self.assertEqual(argv[:len(binary)], binary)
            for option, value in {"--family": "voxcpm2", "--task": "tts", "--text": "(Low voice.)Speak.",
                                  "--seed": "71", "--num-inference-steps": "10", "--guidance-scale": "2.0",
                                  "--max-tokens": "13", "--out-format": "pcm16"}.items():
                self.assertEqual(argv[argv.index(option) + 1], value)
            self.synth("", {}, Path(argv[argv.index("--out") + 1]), 13)
            stdout.write("ggml_vulkan: 0 = Different GPU | uma: 0\n")
            stdout.write("ggml_vulkan: 2 = Candidate GPU | uma: 0\n")
            stdout.write("[TIMING ts=t] voxcpm2.model.weights.buffer_name Vulkan2\n")
            stdout.write(f"[TIMING ts=t] voxcpm2.audiovae.weights.buffer_name {vae}\n")
            return CompletedProcess(argv, 0)

        with patch.object(dialogue, "audio_runtime", converter, create=True), \
             patch.object(dialogue.subprocess, "run", side_effect=engine):
            vae = "Vulkan2"
            result = dialogue.synthesize("Speak.", voice, self.root/"pass.wav", 13, device=2)
            self.assertEqual(result["backend"], "Vulkan2")
            self.assertEqual(result["device_name"], "Candidate GPU")
            vae = "Vulkan0"
            with self.assertRaisesRegex(RuntimeError, "Vulkan"):
                dialogue.synthesize("Speak.", voice, self.root/"fail.wav", 13, device=2)

    def test_device_option_on_audition_and_revision_preserves_prior_device_per_take(self):
        source = self.root / "scene.json"
        source.write_text(json.dumps(self.scene))
        old, new, audition = (self.root / name for name in ("old", "new", "audition"))
        def cli(args):
            with patch.object(sys, "argv", ["voice", *map(str, args)]):
                dialogue.main()
        with patch.object(dialogue, "synthesize", side_effect=self.synth):
            cli(["design", audition, "--description", "Low voice.", "--device", 2])
            cli(["render", source, old])
            self.scene["lines"][1]["text"] = "Revised."
            source.write_text(json.dumps(self.scene))
            cli(["render", source, new, "--reuse", old, "--device", 2])
        preview = json.loads((audition/"manifest.json").read_text())
        self.assertEqual((preview["settings"]["device_index"], preview["synthesis"]["backend"]), (2, "Vulkan2"))
        manifest = json.loads((new/"manifest.json").read_text())
        self.assertEqual(manifest["settings"]["device_index"], 2)
        rows = manifest["lines"]
        self.assertEqual([(row["reused"], row["synthesis"]["device_index"], row["synthesis"]["backend"])
                          for row in rows], [(True, 0, "Vulkan0"), (False, 2, "Vulkan2")])
        self.assertEqual((new/"lines/01.wav").read_bytes(), (old/"lines/01.wav").read_bytes())

    def test_raise_decode_ceiling_for_one_line_preserves_accepted_short_takes(self):
        old = self.render("old")
        self.scene["max_steps"] = 300
        self.scene["lines"][1]["text"] = "A much longer revised line."
        new = self.render("new", old)
        rows = json.loads((new / "manifest.json").read_text())["lines"]
        self.assertEqual(self.count, 3)
        self.assertEqual([row["synthesis"]["max_steps"] for row in rows], [100, 300])

    def test_publish_occurs_after_completion_and_protects_a_racing_destination(self):
        out = self.root / "contested"
        original_synth = self.synth

        def race(text, voice, path, max_steps):
            if self.count == 0:
                self.assertFalse(out.exists())
                out.mkdir()
            return original_synth(text, voice, path, max_steps)

        with patch.object(self, "synth", side_effect=race), self.assertRaises(FileExistsError):
            self.render("contested")
        self.assertEqual(list(out.iterdir()), [])

    def test_failed_generation_cleans_output_and_retry_works(self):
        with patch.object(self, "synth", side_effect=RuntimeError("engine failure")):
            with self.assertRaisesRegex(RuntimeError, "engine failure"):
                self.render("retry")
        self.assertFalse((self.root/"retry").exists())
        self.assertTrue((self.render("retry")/"manifest.json").is_file())
