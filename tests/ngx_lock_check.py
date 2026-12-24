# needs: clang
import re
import subprocess
import sys

from c_build import ROOT, compiler, environment, program
import runtime_include

SOURCE = ROOT / 'runtime' / 'vk' / 'vk_dlaa.c'
ENTRY = re.compile(r'N\.(?:init|req_ext|caps|alloc_params|destroy_params|create|evaluate|release|shutdown1)\s*\(|'
                   r'N\.feat_inst_req\)\s*\(|\(NgxParam \*\)\)cb\)\s*\(')


def unlocked(text):
    bad = []
    for no, line in enumerate(text.splitlines(), 1):
        for m in ENTRY.finditer(line):
            if 'NGX_CALL(' not in line[:m.start()]:
                bad.append((no, line.strip()))
    return bad


def main():
    bad = unlocked(SOURCE.read_text(encoding='utf-8'))
    for no, line in bad:
        print(f'ngx_lock_check: {SOURCE.relative_to(ROOT).as_posix()}:{no}: an NGX call outside NGX_CALL: {line}')
    print(f'ngx_lock_check: {len(bad)} NGX calls in vk_dlaa.c outside the lock')
    work = ROOT / 'build' / 'test' / 'ngx_lock'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program('ngx_lock_check')
    env = environment()
    subprocess.check_call([compiler(), '-std=gnu11', '-O1', '-Wall', '-Werror', '-pthread', *runtime_include.flags(),
                           str(ROOT / 'tests' / 'ngx_lock_check.c'), '-o', str(exe)], env=env)
    run = subprocess.run([str(exe)], env=env).returncode
    return 1 if bad or run else 0


if __name__ == '__main__':
    sys.exit(main())
