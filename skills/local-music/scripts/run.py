#!/usr/bin/env python3
"""Invoke the installed local-audio-tools checkout from this skill."""
import os
from pathlib import Path
import runpy
import sys

# resolve() follows skill-directory symlinks back to the source checkout.
configured = os.environ.get('LOCAL_AUDIO_TOOLS_ROOT')
root = Path(configured).expanduser().resolve() if configured else Path(__file__).resolve().parents[3]
launcher = root / 'scripts/audio.py'
if not launcher.is_file():
    raise SystemExit('Cannot locate local-audio-tools. Set LOCAL_AUDIO_TOOLS_ROOT to the checkout root; see its README.')
arguments = sys.argv[1:]
dry = ['--dry-run'] if arguments[:1] == ['--dry-run'] else []
if dry:
    arguments = arguments[1:]
route = 'music'
if arguments[:1] == ['--postprocess']:
    route, arguments = 'loop', arguments[1:]
sys.argv = [str(launcher), *dry, route, *arguments]
runpy.run_path(str(launcher), run_name='__main__')
