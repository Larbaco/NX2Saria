# needs: clang
import platform
import subprocess
import sys

from c_build import build, environment


def main():
    env = environment()
    arch = ['-march=x86-64-v3'] if platform.machine().lower() in ('amd64', 'x86_64') else []
    exe = build('flight_flash_check', '-std=gnu11', '-O2', *arch, '-Wall', '-Wextra', '-Werror')
    return subprocess.run([str(exe), *sys.argv[1:2]], env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
