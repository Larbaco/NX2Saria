# needs: clang
import sys

from c_build import build, run


def main():
    exe = build('motion_read_cache_check', '-O1', '-Wall', '-Werror')
    return run(exe)


if __name__ == "__main__":
    sys.exit(main())
