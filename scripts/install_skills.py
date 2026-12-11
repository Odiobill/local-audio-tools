#!/usr/bin/env python3
"""Link the repository skills into shared agent discovery (~/.agents/skills); preserve replaced copies."""
import argparse
from pathlib import Path
import shutil
import time

NAMES = ('local-sfx', 'local-music', 'local-voice')


def install(root, target, backups, replace=False):
    root, target, backups = Path(root).resolve(), Path(target).expanduser(), Path(backups)
    pending = []
    for name in NAMES:
        source, destination = root / 'skills' / name, target / name
        if not (source / 'SKILL.md').is_file():
            raise FileNotFoundError(f'Missing skill source: {source}')
        if destination.is_symlink() and destination.resolve() == source:
            continue
        if (destination.exists() or destination.is_symlink()) and not replace:
            raise FileExistsError(f'{destination} exists; use --replace to back it up first')
        pending.append((source, destination))
    target.mkdir(parents=True, exist_ok=True)
    batch = backups / str(time.time_ns())
    for source, destination in pending:
        backup = None
        if destination.exists() or destination.is_symlink():
            batch.mkdir(parents=True, exist_ok=True)
            backup = batch / destination.name
            shutil.move(str(destination), str(backup))
            print(f'Backed up {destination} to {backup}')
        try:
            destination.symlink_to(source, target_is_directory=True)
        except OSError:
            if backup is not None:
                shutil.move(str(backup), str(destination))
            raise
        print(f'Linked {destination} -> {source}')


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skills-dir', type=Path, default=Path.home() / '.agents/skills')
    parser.add_argument('--replace', action='store_true', help='Move existing skills into ignored work/skill-backups')
    args = parser.parse_args()
    try:
        install(root, args.skills_dir, root / 'work/skill-backups', args.replace)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
