# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('pass_hooks_check', '-std=gnu11', '-O1', '-Wall', '-Werror'))
