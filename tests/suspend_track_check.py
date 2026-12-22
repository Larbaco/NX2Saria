# needs: clang
import sys

from c_build import RT, build, run


def main():
    exe = build('suspend_track_check', '-O1', '-Wall', '-Wextra', '-Werror', include=['-I', str(RT)])
    bad = run(exe) != 0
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
