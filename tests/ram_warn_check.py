# needs: clang
import os
import subprocess
import sys

from c_build import ROOT, compiler, environment
import runtime_include

DESCRIPTION = """Build and run tests/ram_warn_check.c twice, with the notice on screen (Windows) and log only (Linux):
runtime/ram_warn.c's start line, a notice due after the critical samples, its wait and shown lines with the numbers,
the end of the stretch, and no second notice within the gap. No game files.

Usage: python tests/ram_warn_check.py
"""


def main():
    if len(sys.argv) > 1:
        print(DESCRIPTION)
        return 0
    work = ROOT / 'build' / 'test' / 'ram_warn'
    work.mkdir(parents=True, exist_ok=True)
    env = environment()
    rc = 0
    for screen in ('1', '0'):
        exe = work / (f'ram_warn_check_{screen}' + ('.exe' if os.name == 'nt' else ''))
        subprocess.check_call([compiler(), '-std=gnu11', '-O1', '-Wall', '-Werror', '-Wno-bitwise-instead-of-logical',
                               f'-DRAM_WARN_SCREEN={screen}', *runtime_include.flags(),
                               str(ROOT / 'tests' / 'ram_warn_check.c'), '-o', str(exe)], env=env)
        rc |= subprocess.run([str(exe)], env=env).returncode
    return rc


if __name__ == '__main__':
    sys.exit(main())
