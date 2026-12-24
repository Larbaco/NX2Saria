# needs: clang
import subprocess
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, build, environment, run
import runtime_include

LAYOUT = '''// A stand-in for the generated layout.h (tests/logq_check.py).
#pragma once
#define MOD_MAIN_BASE 0x7000000000ull
#define MOD_MAIN_SIZE 0x4ea0000ull
'''


def main():
    work = ROOT / 'build' / 'test' / 'logq'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    env = environment()
    exe = build('logq_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                '-march=x86-64-v3', sources=PLATFORM_ALONE, include=[*runtime_include.flags(), '-I', str(work)],
                libs=['-lm', *PLATFORM_LIBS])
    failed = run(exe, timeout=300)
    return ends(exe, work, env) or failed


END_LINES = 200


def ends(exe, work, env):
    bad = 0
    for how, code in (('exit', 0), ('fatal', 70)):
        path = work / f'end_{how}.log'
        path.unlink(missing_ok=True)
        rc = subprocess.run([str(exe), how, path.name], cwd=work, env=env, timeout=60).returncode
        want = ''.join(f't 0 {i} \n' for i in range(END_LINES)) + ('FATAL: the end\n' if how == 'fatal' else '')
        got = path.read_bytes() if path.exists() else b''
        if rc != code or got != want.encode():
            print(f'FAIL: a process ended by "{how}": exit code {rc}, want {code}; its log holds {len(got)} bytes, '
                  f'{"the" if got == want.encode() else "not the"} {len(want)} it logged')
            bad = 1
    print(f'logq_check: the end of a process: {"FAILED" if bad else "ok"}')
    return bad


if __name__ == '__main__':
    sys.exit(main())
