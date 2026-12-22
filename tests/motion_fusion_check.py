# needs: clang
import re
import subprocess
import sys

from c_build import PLATFORM_LIBS, PLATFORM_SOURCES, ROOT, compiler, environment, function, program
import runtime_include


def static_checks():
    src = re.sub(r'//[^\n]*', '', (ROOT / 'runtime' / 'input' / 'motion_fusion.c').read_text(encoding='utf-8'))
    bad = 0
    for sig in ('void motion_feed(', 'void motion_source('):
        body = function(src, sig)
        held = body[body.index('plat_mutex_lock('):body.rindex('plat_mutex_unlock(')]
        ok = 'rt_log' not in held
        print(f'static: motion_fusion.c {sig[5:-1]} logs after unlocking: {"ok" if ok else "FAIL"}', flush=True)
        bad += not ok
    return bad


def main():
    bad = static_checks()
    work = ROOT / 'build' / 'test' / 'motion_fusion'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program('motion_fusion_check')
    env = environment()
    rt = ROOT / 'runtime'
    common = [compiler(), '-O1', '-g', '-fno-strict-aliasing', *runtime_include.flags(rt), '-I', str(work)]
    objs = []
    for src in PLATFORM_SOURCES:
        obj = work / (src.stem + '.o')
        subprocess.check_call([*common, '-w', '-c', str(src), '-o', str(obj)], env=env)
        objs.append(obj)
    subprocess.check_call([*common, '-Wall', '-Wextra', '-Werror',
                           '-Wno-bitwise-instead-of-logical', '-Wno-unused-function',
                           str(ROOT / 'tests' / 'motion_fusion_check.c'), *map(str, objs), '-o', str(exe), '-lm', *PLATFORM_LIBS],
                          env=env)
    rc = subprocess.run([str(exe)], env=env, timeout=120).returncode
    if bad:
        print('motion_fusion_check: the static checks FAILED')
    return 1 if bad or rc else 0


if __name__ == '__main__':
    sys.exit(main())
