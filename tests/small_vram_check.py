# needs: clang
import sys

from c_build import build, run


def main():
    exe = build('small_vram_check', '-O1', '-Wall', '-Werror')
    return run(exe)


if __name__ == "__main__":
    sys.exit(main())
