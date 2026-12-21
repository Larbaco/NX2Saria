# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'runtime'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
DESCRIPTION = """Check whether the replay workers' groups of draws get GPU marks (runtime/vk/group_marks_pick.h gmp_pick()).

NX2SARIA_GROUP_MARKS auto, unset or empty: on, except on Windows with AMD's proprietary driver, where they are off while
a crash rate is checked; 1: on; 0: off. Without VK_AMD_buffer_marker, or with NX2SARIA_PASS_CRUMBS=0, they are off
whatever the setting, and the reason the log line gives says which."""


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    work = ROOT / 'build' / 'test' / 'group_marks_pick'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('group_marks_pick_check.exe' if os.name == 'nt' else 'group_marks_pick_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([compiler(), '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(RT / 'vk'),
                           str(ROOT / 'tests' / 'group_marks_pick_check.c'), '-o', str(exe)], env=env)
    return 1 if subprocess.run([str(exe)], env=env).returncode != 0 else 0


if __name__ == '__main__':
    sys.exit(main())
