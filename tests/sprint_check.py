# needs: clang
import subprocess
import sys

from c_build import ROOT, build, environment, run
import runtime_include

LAYOUT = '''// A stand-in for the generated layout.h (tests/sprint_check.py): main's image is a buffer of the test.
#pragma once
#include <stdint.h>
extern uint64_t test_main_base;
#define MOD_MAIN_BASE test_main_base
'''
PATCHES = '''// A stand-in for the generated patches.h (tests/sprint_check.py).
#pragma once
#define RT_PATCH_PAGE 0x10000ull
'''


def main():
    work = ROOT / 'build' / 'test' / 'sprint'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    (work / 'patches.h').write_text(PATCHES)
    env = environment()
    exe = build('sprint_check', '-O1', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                include=['-I', str(work), *runtime_include.flags()])
    rc = run(exe)
    return subprocess.run([str(exe), 'kept-off'], env=env).returncode or rc


if __name__ == '__main__':
    sys.exit(main())
