# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile-check one isolated ML experiment. No installation files are produced."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from stage import HERE, MODULE, SCOPE, stage


PREFIX = 'arm-none-eabi-'
FLAGS = '''-mlong-calls -fno-strict-aliasing -ffast-math
-fsingle-precision-constant -fno-builtin-printf -fno-common -std=gnu99 -nostdlib -Os
-D__ARM__ -DMODULE -DCONFIG_MAGICLANTERN=1 -DCONFIG_DEBUGMSG=0
-I../../../include -I../../../src -I. -Wall -Werror=implicit-function-declaration
-Wno-unused-function -c'''.split()
SOURCES = ['mlv_lite.c', '../mlv_rec/mlv.c', '../../silent/lossless.c']
RUNTIME = {'__aeabi_idiv', '__aeabi_idivmod', '__aeabi_uidiv', 'memcpy', 'memset'}
# Scope has no reason to depend on the recorder, file APIs, hardware controls,
# or a RAW request. Fail the check if any new import appears, even a weak one.
SCOPE_IMPORTS = RUNTIME | {
    'is_camera', 'menu_add', 'menu_remove', 'snprintf', 'is_movie_mode',
    'lv', 'lv_paused', 'lv_dispsize', '__recording', '__recording_custom',
    'video_mode_crop', 'video_mode_fps', 'video_mode_standby_low_res', 'video_mode_uhd',
    'raw_lv_is_enabled', 'raw_info', 'raw_capture_info', 'get_ms_clock', 'video_mode_resolution',
}


def symbols(module, target, option):
    output = subprocess.check_output([PREFIX+'nm', option, target], cwd=module, text=True)
    return {line.split()[-1] for line in output.splitlines() if line.strip()}


def compile_objects(module, sources, flags, required):
    objects = []
    for item in sources:
        obj = 'build/' + Path(item).stem + '.o'
        subprocess.run([PREFIX+'gcc', *flags, item, '-o', obj], cwd=module, check=True)
        objects.append(obj)
    target = 'build/r8-check.o'
    subprocess.run([PREFIX+'ld', '-r', '-o', target, *objects], cwd=module, check=True)
    missing = required - symbols(module, target, '--defined-only')
    if missing:
        raise ValueError(f'Missing symbols: {sorted(missing)}')
    subprocess.run([PREFIX+'size', target], cwd=module, check=True)
    return symbols(module, target, '--undefined-only')


def check_take(*, stream=False):
    with tempfile.TemporaryDirectory(prefix='r8-take-') as tmp:
        module = Path(tmp).resolve()
        (module/'build').mkdir()
        names = ['take.c', 'take.h', 'span.h', 'geometry.c', 'geometry.h']
        if stream:
            names.extend(['stream.c', 'stream.h'])
        for name in names:
            shutil.copyfile(HERE/'R8.160'/name, module/name)
        flags = '-std=c11 -march=armv7-a -Wall -Wextra -Werror -Os -ffreestanding -nostdlib -c'.split()
        required = {'r8_take_begin', 'r8_take_push', 'r8_take_cancel', 'r8_fit_crops'}
        if stream:
            required.update({'r8_stream_begin', 'r8_stream_ready', 'r8_stream_cancel', 'r8_stream_step'})
        imports = compile_objects(module, [n for n in names if n.endswith('.c')], flags, required)
        if imports - RUNTIME:
            raise ValueError(f'Unexpected take imports: {sorted(imports - RUNTIME)}')
        print('Stream imports:' if stream else 'Take imports:', ', '.join(sorted(imports)))
        print('Standalone ARM object only; no ML binding or camera test.')


def check(source, *, scope_only=False):
    for exe in ('gcc', 'ld', 'nm', 'size'):
        if not shutil.which(PREFIX + exe):
            raise ValueError(f'Missing {PREFIX}{exe} on PATH')
    if scope_only:
        # The snapshot handoff needs lock-free ARMv7-A atomics. This is an
        # isolated object test, NOT the generic ARMv5TE ML module distribution.
        flags = ['-march=armv7-a', '-Werror', '-Wformat=2', '-fno-builtin-snprintf']
        sources = ['r8scope.c', 'geometry.c']
        required = {'__module_info_r8scope', '__module_cbr_r8scope', 'r8_on_raw', 'r8_on_tick',
                    'r8_on_vsync', 'r8_fit_crops'}
    else:
        flags = ['-march=armv5te', '-Wno-format']
        sources = SOURCES
        required = {'r8_gate_update', 'r8_gate_select', 'r8_capture_pending'}
    with tempfile.TemporaryDirectory(prefix='r8-check-') as tmp:
        tree = Path(tmp).resolve()/'src'
        revision = stage(source, tree, scope_only=scope_only)
        print(f'Checking {revision} ({"observer" if scope_only else "recorder patch"})')
        module = tree/(SCOPE if scope_only else MODULE)
        build = module/'build'
        build.mkdir()
        shutil.copyfile(module/'README.rst', build/'README.rst')
        # Use the upstream module metadata generator. Its output can include
        # build-host details; like the object files it must stay temporary.
        with (build/'module_strings.h').open('wb') as out:
            subprocess.run([sys.executable, '../../readme2modulestrings.py'], cwd=module,
                           stdout=out, check=True, env=dict(os.environ, PYTHONUTF8='1'))
        options = [*FLAGS, *flags, '-DMODULE_NAME='+module.name]
        # Check MLV offsets without linking the take code or the recorder into the observer.
        subprocess.run([PREFIX+'gcc', *options, '-fsyntax-only', '-I../../raw_video/mlv_rec',
                        str(HERE/'test_layout.c')], cwd=module, check=True)
        print('Reference MLV header sizes and field offsets checked.')
        imports = compile_objects(module, sources, options, required)
        if scope_only:
            expected = {'is_camera', 'raw_info', 'raw_capture_info', 'raw_lv_is_enabled',
                        'menu_add', 'menu_remove', 'snprintf', 'get_ms_clock', 'video_mode_resolution'}
            if expected - imports:
                raise ValueError(f'Missing scope imports: {sorted(expected - imports)}')
            if imports - SCOPE_IMPORTS:
                raise ValueError(f'Unexpected scope imports: {sorted(imports - SCOPE_IMPORTS)}')
            print('Scope imports:', ', '.join(sorted(imports)))
    print('ARM compile + relocatable link only; unresolved core symbols are expected. No camera test.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path, nargs='?', help='pinned R8.140 or (r8scope only) R8.150 tree; omit for take/stream')
    cli.add_argument('--target', choices=('mlv_lite', 'r8scope', 'take', 'stream'), default='mlv_lite')
    args = cli.parse_args()
    try:
        if args.target in ('take', 'stream'):
            if args.source:
                cli.error(f'{args.target} is independent of ML. Omit the source directory.')
            check_take(stream=args.target == 'stream')
        else:
            if not args.source:
                cli.error('Provide the pinned ML source directory.')
            check(args.source, scope_only=args.target == 'r8scope')
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'ARM check failed: {error}')
