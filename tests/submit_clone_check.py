# needs: clang
import subprocess
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, build, environment, run


def main():
    env = environment()
    exe = build('submit_clone_check', '-std=gnu11', '-O1', '-g', '-Wall', '-Wno-unused-function',
                '-fno-strict-aliasing', '-march=x86-64-v3', sources=PLATFORM_ALONE, libs=['-lm', *PLATFORM_LIBS])
    try:
        rc = run(exe, timeout=300)
        if rc == 0:
            subprocess.run([str(exe), 'old'], env=env, timeout=300)
        return rc
    except subprocess.TimeoutExpired:
        print('submit_clone_check: FAIL: the check did not end within 300 s')
        return 1


if __name__ == '__main__':
    sys.exit(main())
