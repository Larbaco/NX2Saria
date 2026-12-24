# needs: clang, vulkan
import sys

from c_build import check


if __name__ == '__main__':
    sys.exit(check('fg_inputs_check', '-std=gnu11', '-O1', '-Wall', '-Werror', '-pthread'))
