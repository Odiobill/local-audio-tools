"""Paths, integrity checks and device selection for the shared audio.cpp runtime."""
import functools
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PINS = json.loads((ROOT / 'runtime/installation.json').read_text())
ENGINE = PINS['engine']
LOCAL = ROOT / 'runtime/local'
GPU_LOCK = '/tmp/local-audio-radeon.lock'


def lock_fds():
    """Keep the launcher's flock alive in a native child if its parent exits."""
    try:
        lock = os.stat(GPU_LOCK)
    except FileNotFoundError:
        return ()
    for name in os.listdir('/proc/self/fd'):
        fd = int(name)
        if fd < 3:
            continue
        try:
            if os.path.samestat(os.fstat(fd), lock):
                return (fd,)
        except OSError:
            continue
    return ()


def engine_dir():
    return LOCAL / ('audio.cpp-' + ENGINE['release'])


def model_dir(tool):
    return LOCAL / 'models' / tool / PINS['models'][tool]['revision']


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tree_digest(directory):
    result = hashlib.sha256()
    for path in sorted(p for p in directory.rglob('*') if p.is_file()):
        result.update(f'{path.relative_to(directory).as_posix()} {digest(path)}\n'.encode())
    return result.hexdigest()


def file_stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def executable():
    path = engine_dir() / 'audiocpp_cli'
    if not path.is_file() or not os.access(path, os.X_OK) or digest(path) != ENGINE['binary_sha256']:
        raise RuntimeError('Missing or changed audio.cpp executable. Run python3 scripts/setup_audio.py.')
    return path


@functools.lru_cache(maxsize=1)
def devices():
    proc = subprocess.run([str(executable()), '--list-devices', '--json'],
                          text=True, capture_output=True)
    if proc.returncode:
        raise RuntimeError(f'audio.cpp device discovery failed: {proc.stderr.strip()}')
    return json.loads(proc.stdout)


def command(tool, device=0):
    model = PINS['models'][tool]
    directory = model_dir(tool)
    hint = f'Run python3 scripts/setup_audio.py --only {tool}.'
    receipt = directory / 'verified.json'
    if not receipt.is_file():
        raise RuntimeError(f'Missing verified {tool} model. {hint}')
    stamps = json.loads(receipt.read_text())
    for name, expected in model['files'].items():
        path = directory / name
        if (not path.is_file() or path.stat().st_size != expected['size']
                or (file_stamp(path) != stamps.get(name) and digest(path) != expected['sha256'])):
            raise RuntimeError(f'Missing or changed model file {path}. {hint}')
    device = int(device)
    hardware = next((row for row in devices()['devices'] if row['backend'] == 'vulkan'
                     and row['index'] == device and row['type'] in ('gpu', 'igpu')
                     and not any(s in row['description'].lower() for s in ('llvmpipe', 'lavapipe', 'swiftshader'))), None)
    if hardware is None:
        raise RuntimeError(f'Hardware Vulkan device {device} is unavailable. Check the Vulkan driver and render-device access.')
    return [str(engine_dir() / 'audiocpp_cli'), '--backend', 'vulkan', '--device', str(device),
            '--model', str(directory / model['entry'])]


def provenance(tool):
    model = PINS['models'][tool]
    return {'engine_url': ENGINE['repo'], 'engine_commit': ENGINE['commit'],
            'engine_release': ENGINE['release'], 'engine_binary_sha256': ENGINE['binary_sha256'],
            'model_repo': model['repo'], 'model_revision': model['revision'],
            'model_sha256': {name: spec['sha256'] for name, spec in model['files'].items()}}
