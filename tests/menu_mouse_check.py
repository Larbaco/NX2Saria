# needs: clang
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from c_build import ROOT, compiler, environment, program
import runtime_include

DESCRIPTION = """Build and run tests/menu_mouse_check.c: the arithmetic of the mouse in Ocarina of Time 1.1.1's menus
(runtime/ui/menu_mouse_geom.h): a button's box from its pane, the pointer in layout units on 16:9 and ultrawide pictures
(the UI squeezed into the middle 16:9, NX2SARIA_WIDE_MENUS = full or center), and the box under the pointer. No game
files.

Usage: python tests/menu_mouse_check.py [--cc <clang>]
"""


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--cc', help='the C compiler (default: $CC, else MSYS2 UCRT64 clang on Windows, clang elsewhere)')
    args = ap.parse_args()
    win = os.name == 'nt'
    cc = args.cc or compiler()
    env = environment()
    with tempfile.TemporaryDirectory(prefix='nx2saria-menu-mouse-') as tmp:
        exe = Path(tmp) / program('check')
        subprocess.check_call([cc, '-O2', '-Wall', '-fno-strict-aliasing', *runtime_include.flags(),
                               str(ROOT / 'tests' / 'menu_mouse_check.c'),
                               *([] if win else ['-lm']), '-o', str(exe)], env=env)
        return subprocess.run([str(exe)], env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
