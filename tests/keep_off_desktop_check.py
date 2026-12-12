import ast
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import keep_off_desktop as kod  # noqa: E402

DESCRIPTION = """Check that no test opens a window or a program on the desktop it was started from.

A test that needs a display, imports Tk or the launcher's window, its Windows-and-desktop helpers (launcher.winsys,
launcher.errors), the web browser module, or starts the launcher or xdg-open, must call
keep_off_desktop.keep_off_the_desktop() at its top level before any of those imports, so that it starts again under
xvfb-run even when it is run alone. Also checks the guard's decision for each system and environment."""

WINDOW_MODULES = ('tkinter', 'webbrowser', 'launcher.ui', 'launcher.winsys', 'launcher.errors')
WINDOW_NAMES = {'ui', 'winsys', 'errors'}
NEEDS = re.compile(r'^# needs:(.*)$', re.M)


def window_import(node):
    if isinstance(node, ast.Import):
        return any(a.name == m or a.name.startswith(m + '.') for a in node.names for m in WINDOW_MODULES)
    if isinstance(node, ast.ImportFrom) and node.module:
        mod = node.module
        if any(mod == m or mod.startswith(m + '.') for m in WINDOW_MODULES):
            return True
        return mod == 'launcher' and any(a.name in WINDOW_NAMES for a in node.names)
    return False


def opens_windows(text, tree):
    m = NEEDS.search(text)
    if m and 'display' in [r.strip() for r in m.group(1).split(',')]:
        return 'it needs a display'
    if any(window_import(n) for n in ast.walk(tree)):
        return 'it imports a module that opens windows or programs on the desktop'
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    if 'xdg-open' in strings:
        return 'it starts xdg-open'
    for n in ast.walk(tree):
        if isinstance(n, ast.List):
            vals = [e.value for e in n.elts if isinstance(e, ast.Constant)]
            if any(vals[i:i + 2] == ['-m', 'launcher'] for i in range(len(vals))):
                return 'it starts the launcher'
    return ''


def guard_index(tree):
    for i, n in enumerate(tree.body):
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call):
            f = n.value.func
            if (isinstance(f, ast.Name) and f.id == 'keep_off_the_desktop') or (
                    isinstance(f, ast.Attribute) and f.attr == 'keep_off_the_desktop'):
                return i
    return None


def first_window_import(tree):
    for i, n in enumerate(tree.body):
        if any(window_import(x) for x in ast.walk(n)):
            return i
        if isinstance(n, (ast.Import, ast.ImportFrom)) and any(
                (getattr(n, 'module', None) or '').startswith('launcher') or a.name.startswith('launcher')
                for a in n.names):
            return i
    return len(tree.body)


def decisions():
    bad = []
    lin = {'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0', 'XAUTHORITY': '/x', 'DBUS_SESSION_BUS_ADDRESS': 'unix:p',
           'PATH': '/usr/bin'}
    have = lambda name: '/usr/bin/xvfb-run'
    p = kod.plan('linux', lin, have)
    if p.action != 'xvfb' or any(k in p.env for k in kod.DESKTOP) or p.env.get('DBUS_SESSION_BUS_ADDRESS') != 'disabled:' \
            or p.env.get('GDK_BACKEND') != 'x11' or p.env.get('XDG_SESSION_TYPE') != 'x11' \
            or p.env.get(kod.UNDER_XVFB) != '1' or p.env.get('PATH') != '/usr/bin':
        bad.append(f'a Linux desktop session is not moved under xvfb-run cleanly: {p}')
    if lin.get('DISPLAY') != ':0':
        bad.append('plan() changed the environment it was given')
    if kod.plan('linux', {'PATH': '/usr/bin'}, have).action != 'xvfb':
        bad.append('a shell with no display does not start again under xvfb-run')
    for extra in ({'CI': 'true'}, {kod.REAL_DISPLAY: '1'}, {kod.UNDER_XVFB: '1'}):
        if kod.plan('linux', {**lin, **extra}, have).action != 'run':
            bad.append(f'{extra} does not leave the run as it is')
    if kod.plan('linux', {**lin, 'CI': ''}, have).action != 'xvfb':
        bad.append('an empty CI counts as CI')
    for system in ('win32', 'darwin'):
        if kod.plan(system, lin, have).action != 'run':
            bad.append(f'{system} is not left as it is')
    if kod.plan('linux', lin, lambda name: None).action != 'refuse':
        bad.append('no xvfb-run does not refuse')
    said, left, ran = [], [], []
    kod.keep_off_the_desktop('t', 'linux', lin, lambda name: None, ['py', 'x'], lambda *a: ran.append(a), said.append,
                             left.append)
    if left != [2] or ran or len(said) != 1 or 'no xvfb-run' not in said[0]:
        bad.append(f'no xvfb-run: {said} {left} {ran}')
    said, left, ran = [], [], []
    kod.keep_off_the_desktop('t', 'linux', lin, have, ['py', 'x'], lambda *a: ran.append(a), said.append, left.append)
    if len(ran) != 1 or ran[0][0] != '/usr/bin/xvfb-run' or ran[0][1] != ['/usr/bin/xvfb-run', '-a', '--', 'py', 'x'] \
            or left or 'under xvfb-run' not in said[0]:
        bad.append(f'xvfb-run is not started with the same command: {ran} {said} {left}')

    def fails(*a):
        raise OSError('synthetic')
    said, left = [], []
    kod.keep_off_the_desktop('t', 'linux', lin, have, ['py'], fails, said.append, left.append)
    if left != [2] or 'did not start' not in said[-1]:
        bad.append(f'a failed exec falls through: {said} {left}')
    return bad


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    bad = decisions()
    guarded = []
    for path in sorted(list(HERE.glob('*_test.py')) + list(HERE.glob('*_check.py'))):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding='utf-8')
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            bad.append(f'{path.name}: {e}')
            continue
        why = opens_windows(text, tree)
        if not why:
            continue
        g = guard_index(tree)
        if g is None:
            bad.append(f'{path.name}: {why}, and it does not call keep_off_the_desktop()')
        elif g > first_window_import(tree):
            bad.append(f'{path.name}: {why}, and it calls keep_off_the_desktop() after importing the launcher')
        else:
            guarded.append(path.name)
    run = (HERE / 'run.py').read_text(encoding='utf-8')
    if "keep_off_the_desktop('run')" not in run or 'def keep_off_the_desktop' in run:
        bad.append('run.py does not use the shared keep_off_the_desktop()')
    for b in bad:
        print('FAIL', b)
    print(f'keep_off_desktop_check: {len(guarded)} tests that open windows call the guard first: '
          f'{"FAILED" if bad else "passed"}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
