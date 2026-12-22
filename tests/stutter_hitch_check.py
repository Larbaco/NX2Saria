# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('stutter_hitch_check', '-std=gnu11', '-O1', '-Wall', '-Werror', '-Wno-bitwise-instead-of-logical'))
