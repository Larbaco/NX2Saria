import os
import subprocess
import sys

from c_build import PLATFORM_LIBS, ROOT, compiler, environment
import runtime_include

LAYOUT = '''// A stand-in for the generated layout.h (tests/heap_lazy_copy_check.py).
#pragma once
#define MOD_MAIN_BASE 0x7000000000ull
#define MOD_MAIN_SIZE 0x4ea0000ull
#define MOD_COUNT 3
'''


def main():
    if os.name != 'nt':
        print('heap_lazy_copy_check: the lazy heap is Windows only; skipped')
        return 0
    work = ROOT / 'build' / 'test' / 'heap_lazy_copy'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    exe = work / 'heap_lazy_copy_check.exe'
    env = environment()
    rt = ROOT / 'runtime'
    plat = [rt / 'platform' / 'win32.c', rt / 'platform' / 'common.c']
    subprocess.check_call([compiler(), '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                           '-march=x86-64-v3', *runtime_include.flags(rt), '-I', str(work),
                           str(ROOT / 'tests' / 'heap_lazy_copy_check.c'), *map(str, plat), '-o', str(exe), '-lm',
                           *PLATFORM_LIBS], env=env)
    try:
        return subprocess.run([str(exe)], env=env, timeout=120).returncode
    except subprocess.TimeoutExpired:
        print('heap_lazy_copy_check: FAIL: the check did not end within 120 s')
        return 1


if __name__ == '__main__':
    sys.exit(main())
