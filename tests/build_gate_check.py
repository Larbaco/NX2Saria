# needs: clang
import os
import subprocess
import sys

from c_build import build, run


def main():
    exe = build('build_gate_check', '-O1', '-Wall', '-Werror')
    rc = run(exe)
    if len(sys.argv) > 1:
        rc |= probe(sys.argv[1])
    return rc


def probe(game):
    fails = 0
    for free_mb, must in ((None, None), ('0', 'an ordinary build is admitted now'),
                          ('1048576', 'an ordinary build is refused now')):
        env = dict(os.environ)
        env.pop('NX2SARIA_BUILD_FREE_MB', None)
        if free_mb is not None:
            env['NX2SARIA_BUILD_FREE_MB'] = free_mb
        r = subprocess.run([game, '--probe-buildgate'], env=env, capture_output=True, text=True, errors='replace')
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith('probe-buildgate:')]
        print('\n'.join(lines))
        ok = r.returncode == 0 and lines and lines[-1].endswith('passed') and (must is None or must in lines[-1])
        if free_mb == '0':
            ok = ok and any('16 of 16 ordinary builds admitted' in ln and 'admitted' in ln.split(';')[-1] for ln in lines)
        if free_mb == '1048576':
            ok = ok and any('0 of 16 ordinary builds admitted' in ln and 'refused' in ln.split(';')[-1] for ln in lines)
        if not ok:
            fails += 1
            print('build_gate_check: FAIL: --probe-buildgate with build_free_mb %s (exit code %d)'
                  % (free_mb or 'as set', r.returncode))
    print('build_gate_check: the executable\'s gate %s' % ('FAILED' if fails else 'passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
