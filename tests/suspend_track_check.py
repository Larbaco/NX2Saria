# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'runtime'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'


def main():
    work = ROOT / 'build' / 'test' / 'suspend_track'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('suspend_track_check.exe' if os.name == 'nt' else 'suspend_track_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([compiler(), '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(RT),
                           str(ROOT / 'tests' / 'suspend_track_check.c'), '-o', str(exe)], env=env)
    bad = subprocess.run([str(exe)], env=env).returncode != 0
    plat = {'platform.h': 'uint64_t plat_suspended_ns(const char **clocks);',
            'linux.c': 'CLOCK_BOOTTIME', 'win32.c': 'QueryUnbiasedInterruptTime'}
    for name, needle in plat.items():
        ok = needle in (RT / 'platform' / name).read_text(encoding='utf-8')
        print(f'static: platform/{name} has the sleep clock ({needle}): {"ok" if ok else "FAIL"}')
        bad = bad or not ok
    perf = (RT / 'diag' / 'perf.c').read_text(encoding='utf-8')
    ok = perf.count('session_summary_tick(now)') == 1
    print(f'static: perf.c perf_present samples the sleep clocks once per present call: {"ok" if ok else "FAIL"}')
    return 1 if bad or not ok else 0


if __name__ == '__main__':
    sys.exit(main())
