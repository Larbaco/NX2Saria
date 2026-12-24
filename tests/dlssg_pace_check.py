# needs: clang
import sys

from c_build import build, run


def main():
    ub = 'undefined,unsigned-integer-overflow'
    exe = build('dlssg_pace_check', '-std=gnu11', '-O1', '-Wall', '-Werror', f'-fsanitize={ub}',
                f'-fsanitize-trap={ub}')
    return run(exe)


if __name__ == '__main__':
    sys.exit(main())
