# needs: clang
import os
import subprocess
import sys

from c_build import ROOT, compiler, environment
import runtime_include


def main():
    work = ROOT / 'build' / 'test' / 'up_defer'
    work.mkdir(parents=True, exist_ok=True)
    env = environment()
    src = str(ROOT / 'tests' / 'up_defer_check.c')
    rc = 0
    for lang, flags in (('c', ['-std=gnu11']), ('c++', ['-x', 'c++', '-std=gnu++17', '-pedantic'])):
        exe = work / (f'up_defer_check_{lang.replace("+", "x")}' + ('.exe' if os.name == 'nt' else ''))
        subprocess.check_call([compiler()] + flags + ['-O1', '-Wall', '-Wextra', '-Werror', *runtime_include.flags(),
                               src, '-o', str(exe)], env=env)
        print(f'up_defer_check: as {lang}:', flush=True)
        rc |= subprocess.run([str(exe)], env=env).returncode
    return rc


if __name__ == '__main__':
    sys.exit(main())
