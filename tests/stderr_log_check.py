# needs: linux, clang
import os
import shutil
import subprocess
import sys
from pathlib import Path
import runtime_include

ROOT = Path(__file__).resolve().parents[1]


def compiler():
    return os.environ.get('CC') or shutil.which('clang') or 'clang'


def main():
    work = ROOT / 'build' / 'test' / 'stderr_log'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / 'stderr_log_check'
    subprocess.check_call([compiler(), '-std=gnu11', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                           '-march=x86-64-v3', '-Wno-bitwise-instead-of-logical', '-pthread', *runtime_include.flags(),
                           str(ROOT / 'tests' / 'stderr_log_check.c'), '-o', str(exe)])
    return subprocess.run([str(exe)], timeout=60).returncode


if __name__ == '__main__':
    sys.exit(main())
