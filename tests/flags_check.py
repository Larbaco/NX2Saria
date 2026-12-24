# needs: clang
import subprocess
import sys

from c_build import ROOT, compiler, environment, program
import runtime_include


def main():
    work = ROOT / 'build' / 'test' / 'flags'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program('flags_check')
    env = environment()
    for opt in ('-O0', '-O1'):
        subprocess.check_call([compiler(), opt, '-fno-strict-aliasing', *runtime_include.flags(),
                               str(ROOT / 'tests' / 'flags_check.c'), '-o', str(exe)], env=env)
        print(opt, end=': ', flush=True)
        if subprocess.run([str(exe)], env=env).returncode:
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
