# needs: clang
import sys

from c_build import WIN, check


if __name__ == '__main__':
    sys.exit(check('evo_peek_check', '-std=gnu11', '-O2', '-Wall', '-Werror', libs=[] if WIN else ['-pthread'],
                   timeout=120))
