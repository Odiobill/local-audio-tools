#!/usr/bin/env python3
"""Install or verify the pinned Linux x86-64 Vulkan release and model files."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import audio_runtime as runtime


def hub_token():
    if os.environ.get('HF_TOKEN'):
        return os.environ['HF_TOKEN'].strip()
    home = os.environ.get('HF_HOME', Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'huggingface')
    path = Path(os.environ.get('HF_TOKEN_PATH', Path(home) / 'token')).expanduser()
    return path.read_text().strip() if path.is_file() else ''


def verified(path, spec):
    return path.is_file() and path.stat().st_size == spec['size'] and runtime.digest(path) == spec['sha256']


class HubRedirects(HTTPRedirectHandler):
    """Forward gated-model credentials only within the original HTTPS origin."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        token = req.get_header('Authorization')
        if (redirected is not None and token and old.scheme == new.scheme == 'https'
                and (old.hostname, old.port or 443) == (new.hostname, new.port or 443)):
            redirected.add_unredirected_header('Authorization', token)
        return redirected


def fetch(path, spec, url, local_source=None, token=''):
    if local_source is not None:
        shutil.copyfile(local_source, path)
    else:
        request = Request(url, headers={'User-Agent': 'local-audio-tools/1'})
        if token:
            # Signed CDN redirects must not receive the Hugging Face credential.
            request.add_unredirected_header('Authorization', f'Bearer {token}')
        try:
            with build_opener(HubRedirects()).open(request, timeout=120) as source, path.open('wb') as target:
                shutil.copyfileobj(source, target, length=1024*1024)
        except HTTPError as error:
            raise RuntimeError(f'HTTP {error.code} while downloading {url}. Check repository access and your Hugging Face login for gated models.') from None
        except URLError as error:
            raise RuntimeError(f'Could not download {url}: {error.reason}') from None
    if not verified(path, spec):
        raise ValueError(f'Incorrect size or SHA-256 for {url}')


def install_engine(source, verify_only):
    engine = runtime.ENGINE
    destination = runtime.engine_dir()
    if destination.is_dir() and runtime.tree_digest(destination) == engine['tree_sha256']:
        runtime.executable()
        return
    if verify_only:
        raise ValueError(f'Missing or damaged runtime in {destination}')
    if destination.exists():
        raise ValueError(f'Existing runtime failed verification. Move {destination} aside and rerun setup to reinstall.')
    with tempfile.TemporaryDirectory(dir=runtime.LOCAL) as scratch:
        temp = Path(scratch)
        archive = temp / 'runtime.tar.gz'
        fetch(archive, engine, engine['url'], source / 'runtime.tar.gz' if source else None)
        bundle = temp / 'bundle'
        bundle.mkdir()
        with tarfile.open(archive, 'r:gz') as tar:
            for member in tar:
                name = Path(member.name)
                if name.is_absolute() or '..' in name.parts or not (member.isdir() or member.isfile()):
                    raise ValueError(f'Unexpected archive member {member.name}')
                tar.extract(member, bundle, filter='data')
        if runtime.tree_digest(bundle) != engine['tree_sha256']:
            raise ValueError('Extracted release failed the pinned content check.')
        bundle.rename(destination)


def check_host():
    proc = subprocess.run([str(runtime.executable()), '--version'], capture_output=True, text=True)
    if proc.returncode or 'vulkan' not in proc.stdout.lower():
        reason = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f'The audio.cpp Vulkan binary cannot run on this host: {reason}')


def install_model(tool, source, verify_only):
    model = runtime.PINS['models'][tool]
    directory = runtime.model_dir(tool)
    stamps = {}
    receipt = directory / 'verified.json'
    if verify_only and not receipt.is_file():
        raise ValueError(f'Missing model installation receipt at {receipt}')
    for name, spec in model['files'].items():
        path = directory / name
        if not verified(path, spec):
            if verify_only:
                raise ValueError(f'Missing or damaged model file {path}')
            url = f'https://huggingface.co/{model["repo"]}/resolve/{model["revision"]}/{spec["source"]}'
            print(f'Installing {tool}/{name}', flush=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
                tmp = Path(scratch) / 'download'
                fetch(tmp, spec, url, source / 'models' / tool / name if source else None,
                      hub_token() if tool == 'sfx' and source is None else '')
                os.replace(tmp, path)
        stamps[name] = runtime.file_stamp(path)
    if not verify_only:
        with tempfile.TemporaryDirectory(dir=directory) as scratch:
            tmp = Path(scratch) / 'verified.json'
            tmp.write_text(json.dumps(stamps, indent=2) + '\n')
            os.replace(tmp, receipt)
    elif set(json.loads(receipt.read_text())) != set(stamps):
        raise ValueError(f'Invalid installation receipt {receipt}. Rerun setup.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', choices=list(runtime.PINS['models']), help='Install the runtime and just one model family')
    parser.add_argument('--verify-only', action='store_true', help='Recompute hashes offline without installing anything')
    parser.add_argument('--from-dir', type=Path, help='Offline source containing runtime.tar.gz and models/{sfx,music,voice}/')
    args = parser.parse_args(argv)
    try:
        if (platform.system(), platform.machine().lower()) not in [('Linux', 'x86_64'), ('Linux', 'amd64')]:
            raise ValueError('The pinned portable release is for x86-64 Linux.')
        if not args.verify_only:
            runtime.LOCAL.mkdir(parents=True, exist_ok=True)
        # Using the generation lock also serializes concurrent setups and repairs.
        with open(runtime.GPU_LOCK, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            install_engine(args.from_dir, args.verify_only)
            check_host()
            print(f'Verified audio.cpp {runtime.ENGINE["release"]}', flush=True)
            for tool in ([args.only] if args.only else runtime.PINS['models']):
                install_model(tool, args.from_dir, args.verify_only)
                print(f'Verified {tool}', flush=True)
        return 0
    except (OSError, ValueError, RuntimeError, tarfile.TarError) as error:
        print(f'Setup failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
