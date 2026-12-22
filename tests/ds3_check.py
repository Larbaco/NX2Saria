# needs: clang
import sys

from c_build import ROOT, check


if __name__ == '__main__':
    sys.exit(check('ds3_check', '-O1', '-Wall', '-fno-strict-aliasing',
                   sources=[ROOT / 'runtime' / 'input' / 'input_ds3.c']))
