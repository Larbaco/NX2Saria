# needs: clang
import os
import subprocess
import sys

from c_build import build, run


def main():
    exe = build('mem_need_check', '-O1', '-Wall', '-Werror')
    rc = run(exe)
    if len(sys.argv) > 1:
        rc |= probe(sys.argv[1])
    return rc


def probe(game):
    fails = 0
    for need, answer, warns in (('0', 'not checked', False), ('1', 'enough', False), ('1048576', 'short', True)):
        env = dict(os.environ, NX2SARIA_MEM_NEED_MB=need)
        r = subprocess.run([game, '--probe-memneed'], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors='replace')
        lines = r.stdout.splitlines()
        said = [ln for ln in lines if ln.startswith('probe-memneed:')]
        warned = [ln for ln in lines if 'mem: WARNING: this machine has' in ln]
        print('\n'.join(said + [ln[:160] + ' ...' for ln in warned]))
        if said and said[0].endswith('no limit known'):
            continue
        if r.returncode or len(said) != 1 or not said[0].endswith(': ' + answer) or bool(warned) != warns:
            fails += 1
            print('mem_need_check: FAIL: --probe-memneed with mem_need_mb = %s (exit code %d)' % (need, r.returncode))
    print('mem_need_check: the executable\'s answer %s' % ('FAILED' if fails else 'passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
