import os
import shutil
import sys
from collections import namedtuple
from pathlib import Path

REAL_DISPLAY = 'NX2SARIA_TESTS_REAL_DISPLAY'
UNDER_XVFB = 'NX2SARIA_TESTS_XVFB'
DESKTOP = ('DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY')
SESSION = {'XDG_SESSION_TYPE': 'x11', 'GDK_BACKEND': 'x11', 'DBUS_SESSION_BUS_ADDRESS': 'disabled:'}

Plan = namedtuple('Plan', 'action xvfb_run env')


def plan(system=None, env=None, find=shutil.which):
    system = sys.platform if system is None else system
    env = os.environ if env is None else env
    if not system.startswith('linux') or env.get('CI') or env.get(REAL_DISPLAY) == '1' or env.get(UNDER_XVFB) == '1':
        return Plan('run', None, None)
    xvfb_run = find('xvfb-run')
    if not xvfb_run:
        return Plan('refuse', None, None)
    inner = {k: v for k, v in env.items() if k not in DESKTOP}
    inner.update(SESSION)
    inner[UNDER_XVFB] = '1'
    return Plan('xvfb', xvfb_run, inner)


def command():
    orig = getattr(sys, 'orig_argv', None)
    if orig:
        return [sys.executable, *orig[1:]]
    return [sys.executable, str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]


def keep_off_the_desktop(who=None, system=None, env=None, find=shutil.which, argv=None, execve=os.execve,
                         say=None, leave=sys.exit):
    who = who or Path(sys.argv[0]).stem or 'tests'
    say = say or (lambda line: os.write(2, (line + '\n').encode()))
    p = plan(system, env, find)
    if p.action == 'run':
        return
    if p.action == 'refuse':
        say(f'{who}: no xvfb-run, so the tests do not run on this desktop (install xvfb, or set {REAL_DISPLAY}=1 to '
            'use the desktop on purpose)')
        leave(2)
        return
    say(f'{who}: the tests run under xvfb-run, not on this desktop ({REAL_DISPLAY}=1 keeps the desktop)')
    try:
        execve(p.xvfb_run, [p.xvfb_run, '-a', '--', *(argv or command())], p.env)
    except OSError as e:
        say(f'{who}: xvfb-run did not start ({e}), so the tests do not run on this desktop')
        leave(2)
