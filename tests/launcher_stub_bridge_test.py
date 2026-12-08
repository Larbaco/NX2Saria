import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from launcher import activation, locks, stub_bridge, updater, winsys, worker_update  # noqa: E402
from launcher.paths import Layout  # noqa: E402

VERSION = '0.31.0'
SHELL, OTHER = '0123456789abcdef', 'fedcba9876543210'
PRE_INFO = b'MZ a stub from before --stub-info'


def program(revision, tag=''):
    return stub_bridge.MARKER + f' revision={revision} {tag}'.encode()


def answer(path):
    data = Path(path).read_bytes()
    assert stub_bridge.MARKER in data, f'{path} has no --stub-info and was run'
    revision = data.split(b'revision=')[1].split()[0].decode()
    return f'name=NX2Saria-stub\nrevision={revision}\ncapabilities=x\n'


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lines = []
        self.put('app/current.txt', f'{VERSION}\n'.encode())
        self.put(f'app/{VERSION}/launcher/start.pyw')
        self.put('data/launcher.json', b'{}')
        self.layout = Layout(root=self.root, app=self.root / 'app' / VERSION)

    def put(self, rel, data=b''):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def read(self, rel):
        path = self.root / rel
        return path.read_bytes() if path.is_file() else None

    def payload(self, revision=4, data=None):
        data = program(revision, 'new') if data is None else data
        self.put(f'app/{VERSION}/stub/NX2Saria.exe', data)
        self.put(f'app/{VERSION}/stub/stub-version.txt', f'{revision}\n'.encode())
        return data

    def bridge(self, ask=answer, windows=True):
        return stub_bridge.Bridge(self.layout, self.lines.append, 'tk', windows=windows, ask=ask)

    def run_bridge(self, ask=answer, busy=''):
        return self.bridge(ask).run(busy)

    def said(self):
        return [line for line in self.lines if line.startswith('launcher: stub bridge ')]

    def stub_files(self):
        return {p.name: p.read_bytes() for p in self.root.glob('NX2*')}

    def journal(self):
        return activation.read_journal(self.layout)


class BridgeTest(Base):
    def test_a_stub_without_stub_info_is_replaced_without_being_run(self):
        self.put('NX2Saria.exe', PRE_INFO)
        new = self.payload()
        self.assertFalse(self.run_bridge())
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': new, 'NX2Saria.exe.old': PRE_INFO})
        journal = self.journal()
        self.assertEqual((journal.state, journal.from_app, journal.to_app, journal.python, journal.stub,
                          journal.from_ui, journal.from_shell, journal.to_shell),
                         ('applied', VERSION, VERSION, 'same', 'old', 'tk', '', ''))
        self.assertEqual(self.said(), [f'launcher: stub bridge revision 0->4 result=updated names=NX2Saria.exe '
                                       f'trial={journal.nonce}'])

    def test_both_names_are_replaced_and_the_shell_is_named(self):
        self.put(f'shell/{SHELL}/interface.txt', b'1\n')
        self.put('shell/current.txt', f'{SHELL}\n'.encode())
        self.put('NX2Saria.exe', program(3))
        self.put('NX2navi.exe', PRE_INFO)
        new = self.payload()
        self.run_bridge()
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': new, 'NX2Saria.exe.old': program(3),
                                             'NX2navi.exe': new, 'NX2navi.exe.old': PRE_INFO})
        self.assertEqual((self.journal().from_shell, self.journal().to_shell), (SHELL, SHELL))
        self.assertIn('revision 0->4 result=updated names=NX2Saria.exe,NX2navi.exe ', self.said()[0])

    def test_a_legacy_name_alone_keeps_its_name(self):
        self.put('NX2navi.exe', PRE_INFO)
        new = self.payload()
        self.run_bridge()
        self.assertEqual(self.stub_files(), {'NX2navi.exe': new, 'NX2navi.exe.old': PRE_INFO})

    def test_a_current_stub_is_left_and_leftovers_are_removed(self):
        self.put('NX2Saria.exe', program(4))
        self.put('NX2Saria.exe.old', PRE_INFO)
        self.put('NX2Saria.exe.new', PRE_INFO)
        self.payload()
        self.run_bridge()
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': program(4)})
        self.assertEqual(self.said(), ['launcher: stub bridge revision 4->4 result=current'])
        self.assertIsNone(self.journal())

    def test_what_is_not_replaced(self):
        for name, installed, revision, data, want in (
                ('an older payload', program(5), 4, None, 'revision 5->4 result=current'),
                ('a payload that cannot restore', PRE_INFO, 3, None, 'revision 0->3 result=unsupported'),
                ('a payload without --stub-info', PRE_INFO, 4, b'MZ junk', 'revision 0->4 result=failed '
                                                                        'reason=payload_unmarked')):
            with self.subTest(name):
                self.lines.clear()
                self.put('NX2Saria.exe', installed)
                self.payload(revision, data)
                self.run_bridge()
                self.assertEqual(self.stub_files(), {'NX2Saria.exe': installed})
                self.assertEqual(self.said(), [f'launcher: stub bridge {want}'])
                self.assertIsNone(self.journal())

    def test_an_app_without_a_stub_says_so(self):
        self.put('NX2Saria.exe', program(3))
        self.run_bridge()
        self.assertEqual(self.said(), ['launcher: stub bridge revision 3->none result=no_payload'])

    def test_a_steady_result_is_logged_once_until_the_revisions_change(self):
        self.put('NX2Saria.exe', program(3))
        for _ in range(3):
            self.run_bridge()
        self.assertEqual(self.said(), ['launcher: stub bridge revision 3->none result=no_payload'])
        self.assertEqual(self.read('data/stub-bridge.txt'), b'revision 3->none result=no_payload\n')
        self.lines.clear()
        self.put('NX2Saria.exe', program(5))
        self.run_bridge()
        self.run_bridge()
        self.assertEqual(self.said(), ['launcher: stub bridge revision 5->none result=no_payload'])
        self.lines.clear()
        self.payload(4)
        self.run_bridge()
        self.run_bridge()
        self.assertEqual(self.said(), ['launcher: stub bridge revision 5->4 result=current'])
        self.lines.clear()
        shutil.rmtree(self.root / 'app' / VERSION / 'stub')
        self.run_bridge()
        self.assertEqual(self.said(), ['launcher: stub bridge revision 5->none result=no_payload'])

    def test_a_marker_that_cannot_be_read_or_written_logs_every_time(self):
        self.put('NX2Saria.exe', program(3))
        self.put('data/stub-bridge.txt', b'\xff\xfe')
        self.run_bridge()
        self.assertEqual(len(self.said()), 1)
        (self.root / 'data' / 'stub-bridge.txt').unlink()
        (self.root / 'data' / 'stub-bridge.txt').mkdir()
        for _ in range(2):
            self.run_bridge()
        self.assertEqual(len(self.said()), 3)

    def test_what_is_done_or_put_off_is_logged_at_every_start(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        self.run_bridge(busy='game_running')
        self.run_bridge(busy='game_running')
        self.assertEqual(len(self.said()), 2)
        self.assertFalse((self.root / 'data' / 'stub-bridge.txt').exists())
        self.run_bridge()
        self.assertIn('result=updated', self.said()[-1])
        self.assertFalse((self.root / 'data' / 'stub-bridge.txt').exists())

    def test_it_is_windows_only_and_never_a_checkout(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        self.assertFalse(self.bridge(windows=False).run())
        self.layout.dev = True
        self.assertFalse(self.bridge().run())
        self.assertEqual((self.lines, self.stub_files()), ([], {'NX2Saria.exe': PRE_INFO}))

    def test_a_busy_launcher_waits_and_gives_up(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        bridge = self.bridge()
        self.assertEqual([bridge.run('game_running') for _ in range(stub_bridge.TRIES)],
                         [True] * (stub_bridge.TRIES - 1) + [False])
        self.assertEqual(self.said(), ['launcher: stub bridge revision unknown->none result=deferred '
                                       'reason=game_running'])
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO})

    def test_a_lock_held_elsewhere_stops_it(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        with open(self.layout.instance_lock, 'a+') as held:
            locks._os_lock(held)
            self.assertTrue(self.run_bridge())
        self.assertIn('result=deferred reason=lock_held', self.said()[0])
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO})

    def test_a_pending_update_trial_comes_first(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        activation.begin_trial(self.layout, activation.Journal(
            state='applied', from_app='0.30.0', to_app=VERSION, from_shell='', to_shell='', python='same',
            nonce='a' * 32, from_ui='tk'))
        before = activation.trial_file(self.layout).read_bytes()
        self.assertTrue(self.run_bridge())
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO})
        self.assertIn('result=deferred reason=trial_pending', self.said()[0])

    def chosen_shell(self):
        self.put(f'shell/{SHELL}/interface.txt', b'1\n')
        self.put('shell/current.txt', f'{SHELL}\n'.encode())
        self.put(f'app/{VERSION}/electron/shell-accepts.txt', b'1\n')
        activation.choose_ui(self.layout, 'auto', VERSION)
        self.assertTrue(activation.tk_shell_trial(self.journal()))

    def test_a_shell_trial_the_old_stub_cannot_end_is_set_aside_and_armed_again(self):
        self.put('NX2Saria.exe', PRE_INFO)
        new = self.payload()
        self.chosen_shell()
        self.assertFalse(self.run_bridge())
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': new, 'NX2Saria.exe.old': PRE_INFO})
        journal = self.journal()
        self.assertEqual((journal.state, journal.from_shell, journal.to_shell, journal.stub, journal.from_ui),
                         ('applied', '', SHELL, 'old', 'tk'))
        self.assertTrue(activation.revert(self.layout, 'exit:1').complete)
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO, 'NX2Saria.exe.new': new})
        self.assertIsNone(self.read('shell/current.txt'))

    def test_a_swap_that_fails_keeps_the_shell_trial_it_set_aside(self):
        self.put('NX2Saria.exe', program(3))
        self.payload()
        self.chosen_shell()
        self.run_bridge(ask=lambda path: answer(path) if Path(path).read_bytes() == program(3) else '')
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': program(3)})
        self.assertIn('result=failed reason=stub_info=none undone=yes', self.said()[-1])
        journal = self.journal()
        self.assertTrue(activation.tk_shell_trial(journal))
        self.assertEqual((journal.to_shell, journal.stub), (SHELL, ''))

    def test_a_stub_journal_that_cannot_be_written_leaves_the_shell_trial(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        self.chosen_shell()
        before = activation.trial_file(self.layout).read_bytes()
        write = activation.write_atomic

        def disk_full(path, data):
            if b'stub=old' in data:
                raise OSError(28, 'No space left on device')
            write(path, data)

        with mock.patch.object(activation, 'write_atomic', disk_full):
            self.assertFalse(self.run_bridge())
        self.assertEqual(self.read('NX2Saria.exe'), PRE_INFO)
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertIn('result=failed reason=OSError', self.said()[-1])

    def test_a_leftover_that_stays_after_a_failed_swap_keeps_the_shell_trial(self):
        self.put('NX2Saria.exe', program(3))
        self.payload()
        self.chosen_shell()
        unlink = Path.unlink

        def in_use(path, missing_ok=False):
            if path.name.endswith('.exe.new'):
                raise PermissionError('in use')
            unlink(path, missing_ok=missing_ok)

        with mock.patch.object(Path, 'unlink', in_use):
            self.run_bridge(ask=lambda path: answer(path) if Path(path).read_bytes() == program(3) else '')
        self.assertEqual(self.read('NX2Saria.exe'), program(3))
        journal = self.journal()
        self.assertTrue(activation.tk_shell_trial(journal))
        self.assertEqual((journal.to_shell, journal.stub), (SHELL, ''))

    def test_a_swap_says_which_shell_trial_it_set_aside(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        self.chosen_shell()
        nonce = self.journal().nonce
        self.run_bridge()
        self.assertIn(f'activation: trial {nonce} set aside for the stub swap', self.lines)

    def test_a_shell_trial_stays_when_the_stub_is_already_new(self):
        self.put('NX2Saria.exe', program(4))
        self.payload()
        self.chosen_shell()
        before = activation.trial_file(self.layout).read_bytes()
        self.run_bridge()
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertIn('result=current', self.said()[0])

    def test_keeping_the_tk_window_leaves_only_the_swapped_stub_on_trial(self):
        self.put('NX2Saria.exe', PRE_INFO)
        new = self.payload()
        self.chosen_shell()
        self.run_bridge()
        activation.choose_ui(self.layout, 'tk', VERSION)
        journal = self.journal()
        self.assertTrue(activation.stub_only(journal))
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': new, 'NX2Saria.exe.old': PRE_INFO})

    def test_a_stub_that_does_not_answer_as_expected_is_taken_back(self):
        self.put('NX2Saria.exe', program(3))
        self.put('NX2navi.exe', program(3))
        self.payload()

        def silent(path):
            return answer(path) if b' new' not in Path(path).read_bytes() else ''

        self.run_bridge(silent)
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': program(3), 'NX2navi.exe': program(3)})
        self.assertIsNone(self.journal())
        self.assertEqual(self.said(), ['launcher: stub bridge revision 3->4 result=failed reason=stub_info=none '
                                       'undone=yes'])

    def test_a_rename_that_fails_is_undone(self):
        self.put('NX2Saria.exe', program(3))
        self.put('NX2navi.exe', program(3))
        self.payload()
        real = os.replace

        def replace(source, target):
            if str(source).endswith('NX2navi.exe.new'):
                raise PermissionError('in use')
            real(source, target)

        with mock.patch('os.replace', replace):
            self.run_bridge()
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': program(3), 'NX2navi.exe': program(3)})
        self.assertIsNone(self.journal())
        self.assertIn('result=failed reason=PermissionError undone=yes', self.said()[0])

    def test_a_swap_cut_between_the_two_renames_is_finished_at_the_next_start(self):
        self.put('NX2Saria.exe.old', program(3))
        self.put('NX2Saria.exe', program(3, 'copy'))
        self.put('NX2navi.exe.old', program(3))
        self.payload()
        activation.begin_trial(self.layout, activation.Journal(
            state='applying', from_app=VERSION, to_app=VERSION, from_shell='', to_shell='', python='same',
            nonce='a' * 32, from_ui='tk', stub='old'))
        self.run_bridge()
        self.assertEqual(self.read('NX2Saria.exe'), program(4, 'new'))
        self.assertEqual(self.read('NX2navi.exe'), program(4, 'new'))
        self.assertEqual(self.read('NX2Saria.exe.old'), program(3))
        self.assertEqual(self.read('NX2navi.exe.old'), program(3))
        self.assertEqual(self.journal().state, 'applied')
        self.assertIsNone(self.read('NX2Saria.exe.failed'))

    def test_a_swapped_stub_waits_for_its_first_start(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        self.run_bridge()
        before = self.stub_files()
        nonce = self.journal().nonce
        self.lines.clear()
        self.assertFalse(self.run_bridge())
        self.assertEqual(self.stub_files(), before)
        self.assertEqual(self.said(), [f'launcher: stub bridge revision unknown->none result=awaiting_confirmation '
                                       f'trial={nonce}'])

    def test_a_journal_no_installed_stub_can_confirm_is_dropped(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.payload()
        self.run_bridge()
        self.put('NX2Saria.exe', program(3, 'setup'))
        first = self.journal().nonce
        self.run_bridge()
        self.assertNotEqual(self.journal().nonce, first)
        self.assertEqual(self.read('NX2Saria.exe.old'), program(3, 'setup'))
        self.assertEqual(self.read('NX2Saria.exe'), program(4, 'new'))


class RevertTest(Base):
    def swapped(self):
        self.put('NX2Saria.exe', PRE_INFO)
        self.new = self.payload()
        self.run_bridge()
        self.lines.clear()
        return self.journal()

    def test_a_failed_first_start_restores_the_old_stub_and_that_stub_is_not_tried_again(self):
        trial = self.swapped()
        done = activation.revert(self.layout, 'exit:86', self.lines.append)
        self.assertTrue(done.complete)
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO, 'NX2Saria.exe.failed': self.new})
        self.assertIsNone(self.journal())
        self.assertEqual(self.lines[-1], f'activation: trial {trial.nonce} rolled back reason=exit:86 app={VERSION}<-'
                                         f'{VERSION}:kept python=kept shell=none<-none:kept failed=none stub=restored')
        self.run_bridge()
        self.assertEqual(self.read('NX2Saria.exe'), PRE_INFO)
        self.assertEqual(self.said(), ['launcher: stub bridge revision 0->4 result=skipped reason=failed_before'])
        other = self.payload(5)
        self.run_bridge()
        self.assertEqual(self.read('NX2Saria.exe'), other)

    def test_confirmation_removes_the_old_stub(self):
        trial = self.swapped()
        self.assertEqual(activation.confirm_core(self.layout, trial.nonce, self.lines.append), 'committed')
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': self.new})
        self.assertIsNone(self.journal())
        self.assertEqual(self.lines[-2], f'activation: trial {trial.nonce} confirmed by Tk, nothing pending '
                                         f'app={VERSION}->{VERSION} python=same stub=old')
        self.assertEqual(self.lines[-1], 'activation: old stubs removed=1 kept=0')

    def test_a_commit_removes_the_old_stub(self):
        trial = self.swapped()
        self.assertTrue(activation.commit(self.layout, trial.nonce))
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': self.new})

    def test_the_next_update_takes_the_stub_over(self):
        trial = self.swapped()
        self.assertFalse(activation.apply_blocked(self.layout))
        update = dataclasses.replace(trial, state='applying', to_app='0.32.0', nonce='b' * 32, stub='')
        begun = activation.begin_trial(self.layout, update, self.lines.append)
        self.assertEqual((begun.stub, self.journal()), ('old', begun))
        self.assertTrue(activation.apply_blocked(self.layout))
        self.assertIn(f'activation: trial {"b" * 32} takes over the stub of trial {trial.nonce}', self.lines)
        self.assertRaises(activation.JournalError, activation.begin_trial, self.layout, update)
        applied = dataclasses.replace(begun, state='applied')
        activation.write_journal(self.layout, applied)
        self.put('app/0.32.0/launcher/start.pyw')
        activation.revert(self.layout, 'exit:1', self.lines.append)
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO, 'NX2Saria.exe.new': self.new})

    def test_an_apply_on_top_of_a_swapped_stub_keeps_it_in_its_journal(self):
        self.swapped()
        self.put('app/0.32.0/launcher/start.pyw')
        self.put('app/0.32.0/VERSION', b'0.32.0\n')
        journal = updater._install_journaled(self.layout, '0.32.0', {}, self.lines.append)
        self.assertEqual((journal.state, journal.from_app, journal.to_app, journal.stub),
                         ('applied', VERSION, '0.32.0', 'old'))
        self.assertEqual(self.journal(), journal)

    def test_a_shell_still_on_trial_keeps_no_stub(self):
        trial = self.swapped()
        self.put(f'shell/{OTHER}/interface.txt', b'1\n')
        activation.write_journal(self.layout, dataclasses.replace(trial, to_shell=OTHER))
        self.assertEqual(activation.confirm_core(self.layout, trial.nonce), 'confirmed')
        self.assertEqual((self.journal().stub, self.journal().to_shell), ('', OTHER))
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': self.new})

    def test_a_revert_cut_after_moving_the_new_stub_aside_finishes(self):
        self.swapped()
        os.replace(self.root / 'NX2Saria.exe', self.root / 'NX2Saria.exe.failed')
        activation.write_journal(self.layout, dataclasses.replace(self.journal(), state='applying'))
        self.assertTrue(activation.revert(self.layout, 'applying').complete)
        self.assertEqual(self.stub_files(), {'NX2Saria.exe': PRE_INFO, 'NX2Saria.exe.failed': self.new})

    def test_the_updater_refuses_only_a_real_trial(self):
        self.swapped()
        update = worker_update.WorkerUpdate.__new__(worker_update.WorkerUpdate)
        update.ctx = mock.Mock(layout=self.layout)
        self.assertEqual(update.block('', False, False, True), '')
        activation.write_journal(self.layout, dataclasses.replace(self.journal(), to_app='0.32.0'))
        self.assertEqual(update.block('', False, False, True), 'recovery_pending')


class UninstallTest(Base):
    def test_every_file_the_bridge_can_leave_is_removed(self):
        gone, _ = winsys.uninstall_plan(self.layout)
        for name in activation.STUB_NAMES:
            for suffix in ('', '.old', '.new', '.failed'):
                self.assertIn(self.root / (name + suffix), gone)


class WorkerTest(Base):
    def test_the_worker_runs_the_bridge_after_it_starts(self):
        self.worker_swaps()

    def test_the_worker_waits_for_the_start_to_be_confirmed(self):
        marker = self.root / 'data' / 'ready' / ('c' * 32)
        log = self.root / 'data' / 'logs' / 'launcher.log'

        def confirm():
            time.sleep(2)
            self.assertNotIn('stub bridge', log.read_text(encoding='utf-8'))
            self.put(f'data/ready/{marker.name}')

        self.worker_swaps({'NX2SARIA_ENTRY': str(self.root / 'NX2Saria.exe'), 'NX2SARIA_READY_FILE': str(marker)},
                          confirm)
        lines = log.read_text(encoding='utf-8')
        self.assertLess(lines.index('update: start confirmed after'), lines.index('result=updated'))

    def worker_swaps(self, extra=None, meanwhile=None):
        self.put(f'app/{VERSION}/VERSION', f'{VERSION}\n'.encode())
        self.put(f'app/{VERSION}/tools/make_game.py')
        self.put('data/launcher.json', json.dumps({'auto_check': False}).encode())
        self.put('NX2Saria.exe', PRE_INFO)
        new = self.payload()
        code = textwrap.dedent(f'''
            import functools, sys
            from pathlib import Path
            sys.path.insert(0, {str(ROOT)!r})
            from launcher import stub_bridge, worker
            def ask(path):
                return 'name=NX2Saria-stub\\nrevision=4\\n'
            stub_bridge.FIRST_AFTER = 0
            stub_bridge.Bridge = functools.partial(stub_bridge.Bridge, windows=True, ask=ask)
            sys.exit(worker.main(['--root', {str(self.root)!r}, '--app-version', {VERSION!r}]))
        ''')
        env = {k: v for k, v in os.environ.items() if not k.startswith(('NX2SARIA_', 'NX2NAVI_'))}
        env['HOME'] = env['USERPROFILE'] = str(self.root / 'home')
        env.update(extra or {})
        worker = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env)
        self.addCleanup(worker.kill)
        worker.stdin.write(b'{"id": 1, "method": "hello", "protocol": 1}\n')
        worker.stdin.flush()
        deadline = time.monotonic() + 60
        log = self.root / 'data' / 'logs' / 'launcher.log'
        if meanwhile:
            while not (log.is_file() and 'worker: started' in log.read_text(encoding='utf-8')):
                self.assertIsNone(worker.poll(), 'the worker ended')
                self.assertLess(time.monotonic(), deadline, 'the worker did not start')
                time.sleep(0.05)
            meanwhile()
        while not (log.is_file() and 'result=updated' in log.read_text(encoding='utf-8')):
            self.assertIsNone(worker.poll(), 'the worker ended')
            self.assertLess(time.monotonic(), deadline, 'the worker did not run the bridge')
            time.sleep(0.1)
        worker.communicate(timeout=60)
        self.assertEqual((self.read('NX2Saria.exe'), self.read('NX2Saria.exe.old')), (new, PRE_INFO))
        self.assertEqual(self.journal().from_ui, 'electron')


if __name__ == '__main__':
    unittest.main()
