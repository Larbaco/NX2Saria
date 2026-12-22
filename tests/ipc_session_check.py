# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, environment, program
import runtime_include

MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'

LAYOUT = '''// A stand-in for the generated layout.h (tests/ipc_session_check.py).
#pragma once
#define MOD_MAIN_BASE 0x7000000000ull
#define MOD_MAIN_SIZE 0x4ea0000ull
'''


def main():
    work = ROOT / 'build' / 'test' / 'ipc_session'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    exe = work / program('ipc_session_check')
    env = environment()
    rt = ROOT / 'runtime'
    subprocess.check_call([compiler(), '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                           '-march=x86-64-v3', *runtime_include.flags(rt), '-I', str(work),
                           str(ROOT / 'tests' / 'ipc_session_check.c'), str(rt / 'hle' / 'kernel.c'), *map(str, PLATFORM_ALONE),
                           '-o', str(exe), '-lm', *PLATFORM_LIBS],
                          env=env)
    return subprocess.run([str(exe)], env=env, timeout=300).returncode


if __name__ == '__main__':
    sys.exit(main())
