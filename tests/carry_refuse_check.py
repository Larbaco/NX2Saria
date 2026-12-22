# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('carry_refuse_check', '-std=gnu11', '-O1', '-Wall', '-Werror', timeout=60))
