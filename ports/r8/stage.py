# SPDX-License-Identifier: GPL-2.0-or-later
"""Prepare an isolated, pinned ML source tree, never an installation card."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

BASE = '8d47c764d678281f0598632f3b7960edd61ac68e'
# DangLamTung/magic-lantern-r8_build150: generic observer headers only.
SCOPE_150 = '5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc'
HERE = Path(__file__).resolve().parent
MODULE = Path('modules/raw_video/mlv_lite')
SCOPE = Path('modules/dev_tools/r8scope')


def stage(source, output, *, scope_only=False):
    if output.exists() or output.is_symlink():
        raise ValueError('Output must be a new directory')
    git = ['git', '-C', str(source)]
    revision = subprocess.check_output(git + ['rev-parse', 'HEAD'], text=True).strip()
    allowed = (BASE, SCOPE_150) if scope_only else (BASE,)
    if revision not in allowed:
        raise ValueError(f'Wrong ML source. Expected pinned commit: {" or ".join(allowed)}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.og-src-', dir=output.parent) as temp:
        archive = Path(temp).resolve() / 'source.zip'
        work = archive.parent / 'src'
        # Read the commit object, never the caller's working copy or camera files.
        subprocess.run(git + ['archive', '--format=zip', '-o', str(archive), revision], check=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(work)
        if scope_only:
            # No recorder patch or camera-specific platform files in this module.
            (work/SCOPE).mkdir()
            for name in ('README.rst', 'geometry.h', 'geometry.c', 'r8scope.c'):
                shutil.copyfile(HERE/'R8.160'/name, work/SCOPE/name)
        else:
            command = ['git', 'apply', '--no-index', '--whitespace=error']
            patch = str(HERE/'mlv_lite.patch')
            subprocess.run(command + ['--check', patch], cwd=work, check=True)
            subprocess.run(command + [patch], cwd=work, check=True)
            if '#include "r8_gate.h"' not in (work/MODULE/'mlv_lite.c').read_text(encoding='utf-8'):
                raise ValueError('No module changes applied. Choose a directory outside other Git checkouts')
            shutil.copyfile(HERE/'r8_gate.h', work/MODULE/'r8_gate.h')
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        work.rename(output)
    return revision


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='pinned R8 reference Git checkout')
    parser.add_argument('output', type=Path, help='new scratch folder outside any Git checkout')
    args = parser.parse_args()
    try:
        stage(args.source, args.output)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        sys.exit(f'Staging refused: {e}')
    print(f'Staged mlv_lite in {args.output/MODULE}. R8.140 reference only. NO 1.6.0 boot support.')
