#!/usr/bin/env python3
"""Compatibility entry point for installing or verifying the shared music runtime."""
import argparse
import os
from pathlib import Path
import sys


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    setup = Path(__file__).resolve().parents[1] / 'scripts' / 'setup_audio.py'
    command = [sys.executable, str(setup), '--only', 'music']
    if args.verify_only:
        command.append('--verify-only')
    os.execv(sys.executable, command)
