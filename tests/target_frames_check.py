# needs: clang
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('target_frames_check', '-std=gnu11', '-O1', '-Wall', '-Werror'))
