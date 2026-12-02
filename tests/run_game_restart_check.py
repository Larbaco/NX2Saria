# needs: linux
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USAGE = """Run tools/run_game.py on a stand-in game that restarts itself as the game's Restart does (a new process that
carries NX2SARIA_RESTART_WAIT=<pid>.<start> of the one that started it, which then exits), and check that the runner
waits for the new process, reports its exit code and puts its lines in the same log; and that --wall stops the new
process too. Linux only (the runner follows a restart as the subreaper of the game). No game files, no GPU."""

FAKE = '''#!/usr/bin/env python3
import os, subprocess, sys, time
child_sleep = float(os.environ.get('FAKE_CHILD_SLEEP', '1'))
if os.environ.get('FAKE_CHILD'):
    print('fake: the restarted game runs', flush=True)
    time.sleep(child_sleep)
    print('fake: the restarted game ends', flush=True)
    sys.exit(7)
print('fake: the first game restarts itself', flush=True)
env = dict(os.environ, FAKE_CHILD='1', NX2SARIA_RESTART_WAIT='%d.1' % os.getpid())
subprocess.Popen([sys.argv[0]] + sys.argv[1:], env=env)
sys.exit(0)
'''


def run(exe_dir, tag, wall, sleep):
    env = dict(os.environ, FAKE_CHILD_SLEEP=str(sleep))
    env.pop('FAKE_CHILD', None)
    t0 = time.time()
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'run_game.py'), str(exe_dir), '--seconds', '1', '--wall',
                        str(wall), '--tag', tag], env=env, capture_output=True, text=True, timeout=120)
    log = (exe_dir / 'logs' / f'{tag}.log').read_text(encoding='utf-8', errors='replace')
    return r.returncode, log, time.time() - t0


def main():
    if not sys.platform.startswith('linux'):
        print('run_game_restart_check: Linux only')
        return 0
    fails = []
    with tempfile.TemporaryDirectory() as tmp:
        exe_dir = Path(tmp)
        game = exe_dir / 'ocarina'
        game.write_text(FAKE)
        game.chmod(0o755)
        (exe_dir / 'profile').mkdir()
        rc, log, took = run(exe_dir, 'restart-check', 30, 1)
        print(log)
        if rc != 7:
            fails.append(f'exit code {rc}, expected the exit code of the restarted game, 7')
        if 'restarted itself as pid' not in log or 'fake: the restarted game ends' not in log:
            fails.append('the log lacks the restart line or the lines of the restarted game')
        rc, log, took = run(exe_dir, 'restart-wall-check', 4, 60)
        print(log)
        if rc != 124 or 'stopped the restarted game at --wall' not in log:
            fails.append(f'--wall did not stop the restarted game (exit code {rc})')
        if took > 30:
            fails.append(f'the wall case took {took:.0f} s')
        left = subprocess.run(['pgrep', '-f', str(game)], capture_output=True, text=True).stdout.split()
        if left:
            fails.append(f'a stand-in game is still running: {left}')
    for f in fails:
        print('FAIL:', f)
    print('run_game_restart_check:', 'FAILED' if fails else 'ok')
    return 1 if fails else 0


if __name__ == '__main__':
    if len(sys.argv) > 1:
        print(USAGE)
        sys.exit(2)
    sys.exit(main())
