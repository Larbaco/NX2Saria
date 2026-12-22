# needs: clang
import os
import subprocess
import sys

from c_build import ROOT, compiler, environment
import runtime_include


def main():
    work = ROOT / 'build' / 'test' / 'lib_origin'
    work.mkdir(parents=True, exist_ok=True)
    env = environment()
    variants = [('native', [])] + ([] if os.name == 'nt' else [('windows', ['-D_WIN32'])])
    rc = 0
    for name, defs in variants:
        exe = work / (f'lib_origin_{name}' + ('.exe' if os.name == 'nt' else ''))
        subprocess.check_call([compiler(), '-std=gnu11', '-O1', '-Wall', '-Werror', *defs, *runtime_include.flags(),
                               str(ROOT / 'tests' / 'lib_origin_check.c'), '-o', str(exe)], env=env)
        rc |= subprocess.run([str(exe)], env=env, timeout=60).returncode
    return 1 if rc else 0


if __name__ == '__main__':
    sys.exit(main())
