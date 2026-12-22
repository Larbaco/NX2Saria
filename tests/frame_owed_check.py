# needs: clang
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, check


if __name__ == '__main__':
    sys.exit(check('frame_owed_check', '-std=gnu11', '-O1', '-g', '-Wall', '-Wno-unused-function',
                   '-fno-strict-aliasing', '-march=x86-64-v3', sources=PLATFORM_ALONE, libs=['-lm', *PLATFORM_LIBS],
                   timeout=300))
