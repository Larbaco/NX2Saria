# needs: windows, clang
import sys

from c_build import PLATFORM_LIBS, PLATFORM_SOURCES, check


if __name__ == '__main__':
    sys.exit(check('handle_census_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                   '-march=x86-64-v3', sources=PLATFORM_SOURCES, libs=['-lm', *PLATFORM_LIBS], timeout=120))
