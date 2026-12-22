# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('save_retry_check', '-O1', '-Wall', '-Werror'))
