# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile-check a pinned mlv_lite in a disposable tree. No card/module is produced."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from stage import MODULE, stage


FLAGS = '''-march=armv5te -mlong-calls -fno-strict-aliasing -ffast-math
-fsingle-precision-constant -fno-builtin-printf -fno-common -std=gnu99 -nostdlib -Os
-D__ARM__ -DMODULE -DMODULE_NAME=mlv_lite -DCONFIG_MAGICLANTERN=1 -DCONFIG_DEBUGMSG=0
-I../../../include -I../../../src -I. -Wall -Werror=implicit-function-declaration
-Wno-unused-function -Wno-format -c'''.split()
SOURCES = ['mlv_lite.c', '../mlv_rec/mlv.c', '../../silent/lossless.c']


def check(source):
    prefix = 'arm-none-eabi-'
    for exe in ('gcc', 'ld', 'nm', 'size'):
        if not shutil.which(prefix + exe):
            raise ValueError(f'Missing {prefix}{exe} on PATH')
    with tempfile.TemporaryDirectory(prefix='r8-check-') as tmp:
        tree = Path(tmp).resolve()/'src'
        stage(source, tree)
        module = tree/MODULE
        build = module/'build'
        build.mkdir()
        shutil.copyfile(module/'README.rst', build/'README.rst')
        # Use the upstream module metadata generator. Its output can include
        # build-host details; like the object files it must stay temporary.
        with (build/'module_strings.h').open('wb') as out:
            subprocess.run([sys.executable, '../../readme2modulestrings.py'], cwd=module,
                           stdout=out, check=True, env=dict(os.environ, PYTHONUTF8='1'))
        objects = []
        for item in SOURCES:
            obj = 'build/' + Path(item).stem + '.o'
            subprocess.run([prefix+'gcc', *FLAGS, item, '-o', obj], cwd=module, check=True)
            objects.append(obj)
        target = 'build/r8-check.o'
        subprocess.run([prefix+'ld', '-r', '-o', target, *objects], cwd=module, check=True)
        symbols = subprocess.check_output([prefix+'nm', '--defined-only', target], cwd=module, text=True)
        for name in ('r8_gate_update', 'r8_gate_select', 'r8_capture_pending'):
            if not any(line.endswith(' ' + name) for line in symbols.splitlines()):
                raise ValueError(f'Expected profile symbol not found: {name}')
        subprocess.run([prefix+'size', target], cwd=module, check=True)
    print('ARM compile + relocatable link only; unresolved core symbols are expected. No camera test.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path, help='pinned R8.140 upstream Git tree, not this R6 tree')
    try:
        check(cli.parse_args().source)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'ARM check failed: {error}')
