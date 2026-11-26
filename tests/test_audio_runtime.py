"""Exercise the offline installer and device checks without model weights or a GPU."""
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import audio_runtime as runtime
import setup_audio as setup


class SharedInstallation(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.local = root / 'local'
        self.source = root / 'source'
        self.local.mkdir()
        self.source.mkdir()
        cli = root / 'audiocpp_cli'
        cli.write_text('local cli')
        cli.chmod(0o755)
        bundle = root / 'bundle'
        bundle.mkdir()
        cli = cli.rename(bundle / cli.name)
        archive = self.source / 'runtime.tar.gz'
        with tarfile.open(archive, 'w:gz') as tar:
            tar.add(cli, arcname=cli.name)
        engine = dict(release='test', url='https://example.invalid/release',
                      size=archive.stat().st_size, sha256=runtime.digest(archive),
                      tree_sha256=runtime.tree_digest(bundle), binary_sha256=runtime.digest(cli))
        self.weights = self.source / 'models/voice/test.gguf'
        self.weights.parent.mkdir(parents=True)
        self.weights.write_bytes(b'1234')
        spec = dict(source='test.gguf', size=4, sha256=runtime.digest(self.weights))
        model = dict(entry=self.weights.name, repo='test/test', revision='pinned',
                     files={self.weights.name: spec})
        self.enterContext(patch.object(runtime, 'LOCAL', self.local))
        self.enterContext(patch.object(runtime, 'ENGINE', engine))
        self.enterContext(patch.object(runtime, 'PINS', {'models': {'voice': model}}))

    def test_offline_install_reuse_verify_and_repair(self):
        setup.install_engine(self.source, False)
        setup.install_model('voice', self.source, False)
        self.assertTrue(runtime.executable().is_file())
        self.source.rename(self.source.with_name('disconnected'))
        setup.install_engine(None, True)
        setup.install_model('voice', None, True)
        setup.install_model('voice', self.source, False)
        device = dict(backend='vulkan', index=1, type='igpu', description='Integrated test GPU')
        with patch.object(runtime, 'devices', return_value={'devices': [device]}):
            cmd = runtime.command('voice', 1)
            self.assertEqual(cmd[:5], [str(runtime.executable()), '--backend', 'vulkan', '--device', '1'])
            with self.assertRaisesRegex(RuntimeError, 'unavailable'):
                runtime.command('voice', 0)
            Path(cmd[-1]).write_bytes(b'bad!')
            with self.assertRaisesRegex(RuntimeError, 'changed'):
                runtime.command('voice', 1)
        with self.assertRaisesRegex(ValueError, 'damaged'):
            setup.install_model('voice', None, True)
        setup.install_model('voice', self.source.with_name('disconnected'), False)
        setup.install_model('voice', None, True)

    def test_invalid_download_cannot_publish_receipt_or_replace_valid_binary(self):
        self.weights.write_bytes(b'fail')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            setup.install_model('voice', self.source, False)
        self.assertFalse((runtime.model_dir('voice') / 'verified.json').exists())
        (self.source / 'runtime.tar.gz').write_bytes(b'bad archive')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            setup.install_engine(self.source, False)
        self.assertFalse(runtime.engine_dir().exists())

    def test_non_executable_cli_fails_verification(self):
        setup.install_engine(self.source, False)
        runtime.executable().chmod(0o644)
        with self.assertRaisesRegex(RuntimeError, 'executable'):
            setup.install_engine(None, True)

    def test_hub_redirects_preserve_only_same_origin_credentials(self):
        from urllib.request import Request
        handler = setup.HubRedirects()
        req = Request('https://huggingface.co/model/resolve/rev/file')
        req.add_unredirected_header('Authorization', 'Bearer test-value')
        same = handler.redirect_request(req, None, 302, '', {}, 'https://huggingface.co/api/resolve-cache/file')
        self.assertEqual(same.get_header('Authorization'), 'Bearer test-value')
        for target in ('https://cdn.example.net/file', 'http://huggingface.co/file', 'https://huggingface.co:444/file'):
            with self.subTest(target=target):
                redirect = handler.redirect_request(same, None, 302, '', {}, target)
                self.assertIsNone(redirect.get_header('Authorization'))

    def test_incompatible_binary_stops_setup_before_model_download(self):
        from subprocess import CompletedProcess
        self.enterContext(patch.object(runtime, 'GPU_LOCK', str(self.local / 'gpu.lock')))
        fake = CompletedProcess([], 1, '', 'version GLIBC_2.43 not found')
        with patch.object(setup.subprocess, 'run', return_value=fake), patch.object(setup, 'install_model') as model:
            self.assertEqual(setup.main(['--only','voice','--from-dir',str(self.source)]), 1)
            model.assert_not_called()
