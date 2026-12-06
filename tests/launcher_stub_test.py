import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from launcher import activation, locks, stub_bridge  # noqa: E402
from launcher.paths import Layout  # noqa: E402
import make_shell  # noqa: E402

CASES = json.loads((ROOT / 'tests' / 'activation_selection.json').read_text(encoding='utf-8'))
OLD_APP, NEW_APP = '0.30.0', '0.31.0'
OLD_SHELL, NEW_SHELL = '0123456789abcdef', 'fedcba9876543210'
NONCE = 'a' * 32
ELECTRON = 'NX2Saria-Electron.exe'
PYTHON = 'pythonw.exe'
BUILT = {}


def toolchain():
    if os.name == 'nt':
        for name in (os.environ.get('CC'), 'gcc', 'x86_64-w64-mingw32-gcc', r'C:\msys64\ucrt64\bin\clang.exe'):
            if name and shutil.which(name):
                return shutil.which(name), []
        return None
    cc, wine = shutil.which('x86_64-w64-mingw32-gcc'), shutil.which('wine')
    return (cc, [wine]) if cc and wine else None


def setUpModule():
    found = toolchain()
    if not found:
        raise unittest.SkipTest('needs Windows with a C compiler, or x86_64-w64-mingw32-gcc and wine')
    cc, runner = found
    build = tempfile.TemporaryDirectory(prefix='nx2saria-stub-')
    unittest.addModuleCleanup(build.cleanup)
    flags = ['-municode', '-mwindows', '-O2', '-Wall', '-static']
    stub, fake = Path(build.name) / 'NX2Saria.exe', Path(build.name) / 'fake.exe'
    subprocess.run([cc, *flags, str(ROOT / 'launcher' / 'native' / 'nx2saria.c'), '-o', str(stub), '-lshell32',
                    '-lole32', '-luuid'], check=True)
    subprocess.run([cc, *flags, str(ROOT / 'tests' / 'fixtures' / 'stub_fake_ui.c'), '-o', str(fake), '-lshell32'],
                   check=True)
    env = dict(os.environ)
    if runner:
        prefix = Path(env.get('WINEPREFIX') or ROOT / 'build' / 'test' / 'wine-stub')
        prefix.mkdir(parents=True, exist_ok=True)
        env.update(WINEPREFIX=str(prefix), WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml=')
        subprocess.run([runner[0], 'cmd', '/c', 'exit'], env=env, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=600)
    BUILT.update(stub=stub, fake=fake, runner=runner, env=env)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
        shutil.copy2(BUILT['stub'], self.root / 'NX2Saria.exe')

    def put(self, rel, text=''):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path

    def read(self, rel):
        path = self.root / rel
        return path.read_text(encoding='utf-8') if path.is_file() else None

    def fake(self, rel, tag, plan=None):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BUILT['fake'], path)
        (path.parent / 'id.txt').write_text(tag + '\n', encoding='utf-8')
        if plan is not None:
            (path.parent / 'plan.txt').write_text(plan, encoding='utf-8')

    def app(self, version, accepts='1\n'):
        self.put(f'app/{version}/launcher/start.pyw')
        if accepts is not None:
            self.put(f'app/{version}/electron/shell-accepts.txt', accepts)

    def shell(self, shell_id, plan='marker\n', interface='1\n'):
        self.put(f'shell/{shell_id}/interface.txt', interface)
        self.fake(f'shell/{shell_id}/{ELECTRON}', shell_id, plan)

    def python(self, folder='python', tag='old', plan=None):
        self.fake(f'{folder}/{PYTHON}', tag, plan)

    def ordinary(self, ui='auto', electron='marker\n', tk=None):
        self.app(OLD_APP)
        self.put('app/current.txt', f'{OLD_APP}\n')
        self.shell(OLD_SHELL, electron)
        self.put('shell/current.txt', f'{OLD_SHELL}\n')
        self.python(plan=tk)
        if ui:
            self.put('data/launcher-ui.json', json.dumps({'ui': ui}))

    def updated(self, new='marker\n', old='marker\n', tk=None, **change):
        values = {'state': 'applied', 'from_app': OLD_APP, 'to_app': NEW_APP, 'from_shell': OLD_SHELL,
                  'to_shell': NEW_SHELL, 'python': 'same', 'nonce': NONCE, 'from_ui': 'electron', **change}
        self.app(OLD_APP)
        self.app(NEW_APP)
        self.put('app/current.txt', f'{NEW_APP}\n')
        self.put('app/previous.txt', f'{OLD_APP}\n')
        self.shell(OLD_SHELL, old)
        self.shell(NEW_SHELL, new)
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.put('shell/previous.txt', f'{OLD_SHELL}\n')
        self.put('data/launcher-ui.json', '{"ui": "auto"}')
        self.python(plan=tk)
        activation.begin_trial(self.layout, activation.Journal(**values))

    def command(self, *args):
        return [*BUILT['runner'], str(self.root / 'NX2Saria.exe'), *args]

    def environment(self, confirm_ms):
        env = dict(BUILT['env'], NX2SARIA_CONFIRM_MS=str(confirm_ms))
        for name in ('NX2SARIA_READY_FILE', 'NX2SARIA_ENTRY', 'NX2SARIA_LAUNCHER_ROOT'):
            env.pop(name, None)
        return env

    def start(self, *args, confirm_ms=20000):
        out = self.root / 'stdout.txt'
        with open(out, 'wb') as f:
            done = subprocess.run(self.command(*args), env=self.environment(confirm_ms), stdout=f,
                                  stderr=subprocess.DEVNULL, timeout=180)
        self.stdout = out.read_bytes().decode('utf-8', 'replace')
        return done.returncode

    def calls(self):
        out = []
        for line in (self.read('calls.txt') or '').splitlines():
            exe, tag, ready, entry, *args = line.split('\t')
            out.append({'exe': exe, 'tag': tag, 'ready': ready, 'entry': entry, 'args': args})
        return out

    def who(self):
        return [(c['exe'], c['tag']) for c in self.calls()]

    def log(self):
        lines = (self.read('data/logs/launcher.log') or '').splitlines()
        for line in lines:
            self.assertRegex(line, r'^\d\d:\d\d:\d\d stub: ')
        return [line[len('00:00:00 stub: '):] for line in lines]

    def said(self, start):
        found = [line for line in self.log() if line.startswith(start)]
        self.assertTrue(found, f'no line starting {start!r} in {self.log()}')
        return found[0]

    def journal(self):
        return activation.read_journal(self.layout)

    def hold_lock(self):
        self.layout.data.mkdir(parents=True, exist_ok=True)
        if not BUILT['runner']:
            lock = locks.FileLock(self.layout.instance_lock, 'the test')
            self.addCleanup(lock.release)
            return lock.release
        held, stop = self.root / 'held', self.root / 'stop'
        holder = subprocess.Popen([*BUILT['runner'], str(BUILT['fake']), '--hold', str(self.layout.instance_lock),
                                   str(held), str(stop)], env=BUILT['env'], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)

        def release():
            stop.write_text('stop')
            holder.wait(timeout=90)

        self.addCleanup(release)
        deadline = time.monotonic() + 60
        while not held.exists():
            self.assertIsNone(holder.poll(), 'the lock holder ended')
            self.assertLess(time.monotonic(), deadline, 'the lock was not taken')
            time.sleep(0.05)
        return release

    def assert_reverted(self):
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertIsNone(self.read('app/previous.txt'))
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertIsNone(self.read('shell/previous.txt'))
        self.assertIsNone(self.read('data/update-trial.txt'))


class CommandTest(Base):
    def test_stub_info_prints_and_touches_nothing(self):
        self.assertEqual(self.start('--stub-info'), 0)
        self.assertEqual(self.stdout.splitlines(), ['name=NX2Saria-stub', 'revision=4',
                                                    'capabilities=electron ready-marker journal-revert swap-runtime '
                                                    'stub-bridge'])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['NX2Saria.exe', 'stdout.txt'])

    def test_swap_runtime_with_nothing_waiting(self):
        self.python()
        self.assertEqual(self.start('--swap-runtime'), 3)
        self.assertEqual(self.calls(), [])

    def test_swap_runtime_records_the_old_folder_before_moving_it(self):
        self.updated(python='next')
        self.python('python.next', 'new')
        self.assertEqual(self.start('--swap-runtime'), 0)
        step = self.journal().python
        self.assertRegex(step, r'^python\.old-\d+$')
        self.assertEqual(self.read(f'{step}/id.txt'), 'old\n')
        self.assertEqual(self.read('python/id.txt'), 'new\n')
        self.assertFalse((self.root / 'python.next').exists())
        self.said(f'swap runtime done old={step} trial={NONCE}')
        self.assertEqual(self.calls(), [])

    def test_swap_runtime_resumes_a_swap_cut_in_the_middle(self):
        self.updated(python='python.old-5')
        shutil.rmtree(self.root / 'python')
        self.python('python.old-5', 'old')
        self.python('python.next', 'new')
        self.assertEqual(self.start('--swap-runtime'), 0)
        self.assertEqual(self.read('python/id.txt'), 'new\n')
        self.assertEqual(self.journal().python, 'python.old-5')

    def test_swap_runtime_leaves_things_alone_when_the_lock_is_held_or_the_apply_unfinished(self):
        self.updated(state='applying', python='next')
        self.python('python.next', 'new')
        self.assertEqual(self.start('--swap-runtime'), 6)
        release = self.hold_lock()
        self.assertEqual(self.start('--swap-runtime'), 4)
        release()
        self.assertTrue((self.root / 'python.next').is_dir())
        self.assertEqual(self.read('python/id.txt'), 'old\n')
        self.assertEqual(self.journal().python, 'next')


class SelectionTest(Base):
    def test_no_shell_is_the_python_path_with_the_arguments_as_given(self):
        self.app(OLD_APP)
        self.put('app/current.txt', f'{OLD_APP}\n')
        self.python()
        self.assertEqual(self.start('--from', 'C:\\a folder', '--x'), 0)
        call, = self.calls()
        self.assertEqual(call['exe'], PYTHON)
        self.assertTrue(call['args'][0].endswith(f'\\app\\{OLD_APP}\\launcher\\start.pyw'), call['args'])
        self.assertEqual(call['args'][1:], ['--from', 'C:\\a folder', '--x'])
        self.assertEqual((call['ready'], call['entry']), ('', ''))
        self.said(f'start ui=tk reason=argument setting=ask app={OLD_APP} shell=none')

    def test_tk_is_removed_from_the_line(self):
        self.ordinary()
        self.assertEqual(self.start('--from', 'C:\\a "b"\\', '--tk'), 0)
        self.assertEqual(self.calls()[0]['args'][1:], ['--from', 'C:\\a "b"\\'])
        self.said('start ui=tk reason=flag_tk')

    def test_a_tk_setting_over_a_current_shell_still_names_the_shell(self):
        self.ordinary(ui='tk')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.who(), [(PYTHON, 'old')])
        self.assertIn(f'start ui=tk reason=setting_tk setting=tk app={OLD_APP} shell={OLD_SHELL} interface=1 '
                      'trial=none lock=free', self.log())

    def test_ask_starts_tk_with_the_offer_flag(self):
        self.ordinary(ui='ask')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.who(), [(PYTHON, 'old')])
        self.assertEqual(self.calls()[0]['args'][1:], ['--offer-electron'])
        self.said(f'start ui=ask reason=setting_ask setting=ask app={OLD_APP} shell={OLD_SHELL} interface=1')

    def test_the_shared_cases_through_the_program(self):
        for number, case in enumerate(CASES):
            with self.subTest(case['name']):
                self.root = self.layout.root / str(number)
                self.root.mkdir()
                shutil.copy2(BUILT['stub'], self.root / 'NX2Saria.exe')
                self.app(OLD_APP, None if case['accepts'] is None else ''.join(f'{i}\n' for i in case['accepts']))
                self.put('app/current.txt', f'{OLD_APP}\n')
                self.python()
                self.put('data/launcher-ui.json', json.dumps({'ui': case['ui']}))
                if case['shell']:
                    self.shell(case['shell'], interface=f'{case["interface"]}\n')
                    self.put('shell/current.txt', f'{case["shell"]}\n')
                self.put('shell/failed.txt', ''.join(f'{i}\n' for i in case['failed']))
                self.assertEqual(self.start(*case['argv']), 0)
                self.said(f'start ui={case["want"]} reason={case["reason"]} ')
                call = self.calls()[0]
                self.assertEqual(call['exe'], ELECTRON if case['want'] == 'electron' else PYTHON)
                args = call['args'] if case['want'] == 'electron' else call['args'][1:]
                offer = ['--offer-electron'] if case['want'] == 'ask' else []
                self.assertEqual(args, case['args'] + offer)


class ConfirmationTest(Base):
    def test_an_ordinary_start(self):
        self.ordinary()
        self.assertEqual(self.start(), 0)
        call, = self.calls()
        self.assertEqual((call['exe'], call['tag'], call['args']), (ELECTRON, OLD_SHELL, []))
        self.assertRegex(call['ready'], r'\\data\\ready\\[0-9a-f]{32}$')
        self.assertTrue(call['entry'].endswith('\\NX2Saria.exe'), call['entry'])
        self.assertEqual(list((self.root / 'data' / 'ready').iterdir()), [])
        self.assertEqual(activation.read_health(self.layout), (OLD_SHELL, 1))
        self.said('electron confirmed in ')
        self.said(f'shell {OLD_SHELL} start confirmed=yes streak=1/3')

    def test_a_confirmed_trial_is_committed(self):
        self.updated()
        self.assertEqual(self.start('--continue-update', OLD_APP), 0)
        call, = self.calls()
        self.assertEqual((call['tag'], call['args']), (NEW_SHELL, ['--continue-update', OLD_APP]))
        self.assertTrue(call['ready'].endswith(f'\\data\\ready\\{NONCE}'), call['ready'])
        self.assertIsNone(self.journal())
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertRegex(self.said(f'trial {NONCE} confirmed'), r' confirmed in \d+ ms$')

    def test_a_confirmed_shell_and_its_children_outlive_the_stub(self):
        self.ordinary(electron='marker\nchild 3000\nsleep 3000\n')
        self.assertEqual(self.start(), 0)
        self.assertFalse((self.root / 'child-done').exists())
        deadline = time.monotonic() + 60
        while not (self.root / 'child-done').exists():
            self.assertLess(time.monotonic(), deadline, 'the child of a confirmed shell was ended')
            time.sleep(0.1)

    def test_a_marker_left_by_an_earlier_attempt_does_not_count(self):
        self.updated(new='exit 4\n')
        self.put(f'data/ready/{NONCE}')
        self.assertEqual(self.start(), 0)
        self.said('rolled back reason=exit:4 ')

    def test_a_marker_then_a_quick_exit_is_confirmed(self):
        self.updated(new='marker\nexit 0\n')
        self.assertEqual(self.start(), 0)
        self.assertIsNone(self.journal())
        self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL)])

    def test_a_busy_marker_confirms_without_a_commit(self):
        self.updated(new='marker busy\n')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.journal().state, 'applied')
        self.assertEqual(activation.read_health(self.layout), ('', 0))
        self.said('electron up in ')


class FailureTest(Base):
    def test_an_exit_before_the_marker_reverts_and_starts_the_previous_shell(self):
        base = self.root
        for code in (0, 3):
            with self.subTest(code=code):
                self.root = base / str(code)
                self.layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
                self.root.mkdir()
                shutil.copy2(BUILT['stub'], self.root / 'NX2Saria.exe')
                self.updated(new=f'exit {code}\n')
                self.assertEqual(self.start('--continue-update', OLD_APP), 0)
                self.assert_reverted()
                self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
                self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL), (ELECTRON, OLD_SHELL)])
                self.assertEqual(self.calls()[1]['args'], ['--rolled-back', NEW_APP])
                self.assertNotEqual(self.calls()[1]['ready'][-32:], NONCE)
                self.said(f'rolled back reason=exit:{code} app {OLD_APP}<-{NEW_APP}:restored shell '
                          f'{OLD_SHELL}<-{NEW_SHELL}:restored python kept failed={NEW_SHELL} trial={NONCE}')
                self.assertEqual(activation.read_health(self.layout), (OLD_SHELL, 1))

    def test_no_marker_before_the_deadline_ends_the_process_tree(self):
        self.updated(new='child 6000\nsleep 60000\n')
        started = time.monotonic()
        self.assertEqual(self.start(confirm_ms=2000), 0)
        self.assertLess(time.monotonic() - started, 40)
        self.said('electron failed reason=timeout ')
        self.said('rolled back reason=timeout ')
        self.assert_reverted()
        time.sleep(8)
        self.assertFalse((self.root / 'child-done').exists(), 'a child of the shell outlived the deadline')

    def test_one_hop_then_tk(self):
        self.updated(new='exit 1\n', old='exit 2\n')
        self.assertEqual(self.start(), 0)
        self.assert_reverted()
        self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL), (ELECTRON, OLD_SHELL), (PYTHON, 'old')])
        last = self.calls()[2]['args']
        self.assertTrue(last[0].endswith(f'\\app\\{OLD_APP}\\launcher\\start.pyw'), last)
        self.assertEqual(last[1:], ['--rolled-back', NEW_APP])
        self.said('electron failed reason=exit:2 ')

    def test_a_first_shell_goes_back_to_tk(self):
        self.updated(new='exit 1\n', from_shell='', from_ui='tk', to_app=OLD_APP)
        self.put('app/current.txt', f'{OLD_APP}\n')
        self.assertEqual(self.start(), 0)
        self.assertIsNone(self.read('shell/current.txt'))
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL), (PYTHON, 'old')])
        self.assertEqual(self.calls()[1]['args'][1:], ['--rolled-back', OLD_APP])

    def test_the_new_runtime_is_swapped_in_and_back_out(self):
        self.updated(new='exit 1\n', old='exit 1\n', python='next')
        self.python('python.next', 'new')
        self.assertEqual(self.start(), 0)
        self.assert_reverted()
        self.said('swap runtime done old=python.old-')
        self.assertEqual(self.read('python/id.txt'), 'old\n')
        self.assertEqual(self.read('python.failed/id.txt'), 'new\n')
        self.assertEqual(self.who()[-1], (PYTHON, 'old'))
        self.assertIn(' python restored ', self.said('rolled back reason=exit:1 '))

    def test_without_a_journal_tk_opens_that_once(self):
        self.ordinary(electron='exit 5\n')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.who(), [(ELECTRON, OLD_SHELL), (PYTHON, 'old')])
        self.assertEqual(self.calls()[1]['args'][1:], [])
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertEqual(activation.read_health(self.layout), (OLD_SHELL, 0))
        self.said('electron failed reason=exit:5 ')

    def test_a_shell_without_its_program(self):
        self.updated()
        (self.root / 'shell' / NEW_SHELL / ELECTRON).unlink()
        self.assertEqual(self.start(), 0)
        self.assert_reverted()
        self.said('rolled back reason=spawn:')
        self.assertEqual(self.who(), [(ELECTRON, OLD_SHELL)])

    def test_a_lock_taken_while_the_shell_starts_stops_the_revert(self):
        self.updated(new='sleep 8000\nexit 1\n')
        process = subprocess.Popen(self.command(), env=self.environment(30000), stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 60
        while not self.calls():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        release = self.hold_lock()
        process.wait(timeout=120)
        release()
        self.said('revert skipped, lock held reason=exit:1')
        self.assertEqual(self.journal().state, 'applied')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL), (PYTHON, 'old')])


class ApplyingTest(Base):
    def test_an_unfinished_apply_is_reverted_before_anything_runs(self):
        self.updated(state='applying', python='python.old-7')
        self.python('python.old-7', 'older')
        self.assertEqual(self.start(), 0)
        self.assert_reverted()
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertEqual(self.read('python/id.txt'), 'older\n')
        self.assertEqual(self.who(), [(ELECTRON, OLD_SHELL)])
        self.assertEqual(self.calls()[0]['args'], [])
        self.said('rolled back reason=applying ')

    def test_with_the_lock_held_it_is_left_and_the_start_is_ordinary(self):
        self.updated(state='applying', python='next')
        self.python('python.next', 'new')
        release = self.hold_lock()
        self.assertEqual(self.start(), 0)
        release()
        self.said('revert skipped, lock held reason=applying')
        self.said('swap runtime skipped: lock held')
        self.assertEqual(self.journal().state, 'applying')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertTrue((self.root / 'python.next').is_dir())
        call, = self.calls()
        self.assertEqual(call['tag'], NEW_SHELL)
        self.assertNotEqual(call['ready'][-32:], NONCE)
        self.assertEqual(activation.read_health(self.layout), ('', 0))

    def test_with_the_lock_held_a_failure_reverts_nothing(self):
        self.updated(new='exit 1\n', state='applying')
        release = self.hold_lock()
        self.assertEqual(self.start(), 0)
        release()
        self.said('revert skipped, lock held reason=exit:1')
        self.assertEqual(self.journal().state, 'applying')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL), (PYTHON, 'old')])

    def test_the_relaunch_after_an_update_waits_for_the_old_worker_to_let_go(self):
        self.updated(python='next')
        self.python('python.next', 'new')
        release = self.hold_lock()
        process = subprocess.Popen(self.command('--continue-update', OLD_APP), env=self.environment(20000),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        time.sleep(4)
        self.assertEqual(self.calls(), [])
        release()
        process.wait(timeout=120)
        self.assertRegex(self.said('relaunch after an update waited'), r' waited \d+ ms for the lock: free$')
        self.said('swap runtime done old=python.old-')
        self.said(f'trial {NONCE} confirmed in ')
        self.assertIsNone(self.journal())
        self.assertEqual(self.read('python/id.txt'), 'new\n')

    def test_an_invalid_journal_is_set_aside(self):
        self.ordinary()
        self.put('data/update-trial.txt', 'state=applied\n')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.read('data/update-trial.txt.bad'), 'state=applied\n')
        self.assertIsNone(self.read('data/update-trial.txt'))
        self.said('update-trial.txt is invalid (a key is missing)')


OLD_STUB = b'MZ the stub that was replaced'


class StubBridgeTest(Base):
    def swapped(self, tk=None, ui='tk', electron='marker\n', **change):
        self.ordinary(ui=ui, electron=electron, tk=tk)
        (self.root / 'NX2Saria.exe.old').write_bytes(OLD_STUB)
        values = {'state': 'applied', 'from_app': OLD_APP, 'to_app': OLD_APP, 'from_shell': OLD_SHELL,
                  'to_shell': OLD_SHELL, 'python': 'same', 'nonce': NONCE, 'from_ui': 'tk', 'stub': 'old', **change}
        activation.begin_trial(self.layout, activation.Journal(**values))
        return BUILT['stub'].read_bytes()

    def stubs(self):
        return {p.name: p.read_bytes() for p in self.root.glob('NX2*.exe*')}

    def test_a_tk_start_that_ends_well_confirms_the_new_stub(self):
        new = self.swapped()
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': new})
        self.assertIsNone(self.journal())
        self.said(f'trial {NONCE} confirmed by Tk, nothing pending app={OLD_APP}->{OLD_APP} python=same stub=old')
        self.said(f'stub bridge confirmed revision=4 old removed=1 kept=0 trial={NONCE}')

    def test_a_tk_start_that_stays_up_confirms_the_new_stub_and_leaves_the_shell_on_trial(self):
        self.shell(NEW_SHELL)
        new = self.swapped(tk='sleep 9000\n', to_shell=NEW_SHELL)
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': new})
        self.assertEqual((self.journal().stub, self.journal().to_shell), ('', NEW_SHELL))
        self.said(f'trial {NONCE} app confirmed by Tk, shell pending app={OLD_APP}->{OLD_APP} python=same stub=old')
        time.sleep(4)

    def test_an_electron_start_confirms_the_new_stub(self):
        new = self.swapped(ui='auto')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': new})
        self.assertIsNone(self.journal())
        self.said(f'trial {NONCE} confirmed in ')
        self.said(f'stub bridge confirmed revision=4 old removed=1 kept=0 trial={NONCE}')

    def test_a_failed_tk_start_puts_the_old_stub_back(self):
        new = self.swapped(tk='exit 1\n')
        self.assertEqual(self.start(), 1)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': OLD_STUB, 'NX2Saria.exe.failed': new})
        self.assertIsNone(self.journal())
        self.assertEqual(self.who(), [(PYTHON, 'old')])
        line = self.said('rolled back reason=exit:1 ')
        self.assertTrue(line.endswith(f'failed=none trial={NONCE} stub=restored'), line)

    def test_a_failed_electron_start_puts_the_old_stub_back_and_opens_tk_without_a_rollback_notice(self):
        new = self.swapped(ui='auto', electron='exit 3\n')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': OLD_STUB, 'NX2Saria.exe.failed': new})
        self.assertIsNone(self.journal())
        self.assertEqual(self.who(), [(ELECTRON, OLD_SHELL), (PYTHON, 'old')])
        self.assertEqual(self.calls()[1]['args'][1:], [])
        self.said('start ui=tk reason=electron_failed only the stub was on trial, this once')

    def test_a_failed_update_over_a_new_stub_takes_both_back(self):
        self.updated(new='exit 1\n', stub='old')
        (self.root / 'NX2Saria.exe.old').write_bytes(OLD_STUB)
        (self.root / 'NX2navi.exe').write_bytes(b'MZ the new legacy copy')
        (self.root / 'NX2navi.exe.old').write_bytes(OLD_STUB)
        new = BUILT['stub'].read_bytes()
        self.assertEqual(self.start(), 0)
        self.assert_reverted()
        self.assertEqual(self.stubs(), {'NX2Saria.exe': OLD_STUB, 'NX2Saria.exe.new': new,
                                        'NX2navi.exe': OLD_STUB, 'NX2navi.exe.new': b'MZ the new legacy copy'})
        self.assertTrue(self.said('rolled back reason=exit:1 ').endswith(' stub=restored'))
        self.assertEqual(self.who(), [(ELECTRON, NEW_SHELL), (ELECTRON, OLD_SHELL)])
        self.assertEqual(self.calls()[1]['args'], ['--rolled-back', NEW_APP])

    def test_a_swap_that_never_finished_is_undone_before_anything_runs(self):
        new = self.swapped(state='applying')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': OLD_STUB, 'NX2Saria.exe.new': new})
        self.assertIsNone(self.journal())
        self.assertTrue(self.said('rolled back reason=applying ').endswith(' stub=restored'))

    def test_the_bridge_replaces_an_old_stub_with_the_built_one_which_then_confirms_itself(self):
        self.app(OLD_APP)
        self.put('app/current.txt', f'{OLD_APP}\n')
        self.python()
        self.put('data/launcher-ui.json', '{"ui": "tk"}')
        new = BUILT['stub'].read_bytes()
        (self.root / 'NX2Saria.exe').write_bytes(OLD_STUB)
        for name, data in make_shell.stub_files(BUILT['stub']):
            path = self.root / 'app' / OLD_APP / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)

        def ask(path):
            done = subprocess.run([*BUILT['runner'], str(path), '--stub-info'], env=BUILT['env'],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=90)
            return done.stdout.decode('ascii', 'replace') if done.returncode == 0 else ''

        lines = []
        layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
        stub_bridge.Bridge(layout, lines.append, 'tk', windows=True, ask=ask).run()
        self.assertIn('launcher: stub bridge revision 0->4 result=updated names=NX2Saria.exe', lines[-1])
        self.assertEqual(self.stubs(), {'NX2Saria.exe': new, 'NX2Saria.exe.old': OLD_STUB})
        lines.clear()
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.stubs(), {'NX2Saria.exe': new})
        self.assertIsNone(self.journal())
        stub_bridge.Bridge(layout, lines.append, 'tk', windows=True, ask=ask).run()
        self.assertEqual(lines, ['launcher: stub bridge revision 4->4 result=current'])


class TkPathTest(Base):
    def test_a_quick_failure_without_a_journal_goes_to_the_previous_release_as_before(self):
        self.updated(tk='exit 86\n')
        activation.trial_file(self.layout).unlink()
        self.put('data/launcher-ui.json', '{"ui": "tk"}')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertIsNone(self.read('app/previous.txt'))
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        first, second = self.calls()
        self.assertEqual(second['args'][1:], ['--rolled-back', NEW_APP])
        self.said(f'rolled back reason=exit:86 app {OLD_APP}<-{NEW_APP}:restored')

    def test_a_quick_failure_with_a_pending_trial_reverts_the_journal(self):
        self.updated(tk='exit 1\n')
        self.assertEqual(self.start('--tk'), 0)
        self.assert_reverted()
        self.assertEqual(self.who(), [(PYTHON, 'old'), (PYTHON, 'old')])
        second = self.calls()[1]['args']
        self.assertTrue(second[0].endswith(f'\\app\\{OLD_APP}\\launcher\\start.pyw'), second)
        self.assertEqual(second[1:], ['--rolled-back', NEW_APP])
        self.said('rolled back reason=exit:1 ')

    def test_a_tk_start_that_stays_up_leaves_the_trial_for_the_shell(self):
        self.updated()
        self.assertEqual(self.start('--play'), 0)
        self.assertEqual(self.journal().state, 'applied')
        self.assertEqual(self.who(), [(PYTHON, 'old')])


class TkConfirmsTest(Base):
    def confirmed(self, **change):
        return activation.Journal(**{'state': 'applied', 'from_app': NEW_APP, 'to_app': NEW_APP,
                                     'from_shell': OLD_SHELL, 'to_shell': NEW_SHELL, 'python': 'same',
                                     'nonce': NONCE, 'from_ui': 'electron', **change})

    def test_a_tk_start_that_stays_up_confirms_the_app_and_the_runtime(self):
        self.updated(tk='sleep 8000\n', python='python.old-7')
        self.python('python.old-7', 'older')
        self.put('data/launcher-ui.json', '{"ui": "tk"}')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.journal(), self.confirmed())
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())
        self.assertEqual(self.who(), [(PYTHON, 'old')])
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('python.old-7/id.txt'), 'older\n')
        self.assertEqual(self.said(f'trial {NONCE} app confirmed by Tk'),
                         f'trial {NONCE} app confirmed by Tk, shell pending app={OLD_APP}->{NEW_APP} '
                         f'python=python.old-7 shell={OLD_SHELL}->{NEW_SHELL}')

    def test_a_tk_start_that_ends_with_code_zero_confirms_too(self):
        self.updated()
        self.assertEqual(self.start('--tk'), 0)
        self.assertEqual(self.journal(), self.confirmed())
        self.said(f'trial {NONCE} app confirmed by Tk, shell pending ')

    def test_an_ask_start_confirms(self):
        self.updated()
        self.put('data/launcher-ui.json', '{"ui": "ask"}')
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.calls()[0]['args'][1:], ['--offer-electron'])
        self.assertEqual(self.journal(), self.confirmed())

    def test_a_runtime_swapped_in_by_this_start_is_confirmed_with_it(self):
        self.updated(python='next')
        self.python('python.next', 'new')
        self.assertEqual(self.start('--tk'), 0)
        self.assertEqual(self.read('python/id.txt'), 'new\n')
        self.assertEqual(self.journal(), self.confirmed())
        self.assertEqual(len(list(self.root.glob('python.old-*'))), 1)
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())

    def test_a_failure_of_the_shell_afterwards_reverts_only_the_shell(self):
        self.updated(new='exit 1\n', python='python.old-7')
        self.python('python.old-7', 'older')
        self.assertEqual(self.start('--tk'), 0)
        self.put('data/launcher-ui.json', '{"ui": "auto"}')
        self.assertEqual(self.start('--continue-update', OLD_APP), 0)
        self.assertEqual(self.who(), [(PYTHON, 'old'), (ELECTRON, NEW_SHELL), (ELECTRON, OLD_SHELL)])
        self.assertEqual(self.calls()[2]['args'], ['--rolled-back', NEW_APP])
        self.assertIsNone(self.journal())
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('app/previous.txt'), f'{OLD_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertIsNone(self.read('shell/previous.txt'))
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('python/id.txt'), 'old\n')
        self.assertEqual(self.read('python.old-7/id.txt'), 'older\n')
        self.assertFalse((self.root / 'python.failed').exists())
        self.said(f'rolled back reason=exit:1 app {NEW_APP}<-{NEW_APP}:kept shell {OLD_SHELL}<-{NEW_SHELL}:restored '
                  f'python kept failed={NEW_SHELL} trial={NONCE}')

    def test_without_the_confirmation_the_same_failure_reverts_everything(self):
        self.updated(new='exit 1\n')
        self.assertEqual(self.start(), 0)
        self.assert_reverted()

    def test_a_timeout_afterwards_reverts_only_the_shell_too(self):
        self.updated(new='child 6000\nsleep 60000\n')
        self.assertEqual(self.start('--tk'), 0)
        self.put('data/launcher-ui.json', '{"ui": "auto"}')
        self.assertEqual(self.start(confirm_ms=2000), 0)
        self.said('rolled back reason=timeout ')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')

    def test_the_shell_that_comes_up_afterwards_commits(self):
        self.updated()
        self.assertEqual(self.start('--tk'), 0)
        self.put('data/launcher-ui.json', '{"ui": "auto"}')
        self.assertEqual(self.start(), 0)
        self.assertIsNone(self.journal())
        self.said(f'trial {NONCE} confirmed in ')

    def test_a_quick_failure_confirms_nothing(self):
        self.updated(tk='exit 1\n')
        self.assertEqual(self.start('--tk'), 0)
        self.assert_reverted()
        self.assertFalse([line for line in self.log() if 'confirmed by Tk' in line])

    def test_with_the_lock_held_nothing_is_confirmed(self):
        self.updated()
        before = activation.trial_file(self.layout).read_bytes()
        release = self.hold_lock()
        self.assertEqual(self.start('--tk'), 0)
        release()
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertFalse([line for line in self.log() if 'confirmed by Tk' in line])

    def test_with_the_lock_held_a_confirmed_journal_is_not_reverted_by_a_failure(self):
        self.updated(new='sleep 8000\nexit 1\n', **{'from_app': NEW_APP, 'python': 'same'})
        process = subprocess.Popen(self.command(), env=self.environment(30000), stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 60
        while not self.calls():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        release = self.hold_lock()
        process.wait(timeout=120)
        release()
        self.said('revert skipped, lock held reason=exit:1')
        self.assertEqual(self.journal(), self.confirmed())
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))

    def test_a_trial_that_changes_only_the_shell_is_left_alone(self):
        self.updated(from_app=NEW_APP)
        before = activation.trial_file(self.layout).read_bytes()
        self.assertEqual(self.start('--tk'), 0)
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertFalse([line for line in self.log() if 'confirmed by Tk' in line])

    def test_a_first_shell_trial_is_left_alone(self):
        self.updated(from_app=NEW_APP, from_shell='', from_ui='tk')
        before = activation.trial_file(self.layout).read_bytes()
        self.assertEqual(self.start('--tk'), 0)
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)

    def test_an_app_only_trial_is_finished_by_the_tk_start(self):
        self.updated(to_shell=OLD_SHELL)
        self.assertEqual(self.start('--tk'), 0)
        self.assertIsNone(self.journal())
        self.said(f'trial {NONCE} confirmed by Tk, nothing pending app={OLD_APP}->{NEW_APP} python=same')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')

    def test_the_stub_writes_what_activation_confirm_core_writes(self):
        base = self.root
        for number, change in enumerate(({}, {'python': 'python.old-7'}, {'to_shell': OLD_SHELL},
                                         {'from_shell': ''}, {'from_app': NEW_APP}, {'extra': (('later', 'x'),)})):
            with self.subTest(change=change):
                self.root = base / str(number)
                self.layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
                self.root.mkdir()
                shutil.copy2(BUILT['stub'], self.root / 'NX2Saria.exe')
                extra = change.pop('extra', ())
                self.updated(**change)
                if extra:
                    journal = activation.read_journal(self.layout)
                    activation.write_journal(self.layout, activation.Journal(**{**journal.__dict__, 'extra': extra}))
                twin = base / f'twin{number}'
                shutil.copytree(self.root, twin)
                activation.confirm_core(Layout(root=twin, app=twin / 'app' / OLD_APP), NONCE)
                self.assertEqual(self.start('--tk'), 0)
                self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes() if self.journal() else None,
                                 (twin / 'data' / 'update-trial.txt').read_bytes()
                                 if (twin / 'data' / 'update-trial.txt').exists() else None)


if __name__ == '__main__':
    unittest.main()
