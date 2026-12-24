# needs: clang
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, check


if __name__ == '__main__':
    sys.exit(check('spv_store_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                   '-march=x86-64-v3', sources=PLATFORM_ALONE, libs=['-lzstd', '-lm', *PLATFORM_LIBS], timeout=300))
