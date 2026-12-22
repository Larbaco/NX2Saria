# needs: clang
import re
import sys

from c_build import PLATFORM_ALONE, PLATFORM_LIBS, ROOT, build, function, run
import runtime_include

LAYOUT = '''// A stand-in for the generated layout.h (tests/hang_watch_check.py).
#pragma once
#define MOD_MAIN_BASE 0x7000000000ull
#define MOD_MAIN_SIZE 0x4ea0000ull
'''


def static_checks():
    kernel = re.sub(r'//[^\n]*', '', (ROOT / 'runtime' / 'hle' / 'kernel.c').read_text(encoding='utf-8'))
    bad = 0
    walk = function(kernel, 'static int wait_pass(')
    ok = 'rt_log' not in walk
    print(f'static: kernel.c wait_pass formats its lines and logs none: {"ok" if ok else "FAIL"}', flush=True)
    bad += not ok
    for sig in ('void kern_wait_report(void)', 'static void wait_watch(void *arg)'):
        body = function(kernel, sig)
        held = body[body.index('wait_pass('):body.index('unlock()')]
        ok = 'rt_log' not in held and 'wait_lines_log(' in body[body.index('unlock()'):]
        print(f'static: kernel.c {sig.split("(")[0].split()[-1]} logs the waits after unlock: {"ok" if ok else "FAIL"}',
              flush=True)
        bad += not ok
    return bad


def main():
    bad = static_checks()
    work = ROOT / 'build' / 'test' / 'hang_watch'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    exe = build('hang_watch_check', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                '-march=x86-64-v3', sources=PLATFORM_ALONE, include=[*runtime_include.flags(), '-I', str(work)],
                libs=['-lm', *PLATFORM_LIBS])
    rc = run(exe, timeout=120)
    if bad:
        print('hang_watch_check: the static checks FAILED')
    return 1 if bad or rc else 0


if __name__ == '__main__':
    sys.exit(main())
