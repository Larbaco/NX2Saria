# needs: clang
import sys

from c_build import ROOT, check


if __name__ == '__main__':
    sys.exit(check('log_line_check', '-O1', '-Wall', '-Wextra', '-Werror', include=['-I', str(ROOT / 'runtime')],
                   timeout=60))
