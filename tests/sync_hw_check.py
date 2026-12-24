# needs: clang
import os
import sys

from c_build import build, run


def main():
    extra = [] if os.name == 'nt' else ['-pthread']
    exe = build('sync_hw_check', '-std=gnu11', '-O1', '-Wall', '-Werror', libs=[*extra])
    return run(exe)


if __name__ == '__main__':
    sys.exit(main())
