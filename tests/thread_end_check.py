# needs: clang
import subprocess
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, build, environment


def main():
    work = ROOT / 'build' / 'test' / 'thread_end'
    work.mkdir(parents=True, exist_ok=True)
    env = environment()
    exe = build('thread_end_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                '-march=x86-64-v3', sources=PLATFORM_ALONE, libs=['-lm', *PLATFORM_LIBS])
    data = work / 'read.bin'
    data.write_bytes(bytes(range(64)))
    return subprocess.run([str(exe), str(data)], env=env, timeout=300).returncode


if __name__ == '__main__':
    sys.exit(main())
