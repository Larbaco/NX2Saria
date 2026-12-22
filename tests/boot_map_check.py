# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('boot_map_check', '-std=gnu11', '-O1', '-Wall', '-Werror', sources=['-lm']))
