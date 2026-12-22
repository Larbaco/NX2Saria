# needs: clang
import os
import subprocess
import sys

from c_build import build, run


def main():
    extra = [] if os.name == 'nt' else ['-pthread']
    exe = build('evo_peek_check', '-std=gnu11', '-O2', '-Wall', '-Werror', libs=[*extra])
    try:
        return run(exe, timeout=120)
    except subprocess.TimeoutExpired:
        print('evo_peek_check: FAIL: the check did not end within 120 s')
        return 1


if __name__ == '__main__':
    sys.exit(main())
