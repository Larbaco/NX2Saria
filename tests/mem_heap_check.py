# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('mem_heap_check', '-std=gnu11', '-O1', '-Wall', '-Werror'))
