# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRELOAD = '__attribute__((tls_model("initial-exec"))) __thread char preload_tls[16384];\nchar *preload_touch(void) { return preload_tls; }\n'


def compiler():
    return os.environ.get('CC') or shutil.which('clang') or 'clang'


def main():
    if not sys.platform.startswith('linux'):
        print('thread_stack_check: skipped: glibc takes static TLS from thread stacks on Linux only')
        return 0
    work = ROOT / 'build' / 'test' / 'thread_stack'
    work.mkdir(parents=True, exist_ok=True)
    exe, lib, src = work / 'thread_stack_check', work / 'preload_tls.so', work / 'preload_tls.c'
    src.write_text(PRELOAD)
    subprocess.check_call([compiler(), '-std=gnu11', '-O1', '-Wall', '-Werror', '-I', str(ROOT / 'runtime' / 'platform'),
                           str(ROOT / 'tests' / 'thread_stack_check.c'), '-o', str(exe), '-lpthread'])
    subprocess.check_call([compiler(), '-O1', '-shared', '-fPIC', str(src), '-o', str(lib)])
    rc = subprocess.run([str(exe)]).returncode
    sys.stdout.flush()
    print("thread_stack_check: again with a preloaded library of 16 KiB of static TLS", flush=True)
    env = dict(os.environ, LD_PRELOAD=str(lib))
    rc |= subprocess.run([str(exe)], env=env).returncode
    return rc


if __name__ == '__main__':
    sys.exit(main())
