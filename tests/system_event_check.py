# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, build, environment, run
import runtime_include

MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'

LAYOUT = '''// A stand-in for the generated layout.h (tests/system_event_check.py).
#pragma once
#define MOD_MAIN_BASE 0x7000000000ull
#define MOD_MAIN_SIZE 0x4ea0000ull
'''


def main():
    work = ROOT / 'build' / 'test' / 'system_event'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    env = environment()
    exe = build('system_event_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                '-march=x86-64-v3', sources=PLATFORM_ALONE, include=[*runtime_include.flags(), '-I', str(work)],
                libs=['-lm', *PLATFORM_LIBS])
    rc = run(exe, timeout=300)
    p = subprocess.run([str(exe), 'full'], env=env, timeout=300, capture_output=True, text=True)
    sys.stdout.write(p.stdout)
    if p.returncode != 3 or 'table full' not in p.stdout:
        print(f'FAIL: a bind with every entry live must end with "table full" (exit {p.returncode})')
        rc = rc or 1
    else:
        print('system_event_check full: ok (table full with every entry live)')
    return rc


if __name__ == '__main__':
    sys.exit(main())
