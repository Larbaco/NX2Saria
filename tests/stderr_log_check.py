# needs: linux, clang
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
import runtime_include

ROOT = Path(__file__).resolve().parents[1]


def compiler():
    return os.environ.get('CC') or shutil.which('clang') or 'clang'


def body(text, sig):
    start = text.index(sig)
    depth, end = 1, text.index('{', start) + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


def route():
    main = (ROOT / 'runtime' / 'main.c').read_text(encoding='utf-8')
    own = (ROOT / 'runtime' / 'diag' / 'stderr_log.c').read_text(encoding='utf-8')
    steps = [('stderr_log.c sl_emit() writes with rt_log()', 'rt_log(' in body(own, 'static void sl_emit(')),
             ('main.c rt_log() ends in rt_log_raw()', 'rt_log_raw(' in body(main, 'void rt_log(const char *fmt, ...) {')),
             ('main.c rt_log_raw() writes the personal folders short',
              bool(re.search(r'log_privacy_find\(.*log_privacy_rewrite\(', body(main, 'void rt_log_raw('), re.S)))]
    bad = 0
    for what, ok in steps:
        print(f'  route: {what}: {"ok" if ok else "FAIL"}')
        bad += not ok
    return bad


def main():
    work = ROOT / 'build' / 'test' / 'stderr_log'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / 'stderr_log_check'
    subprocess.check_call([compiler(), '-std=gnu11', '-O1', '-g', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                           '-march=x86-64-v3', '-Wno-bitwise-instead-of-logical', '-pthread', *runtime_include.flags(),
                           str(ROOT / 'tests' / 'stderr_log_check.c'), str(ROOT / 'runtime' / 'log_privacy.c'),
                           '-o', str(exe)])
    bad = route()
    rc = subprocess.run([str(exe)], timeout=60).returncode
    return 1 if bad or rc else 0


if __name__ == '__main__':
    sys.exit(main())
