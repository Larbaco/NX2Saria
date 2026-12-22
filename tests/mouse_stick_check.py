# needs: clang
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from c_build import ROOT, compiler, environment, program
import runtime_include

DESCRIPTION = """Build and run tests/mouse_stick_check.c with runtime/input/input_map.c: the mouse camera's stick deflection at each camera
speed. No game files.

Usage: python tests/mouse_stick_check.py [--cc <clang>]
"""


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--cc', help='the C compiler (default: $CC, else MSYS2 UCRT64 clang on Windows, clang elsewhere)')
    args = ap.parse_args()
    win = os.name == 'nt'
    cc = args.cc or compiler()
    env = environment()
    with tempfile.TemporaryDirectory(prefix='nx2navi-mouse-stick-') as tmp:
        exe = Path(tmp) / program('check')
        subprocess.check_call([cc, '-O2', '-Wall', '-fno-strict-aliasing', *runtime_include.flags(),
                               str(ROOT / 'tests' / 'mouse_stick_check.c'), str(ROOT / 'runtime' / 'input' / 'input_map.c'),
                               *([] if win else ['-lm']), '-o', str(exe)], env=env)
        return subprocess.run([str(exe)], env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
