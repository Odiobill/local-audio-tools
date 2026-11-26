#!/usr/bin/env python3
"""Run a repository-local audio CLI; serialize cooperating GPU jobs on Linux."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from audio_runtime import GPU_LOCK


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='Print argv as JSON without running it')
    parser.add_argument('tool', choices=['sfx', 'music', 'loop', 'voice'])
    parser.add_argument('arguments', nargs=argparse.REMAINDER, help='Arguments passed to the selected CLI')
    args = parser.parse_args()
    commands = {
        'sfx': [str(ROOT / 'music/loop-tools/.venv/bin/python'), str(ROOT / 'sfx/sfx.py')],
        'voice': [sys.executable, str(ROOT / 'voice/dialogue.py')],
        'music': [sys.executable, str(ROOT / 'music/generate.py')],
        'loop': [str(ROOT / 'music/loop-tools/.venv/bin/python'), str(ROOT / 'music/make_loop.py')],
    }
    command = commands[args.tool] + args.arguments
    if args.tool != 'loop':
        command = ['flock', '--no-fork', '-n', '-E', '75', GPU_LOCK] + command
    if args.dry_run:
        print(json.dumps(command))
        return 0
    runtime = commands[args.tool][0]
    if not Path(runtime).is_file():
        parser.error(f'Missing runtime: {runtime}. Follow the repository README setup instructions.')
    if args.tool != 'loop' and not shutil.which('flock'):
        parser.error('flock is required (Linux util-linux package).')
    # exec plus flock --no-fork keeps the lock attached to the actual process,
    # including native descendants, without a launcher that can orphan a job.
    os.execvp(command[0], command)


if __name__ == '__main__':
    raise SystemExit(main())
