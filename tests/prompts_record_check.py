# needs: clang
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from c_build import ROOT, compiler, environment, program
import runtime_include

DESCRIPTION = """Build and run tests/prompts_record_check.c with runtime/input/input_map.c: the game folder's record of where its button
prompts came from (button-prompts.txt), which the game's log repeats. No game files.

Usage: python tests/prompts_record_check.py [--cc <clang>]
"""


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--cc', help='the C compiler (default: $CC, else MSYS2 UCRT64 clang on Windows, clang elsewhere)')
    args = ap.parse_args()
    win = os.name == 'nt'
    cc = args.cc or compiler()
    env = environment()
    sanitize = [] if win else ['-fsanitize=address,undefined', '-fno-sanitize-recover=all']
    with tempfile.TemporaryDirectory(prefix='nx2saria-prompts-record-') as tmp:
        exe = Path(tmp) / program('check')
        game = Path(tmp) / 'game'
        game.mkdir()
        subprocess.check_call([cc, '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                               '-Wno-bitwise-instead-of-logical', '-fno-strict-aliasing', *sanitize,
                               *runtime_include.flags(), str(ROOT / 'tests' / 'prompts_record_check.c'),
                               str(ROOT / 'runtime' / 'input' / 'input_map.c'), *([] if win else ['-lm']), '-o', str(exe)],
                              env=env)
        return subprocess.run([str(exe), str(game)], env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
