#!/usr/bin/env python3
"""Restore the pinned GGUF files or check their hashes without network access."""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    manifest=json.loads((root/'installation.json').read_text())['models']
    if not args.verify_only:
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id=manifest['repo_id'],revision=manifest['revision'],local_dir=root/'models',
                          allow_patterns=[f['rfilename'] for f in manifest['files']],max_workers=3)
    for entry in manifest['files']:
        path=root/'models'/entry['rfilename']
        if path.stat().st_size != entry['size']:
            raise RuntimeError(f'Wrong file size: {path.name}')
        with path.open('rb') as handle:
            digest=hashlib.file_digest(handle,'sha256').hexdigest()
        if digest != entry['lfs']['sha256']:
            raise RuntimeError(f'Hash mismatch: {path.name}')
        entry['verified_sha256']=digest
        print('Verified',path.name,flush=True)
    (root/'models/manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('All four model files verified.')


if __name__=='__main__':main()
