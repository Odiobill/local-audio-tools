"""Portable entry points and non-destructive skill installation (no models/GPU)."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EntryPoints(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / 'scripts/audio.py'), *args],
                              capture_output=True, text=True)

    def test_sfx_uses_cpu_audio_environment_and_shared_lock(self):
        result = self.run_cli('--dry-run', 'sfx', 'generate', 'a click', '--output', 'relative.wav')
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(result.stdout)
        self.assertEqual(argv[:5], ['flock', '--no-fork', '-n', '-E', '75'])
        self.assertEqual(argv[5], '/tmp/local-audio-radeon.lock')
        self.assertEqual(argv[6:8], [str(ROOT / 'music/loop-tools/.venv/bin/python'), str(ROOT / 'sfx/sfx.py')])
        self.assertEqual(argv[-2:], ['--output', 'relative.wav'])

    def test_music_and_sfx_share_lock(self):
        result = self.run_cli('--dry-run', 'music', 'request.json', 'new run')
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(result.stdout)
        self.assertEqual(argv[5], '/tmp/local-audio-radeon.lock')
        self.assertEqual(argv[-2:], ['request.json', 'new run'])

    def test_loop_is_cpu_only(self):
        result = self.run_cli('--dry-run', 'loop', 'source.wav', 'destination')
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(result.stdout)
        self.assertEqual(argv[:2], [str(ROOT / 'music/loop-tools/.venv/bin/python'), str(ROOT / 'music/make_loop.py')])
        self.assertNotIn('flock', argv)

    def test_busy_gpu_returns_75_without_starting_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / 'busy.lock'
            with lock.open('w') as handle:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = subprocess.run(['flock', '--no-fork', '-n', '-E', '75', str(lock),
                                         sys.executable, '-c', 'raise SystemExit(99)'])
                self.assertEqual(result.returncode, 75)

    def test_skill_entrypoints_follow_symlinks_and_support_standalone_copies(self):
        import os
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            for name, route, script in [('local-sfx', 'sfx', 'sfx.py'), ('local-voice', 'voice', 'dialogue.py'),
                                        ('local-music', 'music', 'generate.py')]:
                link = Path(folder) / name
                link.symlink_to(ROOT / 'skills' / name, target_is_directory=True)
                env = dict(os.environ)
                env.pop('LOCAL_AUDIO_TOOLS_ROOT', None)
                result = subprocess.run([sys.executable, str(link / 'scripts/run.py'), '--dry-run', '--help'],
                                        env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)[7], str(ROOT / route / script))
                copied = Path(folder) / ('copied-' + name)
                shutil.copytree(ROOT / 'skills' / name, copied)
                env['LOCAL_AUDIO_TOOLS_ROOT'] = str(ROOT)
                result = subprocess.run([sys.executable, str(copied / 'scripts/run.py'), '--dry-run', '--help'],
                                        env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)[5], '/tmp/local-audio-radeon.lock')
            result = subprocess.run([sys.executable, str(copied / 'scripts/run.py'), '--dry-run',
                                     '--postprocess', 'source.wav', 'destination'],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('make_loop.py', result.stdout)
            self.assertNotIn('flock', result.stdout)


class SkillInstallation(unittest.TestCase):
    def test_backups_work_across_filesystems(self):
        import errno
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('install_skills', ROOT / 'scripts/install_skills.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            target, backups = Path(folder) / 'skills', Path(folder) / 'backups'
            original = target / 'local-sfx'
            original.mkdir(parents=True)
            (original / 'sentinel').write_text('preserve me')
            with patch('os.rename', side_effect=OSError(errno.EXDEV, 'Invalid cross-device link')):
                module.install(ROOT, target, backups, replace=True)
            self.assertEqual(list(backups.rglob('sentinel'))[0].read_text(), 'preserve me')
            self.assertEqual(original.resolve(), ROOT / 'skills/local-sfx')
            self.assertEqual((target / 'local-voice').resolve(), ROOT / 'skills/local-voice')

    def test_existing_skills_are_preserved_and_replacement_is_idempotent(self):
        spec = importlib.util.spec_from_file_location('install_skills', ROOT / 'scripts/install_skills.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            target, backups = Path(folder) / 'skills', Path(folder) / 'backups'
            original = target / 'local-music'
            original.mkdir(parents=True)
            (original / 'sentinel').write_text('personal changes')
            with self.assertRaises(FileExistsError):
                module.install(ROOT, target, backups, replace=False)
            self.assertFalse((target / 'local-sfx').exists())
            module.install(ROOT, target, backups, replace=True)
            self.assertEqual((target / 'local-music').resolve(), ROOT / 'skills/local-music')
            self.assertEqual(list(backups.rglob('sentinel'))[0].read_text(), 'personal changes')
            count = len(list(backups.iterdir()))
            module.install(ROOT, target, backups, replace=False)
            self.assertEqual(len(list(backups.iterdir())), count)

    def test_skills_have_valid_cross_agent_frontmatter_and_runners(self):
        spec = importlib.util.spec_from_file_location('install_skills', ROOT / 'scripts/install_skills.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name in module.NAMES:
            skill_dir = ROOT / 'skills' / name
            text = (skill_dir / 'SKILL.md').read_text(encoding='utf-8')
            lines = text.splitlines()
            self.assertEqual(lines[0], '---', f'{name} SKILL.md must start with YAML frontmatter')
            end = lines.index('---', 1)
            fields = {}
            for line in lines[1:end]:
                key, _, value = line.partition(':')
                fields[key.strip()] = value.strip()
            self.assertEqual(fields.get('name'), name)
            description = fields.get('description', '')
            self.assertTrue(description, f'{name} SKILL.md requires a non-empty description')
            self.assertLessEqual(len(description), 1024)
            self.assertTrue((skill_dir / 'scripts/run.py').is_file())


if __name__ == '__main__':
    unittest.main()
