import dataclasses
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from launcher import activation  # noqa: E402
from launcher.paths import Layout  # noqa: E402

CASES = json.loads((ROOT / 'tests' / 'activation_selection.json').read_text(encoding='utf-8'))
OLD_APP, NEW_APP = '0.30.0', '0.31.0'
OLD_SHELL, NEW_SHELL = '0123456789abcdef', 'fedcba9876543210'
NONCE = 'a' * 32


def journal(**change):
    return activation.Journal(**{'state': 'applied', 'from_app': OLD_APP, 'to_app': NEW_APP, 'from_shell': OLD_SHELL,
                                 'to_shell': NEW_SHELL, 'python': 'python.old-7', 'nonce': NONCE,
                                 'from_ui': 'electron', **change})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
        self.lines = []
        self.log = self.lines.append

    def put(self, rel, text=''):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path

    def read(self, rel):
        path = self.root / rel
        return path.read_text(encoding='utf-8') if path.is_file() else None

    def app(self, version, accepts='1\n'):
        self.put(f'app/{version}/launcher/start.pyw')
        if accepts is not None:
            self.put(f'app/{version}/electron/shell-accepts.txt', accepts)

    def shell(self, shell_id, interface='1\n'):
        self.put(f'shell/{shell_id}/interface.txt', interface)

    def installed(self, python='python.old-7'):
        self.app(OLD_APP)
        self.app(NEW_APP)
        self.shell(OLD_SHELL)
        self.shell(NEW_SHELL)
        self.put('app/current.txt', f'{NEW_APP}\n')
        self.put('app/previous.txt', f'{OLD_APP}\n')
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.put('shell/previous.txt', f'{OLD_SHELL}\n')
        if python in ('same', 'next'):
            self.put('python/id', 'old')
            if python == 'next':
                self.put('python.next/id', 'new')
        else:
            self.put('python/id', 'new')
            self.put(f'{python}/id', 'old')

    def state(self):
        return {rel: self.read(rel) for rel in ('app/current.txt', 'app/previous.txt', 'shell/current.txt',
                                                 'shell/previous.txt', 'shell/failed.txt', 'python/id',
                                                 'data/update-trial.txt')} | {'next': (self.root / 'python.next').exists()}

    def reverted(self, failed=f'{NEW_SHELL}\n'):
        return {'app/current.txt': f'{OLD_APP}\n', 'app/previous.txt': None, 'shell/current.txt': f'{OLD_SHELL}\n',
                'shell/previous.txt': None, 'shell/failed.txt': failed, 'python/id': 'old',
                'data/update-trial.txt': None, 'next': False}


class SelectionTest(Base):
    def test_table(self):
        for case in CASES:
            with self.subTest(case['name']):
                accepts = None if case['accepts'] is None else tuple(case['accepts'])
                got = activation.select_ui(case['argv'], case['ui'], case['shell'], case['interface'], accepts,
                                           tuple(case['failed']))
                self.assertEqual((got.ui, got.reason, list(got.args)), (case['want'], case['reason'], case['args']))

    def test_table_from_disk(self):
        for number, case in enumerate(CASES):
            if case['ui'] not in activation.UI_VALUES:
                continue
            with self.subTest(case['name']):
                layout = Layout(root=self.root / str(number), app=self.root / str(number) / 'app' / OLD_APP)
                base = f'{number}/'
                self.put(base + 'data/launcher-ui.json', json.dumps({'ui': case['ui']}))
                if case['shell']:
                    self.put(base + 'shell/current.txt', case['shell'] + '\n')
                    self.put(base + f'shell/{case["shell"]}/interface.txt', f'{case["interface"]}\n')
                if case['accepts'] is not None:
                    self.put(base + f'app/{OLD_APP}/electron/shell-accepts.txt',
                             ''.join(f'{i}\n' for i in case['accepts']))
                self.put(base + 'shell/failed.txt', ''.join(f'{i}\n' for i in case['failed']))
                got = activation.choose(layout, case['argv'], OLD_APP, self.log)
                self.assertEqual((got.ui, got.reason), (case['want'], case['reason']))

    def test_choose_logs_what_it_saw(self):
        self.app(OLD_APP)
        self.shell(OLD_SHELL)
        self.put('shell/current.txt', f'{OLD_SHELL}\n')
        activation.choose(self.layout, [], OLD_APP, self.log)
        self.assertEqual(self.lines, [f'activation: start ui=ask reason=setting_ask setting=ask app={OLD_APP} '
                                      f'shell={OLD_SHELL} interface=1'])
        self.lines.clear()
        activation.write_ui(self.layout, 'auto')
        activation.choose(self.layout, [], OLD_APP, self.log)
        self.assertEqual(self.lines, [f'activation: start ui=electron reason=selected setting=auto app={OLD_APP} '
                                      f'shell={OLD_SHELL} interface=1'])

    def test_a_pointer_is_valid_only_with_its_folder_and_interface(self):
        self.assertEqual(activation.current_shell(self.layout), '')
        self.put('shell/current.txt', f'{OLD_SHELL}\n')
        self.assertEqual(activation.current_shell(self.layout), '')
        for bad in ('', '0\n', '1 2\n', 'one\n', '-1\n'):
            self.shell(OLD_SHELL, bad)
            self.assertEqual(activation.current_shell(self.layout), '', bad)
        self.shell(OLD_SHELL, '3\r\n')
        self.assertEqual(activation.current_shell(self.layout), OLD_SHELL)
        self.put('shell/current.txt', f'﻿{OLD_SHELL}\r\n')
        self.assertEqual(activation.current_shell(self.layout), OLD_SHELL)
        for bad in ('../x', OLD_SHELL.upper(), OLD_SHELL[:15]):
            self.put('shell/current.txt', bad)
            self.assertEqual(activation.current_shell(self.layout), '', bad)

    def test_accepted_interfaces(self):
        self.assertIsNone(activation.accepted_interfaces(self.layout, OLD_APP))
        for text, want in (('1\n2\n', (1, 2)), ('\n 1 \r\n\n', (1,)), ('', None), ('1\nx\n', None), ('0\n', None),
                           ('1 2\n', None)):
            self.app(OLD_APP, text)
            self.assertEqual(activation.accepted_interfaces(self.layout, OLD_APP), want, repr(text))
        self.assertIsNone(activation.accepted_interfaces(self.layout, '..'))

    def test_paths_refuse_what_is_not_an_id(self):
        for call in (lambda: activation.shell_dir(self.layout, '..'), lambda: activation.shell_part(self.layout, ''),
                     lambda: activation.ready_file(self.layout, '../a'),
                     lambda: activation.accepts_file(self.layout, '../a')):
            self.assertRaises(ValueError, call)


class UiFileTest(Base):
    def test_missing_is_the_default_without_a_line(self):
        self.assertEqual(activation.read_ui(self.layout, self.log), activation.DEFAULT_UI)
        self.assertEqual(self.lines, [])

    def test_every_value_round_trips(self):
        for value in ('auto', 'tk', 'ask'):
            activation.write_ui(self.layout, value, self.log)
            self.assertEqual(activation.read_ui(self.layout), value)
        self.assertRaises(ValueError, activation.write_ui, self.layout, 'electron')

    def test_ask_can_be_the_initial_state(self):
        with mock.patch.object(activation, 'DEFAULT_UI', 'ask'):
            self.assertEqual(activation.read_ui(self.layout), 'ask')
            self.app(OLD_APP)
            self.shell(OLD_SHELL)
            self.put('shell/current.txt', f'{OLD_SHELL}\n')
            self.assertEqual(activation.choose(self.layout, [], OLD_APP).ui, 'ask')

    def test_invalid_gives_the_default_and_a_line(self):
        for text in ('', '{', '[]', '"tk"', '{}', '{"ui": "gtk"}', '{"ui": 1}', '[' * 100000):
            self.lines.clear()
            self.put('data/launcher-ui.json', text)
            self.assertEqual(activation.read_ui(self.layout, self.log), activation.DEFAULT_UI, text[:20])
            self.assertEqual(len(self.lines), 1, text[:20])
            self.assertTrue(self.lines[0].startswith('activation: launcher-ui.json '), self.lines[0])

    def test_unknown_fields_are_kept_and_ui_is_written_first(self):
        self.put('data/launcher-ui.json', '﻿{"asked": "2026-12-05", "ui": "ask", "x": {"ui": "tk"}}')
        activation.write_ui(self.layout, 'tk', self.log)
        text = self.read('data/launcher-ui.json')
        self.assertEqual(json.loads(text), {'ui': 'tk', 'asked': '2026-12-05', 'x': {'ui': 'tk'}})
        self.assertEqual(text.splitlines()[1], ' "ui": "tk",')
        self.assertEqual(self.lines, ['activation: launcher-ui.json written ui=tk other_fields=2'])

    def test_a_broken_file_is_replaced_with_a_line(self):
        self.put('data/launcher-ui.json', 'nonsense')
        activation.write_ui(self.layout, 'auto', self.log)
        self.assertEqual(json.loads(self.read('data/launcher-ui.json')), {'ui': 'auto'})
        self.assertIn('the file before it is not JSON', self.lines[0])


class AtomicTest(Base):
    def test_a_write_that_fails_keeps_the_old_file_and_no_temporary(self):
        for name in ('replace', 'fsync'):
            path = self.put('data/launcher-ui.json', '{"ui": "tk"}')
            with mock.patch.object(activation.os, name, side_effect=OSError('disk full')):
                self.assertRaises(OSError, activation.write_ui, self.layout, 'auto')
            self.assertEqual(path.read_text(encoding='utf-8'), '{"ui": "tk"}', name)
            self.assertEqual([p.name for p in path.parent.iterdir()], ['launcher-ui.json'], name)

    def test_the_data_is_synced_before_the_rename(self):
        calls = []
        fsync, replace = os.fsync, os.replace
        with mock.patch.object(activation.os, 'fsync', side_effect=lambda fd: calls.append('fsync') or fsync(fd)), \
                mock.patch.object(activation.os, 'replace',
                                  side_effect=lambda a, b: calls.append('replace') or replace(a, b)):
            activation.write_atomic(self.root / 'x' / 'y.txt', b'z\n')
        self.assertEqual(calls[:2], ['fsync', 'replace'])
        self.assertEqual((self.root / 'x' / 'y.txt').read_bytes(), b'z\n')


class JournalTest(Base):
    def test_round_trip_and_bytes(self):
        j = journal()
        activation.begin_trial(self.layout, j, self.log)
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(),
                         (f'state=applied\nfrom_app={OLD_APP}\nto_app={NEW_APP}\nfrom_shell={OLD_SHELL}\n'
                          f'to_shell={NEW_SHELL}\npython=python.old-7\nnonce={NONCE}\nfrom_ui=electron\n').encode())
        self.assertEqual(activation.read_journal(self.layout), j)
        self.assertEqual(self.lines, [f'activation: trial {NONCE} state=applied app={OLD_APP}->{NEW_APP} '
                                      f'shell={OLD_SHELL}->{NEW_SHELL} python=python.old-7 from_ui=electron'])

    def test_variants_round_trip(self):
        for change in ({'state': 'applying'}, {'from_shell': '', 'from_ui': 'tk'}, {'from_shell': '', 'to_shell': ''},
                       {'python': 'same'}, {'python': 'next'}, {'python': 'python.old'},
                       {'to_app': '0.31.0-rc.1+build.5'}, {'extra': (('added', 'later_1'), ('empty', ''))}):
            j = journal(**change)
            self.assertEqual(activation.parse_journal(activation.format_journal(j)), j, change)

    def test_the_reader_takes_crlf_blank_lines_and_any_order(self):
        data = activation.format_journal(journal())
        lines = data.decode().splitlines()
        self.assertEqual(activation.parse_journal(('\r\n'.join(reversed(lines)) + '\r\n\r\n').encode()), journal())

    def test_what_the_grammar_refuses(self):
        good = activation.format_journal(journal()).decode()
        bad = [good[:-1], '﻿' + good, good + 'x\n', good + 'state=applied\n', good + 'Key=1\n',
               good + 'a=b c\n', good + 'a="b"\n', good + 'a=$(id)\n', good + 'a=b\\c\n', good + 'a=' + 'x' * 65 + '\n',
               good + '#comment\n', good.replace('state=applied', 'state=done'),
               good.replace('from_ui=electron\n', ''), good.replace('python=python.old-7', 'python=../x'),
               good.replace('python=python.old-7', 'python=python'), good.replace(NONCE, 'a' * 31),
               good.replace(f'from_app={OLD_APP}', 'from_app=..'), good.replace(f'from_app={OLD_APP}', 'from_app='),
               good.replace(f'to_shell={NEW_SHELL}', 'to_shell='), '']
        for text in bad:
            self.assertRaises(activation.JournalError, activation.parse_journal, text.encode('utf-8'))
        self.assertRaises(activation.JournalError, activation.format_journal, journal(nonce='x'))
        self.assertRaises(activation.JournalError, activation.format_journal, journal(extra=(('state', 'x'),)))

    def test_a_pending_trial_is_not_overwritten(self):
        activation.begin_trial(self.layout, journal())
        self.assertRaises(activation.JournalError, activation.begin_trial, self.layout, journal(nonce='b' * 32))
        self.assertEqual(activation.read_journal(self.layout).nonce, NONCE)

    def test_commit_deletes_only_its_own_applied_journal(self):
        self.assertFalse(activation.commit(self.layout, NONCE, self.log))
        activation.begin_trial(self.layout, journal(state='applying'))
        self.assertFalse(activation.commit(self.layout, NONCE, self.log))
        activation.write_journal(self.layout, journal())
        self.assertFalse(activation.commit(self.layout, 'b' * 32, self.log))
        self.assertTrue(activation.commit(self.layout, NONCE, self.log))
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} committed app={NEW_APP} shell={NEW_SHELL}')

    def test_ready_marker(self):
        nonce = activation.new_nonce()
        self.assertRegex(nonce, r'^[0-9a-f]{32}$')
        self.assertFalse(activation.ready_confirmed(self.layout, nonce))
        self.put(f'data/ready/{nonce}')
        self.assertTrue(activation.ready_confirmed(self.layout, nonce))


class RevertTest(Base):
    def test_everything_together_and_twice(self):
        self.installed()
        activation.begin_trial(self.layout, journal())
        done = activation.revert(self.layout, 'timeout', self.log)
        self.assertEqual((done.app, done.python, done.shell, done.failed, done.complete),
                         ('restored', 'restored', 'restored', NEW_SHELL, True))
        self.assertEqual(self.state(), self.reverted())
        self.assertEqual(self.read('python.failed/id'), 'new')
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} rolled back reason=timeout app={OLD_APP}<-'
                                         f'{NEW_APP}:restored python=restored shell={OLD_SHELL}<-{NEW_SHELL}:restored '
                                         f'failed={NEW_SHELL}')
        self.assertIsNone(activation.revert(self.layout, 'timeout', self.log))
        activation.write_journal(self.layout, journal())
        again = activation.revert(self.layout, 'timeout', self.log)
        self.assertEqual((again.python, again.complete), ('unchanged', True))
        self.assertEqual(self.state(), self.reverted())

    def test_app_alone(self):
        self.installed(python='same')
        activation.begin_trial(self.layout, journal(from_shell=OLD_SHELL, to_shell=OLD_SHELL, python='same'))
        done = activation.revert(self.layout, 'exit:1', self.log)
        self.assertEqual((done.app, done.python, done.shell, done.failed), ('restored', 'kept', 'kept', ''))
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertIsNone(self.read('app/previous.txt'))
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('shell/previous.txt'), f'{OLD_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))

    def test_python_alone(self):
        self.installed(python='python.old')
        activation.begin_trial(self.layout, journal(from_app=NEW_APP, to_shell=OLD_SHELL, python='python.old'))
        done = activation.revert(self.layout, 'exit:1')
        self.assertEqual((done.app, done.python, done.shell, done.failed), ('kept', 'restored', 'kept', ''))
        self.assertEqual(self.read('python/id'), 'old')
        self.assertEqual(self.read('app/previous.txt'), f'{OLD_APP}\n')
        self.assertFalse((self.root / 'python.old').exists())

    def test_shell_alone(self):
        self.installed(python='same')
        activation.begin_trial(self.layout, journal(from_app=NEW_APP, python='same'))
        done = activation.revert(self.layout, 'exit:0')
        self.assertEqual((done.app, done.python, done.shell, done.failed), ('kept', 'kept', 'restored', NEW_SHELL))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('app/previous.txt'), f'{OLD_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertIsNone(self.read('shell/previous.txt'))

    def test_a_first_shell_that_fails_leaves_no_shell_and_is_not_chosen_again(self):
        self.app(OLD_APP)
        self.shell(NEW_SHELL)
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.put('shell/failed.txt', f'{OLD_SHELL}\n')
        activation.begin_trial(self.layout, journal(to_app=OLD_APP, from_shell='', python='same', from_ui='tk'))
        done = activation.revert(self.layout, 'timeout')
        self.assertEqual(done.journal.from_ui, 'tk')
        self.assertIsNone(self.read('shell/current.txt'))
        self.assertEqual(self.read('shell/failed.txt'), f'{OLD_SHELL}\n{NEW_SHELL}\n')
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.assertEqual(activation.choose(self.layout, [], OLD_APP).reason, 'failed')

    def test_a_failed_id_is_listed_once(self):
        self.assertTrue(activation.add_failed_shell(self.layout, NEW_SHELL, self.log))
        self.assertFalse(activation.add_failed_shell(self.layout, NEW_SHELL, self.log))
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(len(self.lines), 1)

    def test_a_missing_old_release_keeps_the_new_one(self):
        self.installed()
        (self.root / 'app' / OLD_APP / 'launcher' / 'start.pyw').unlink()
        activation.begin_trial(self.layout, journal())
        done = activation.revert(self.layout, 'timeout')
        self.assertEqual((done.app, done.complete), ('missing', True))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')

    def test_a_runtime_not_yet_swapped_is_dropped(self):
        self.installed(python='next')
        activation.begin_trial(self.layout, journal(python='next'))
        self.assertEqual(activation.revert(self.layout, 'applying').python, 'dropped')
        self.assertEqual(self.read('python/id'), 'old')
        self.assertFalse((self.root / 'python.next').exists())

    def test_a_step_that_fails_keeps_the_journal_for_the_next_start(self):
        self.installed()
        activation.begin_trial(self.layout, journal())
        replace = os.replace

        def locked(src, dst):
            if Path(src).name == 'python':
                raise PermissionError('in use')
            replace(src, dst)

        with mock.patch.object(activation.os, 'replace', side_effect=locked):
            done = activation.revert(self.layout, 'timeout', self.log)
        self.assertEqual((done.app, done.python, done.shell, done.complete), ('restored', 'failed', 'restored', False))
        self.assertEqual(activation.read_journal(self.layout).state, 'applying')
        self.assertIn('rollback incomplete', self.lines[-1])
        status, _ = activation.recover_at_start(self.layout, self.log)
        self.assertEqual(status, 'reverted')
        self.assertEqual(self.state(), self.reverted())


class StubKeyTest(Base):
    def test_the_key_is_written_after_the_eight_and_read_back(self):
        j = journal(stub='old', extra=(('added', '1'),))
        data = activation.format_journal(j)
        self.assertTrue(data.endswith(b'from_ui=electron\nstub=old\nadded=1\n'), data)
        self.assertEqual(activation.parse_journal(data), j)

    def test_only_old_is_understood(self):
        good = activation.format_journal(journal()).decode()
        for tail in ('stub=\n', 'stub=new\n', 'stub=old\nstub=old\n'):
            self.assertRaises(activation.JournalError, activation.parse_journal, (good + tail).encode())
        self.assertRaises(activation.JournalError, activation.format_journal, journal(stub='new'))
        self.assertRaises(activation.JournalError, activation.format_journal, journal(extra=(('stub', 'old'),)))

    def test_a_trial_of_the_stub_alone(self):
        alone = journal(from_app=NEW_APP, to_shell=OLD_SHELL, python='same', stub='old')
        self.assertTrue(activation.stub_only(alone))
        self.assertTrue(activation.core_pending(alone))
        for change in ({'from_app': OLD_APP}, {'to_shell': NEW_SHELL}, {'python': 'next'}, {'stub': ''}):
            self.assertFalse(activation.stub_only(dataclasses.replace(alone, **change)), change)
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())


class ConfirmCoreTest(Base):
    def confirmed(self, **change):
        return journal(**{'from_app': NEW_APP, 'python': 'same', **change})

    def test_the_app_and_runtime_become_final_and_the_shell_stays_on_trial(self):
        self.installed()
        activation.begin_trial(self.layout, journal(state='applying'))
        activation.write_journal(self.layout, journal())
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), 'confirmed')
        self.assertEqual(activation.read_journal(self.layout), self.confirmed())
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} app confirmed by Tk, shell pending '
                                         f'app={OLD_APP}->{NEW_APP} python=python.old-7 shell={OLD_SHELL}->{NEW_SHELL}')
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('python/id'), 'new')
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), '')
        self.assertEqual(activation.read_journal(self.layout), self.confirmed())

    def test_a_later_failure_of_the_shell_reverts_only_the_shell(self):
        self.installed()
        activation.begin_trial(self.layout, journal())
        activation.confirm_core(self.layout, NONCE)
        done = activation.revert(self.layout, 'timeout', self.log)
        self.assertEqual((done.app, done.python, done.shell, done.failed, done.complete),
                         ('kept', 'kept', 'restored', NEW_SHELL, True))
        self.assertEqual(self.state(), {**self.reverted(), 'app/current.txt': f'{NEW_APP}\n',
                                        'app/previous.txt': f'{OLD_APP}\n', 'python/id': 'new'})
        self.assertTrue((self.root / 'python.old-7').is_dir())
        self.assertFalse((self.root / 'python.failed').exists())
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} rolled back reason=timeout app={NEW_APP}<-'
                                         f'{NEW_APP}:kept python=kept shell={OLD_SHELL}<-{NEW_SHELL}:restored '
                                         f'failed={NEW_SHELL}')

    def test_a_power_cut_in_that_revert_still_leaves_the_app_alone(self):
        self.installed()
        activation.begin_trial(self.layout, journal())
        activation.confirm_core(self.layout, NONCE)
        with mock.patch.object(activation, '_revert_shell', side_effect=OSError('cut')):
            self.assertFalse(activation.revert(self.layout, 'exit:1').complete)
        self.assertEqual(activation.read_journal(self.layout), self.confirmed(state='applying'))
        self.assertEqual(activation.recover_at_start(self.layout)[0], 'reverted')
        self.assertEqual((self.read('app/current.txt'), self.read('python/id')), (f'{NEW_APP}\n', 'new'))
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')

    def test_the_shell_confirming_afterwards_commits_the_confirmed_journal(self):
        self.installed()
        activation.begin_trial(self.layout, journal())
        activation.confirm_core(self.layout, NONCE)
        self.assertTrue(activation.commit(self.layout, NONCE, self.log))
        self.assertIsNone(activation.read_journal(self.layout))

    def test_a_trial_that_changes_only_the_shell_is_left_alone(self):
        self.installed(python='same')
        activation.begin_trial(self.layout, journal(from_app=NEW_APP, python='same'))
        before = activation.trial_file(self.layout).read_bytes()
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), '')
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertEqual(self.lines, [])

    def test_a_first_shell_trial_is_left_alone(self):
        self.installed(python='same')
        activation.begin_trial(self.layout, journal(from_app=NEW_APP, from_shell='', python='same', from_ui='tk'))
        before = activation.trial_file(self.layout).read_bytes()
        self.assertEqual(activation.confirm_core(self.layout, NONCE), '')
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)

    def test_an_app_only_update_has_nothing_left_to_try(self):
        self.installed(python='same')
        activation.begin_trial(self.layout, journal(to_shell=OLD_SHELL, python='same'))
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), 'committed')
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} confirmed by Tk, nothing pending '
                                         f'app={OLD_APP}->{NEW_APP} python=same')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')

    def test_it_refuses_what_is_not_this_trial(self):
        self.installed()
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), '')
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} not confirmed by Tk: no journal')
        activation.begin_trial(self.layout, journal(state='applying'))
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), '')
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} not confirmed by Tk: the journal is {NONCE} '
                                         f'state=applying')
        activation.write_journal(self.layout, journal())
        before = activation.trial_file(self.layout).read_bytes()
        self.assertEqual(activation.confirm_core(self.layout, 'b' * 32, self.log), '')
        self.put('data/update-trial.txt', 'state=applied\n')
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), '')
        self.assertIn('not confirmed by Tk: update-trial.txt: no ', self.lines[-1])
        activation.trial_file(self.layout).write_bytes(before)
        self.assertEqual(activation.read_journal(self.layout), journal())

    def test_a_runtime_still_waiting_is_not_confirmed(self):
        self.installed(python='next')
        activation.begin_trial(self.layout, journal(python='next'))
        before = activation.trial_file(self.layout).read_bytes()
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), '')
        self.assertEqual(activation.trial_file(self.layout).read_bytes(), before)
        self.assertEqual(self.lines[-1], f'activation: trial {NONCE} not confirmed by Tk: python.next is waiting')
        shutil.rmtree(self.root / 'python.next')
        self.assertEqual(activation.confirm_core(self.layout, NONCE, self.log), 'confirmed')
        self.assertEqual(activation.read_journal(self.layout), self.confirmed(python='same'))


class CrashTest(Base):
    def test_nothing_pending(self):
        self.assertEqual(activation.recover_at_start(self.layout, self.log), ('none', None))
        self.assertEqual(self.lines, [])

    def test_an_applied_journal_is_a_trial_and_changes_nothing(self):
        self.installed()
        activation.begin_trial(self.layout, journal())
        before = self.state()
        self.assertEqual(activation.recover_at_start(self.layout), ('trial', journal()))
        self.assertEqual(self.state(), before)

    def test_power_cut_after_each_step_of_an_apply(self):
        def staged():
            self.put('python.next/id', 'new')

        def app_previous():
            self.put('app/previous.txt', f'{OLD_APP}\n')

        def app_current():
            self.put('app/current.txt', f'{NEW_APP}\n')

        def shell_previous():
            self.put('shell/previous.txt', f'{OLD_SHELL}\n')

        def shell_current():
            self.put('shell/current.txt', f'{NEW_SHELL}\n')

        steps = [staged, app_previous, app_current, shell_previous, shell_current]
        root = self.root
        for count in range(len(steps) + 1):
            with self.subTest(steps_done=count):
                self.root = root / str(count)
                self.layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
                self.app(OLD_APP)
                self.app(NEW_APP)
                self.shell(OLD_SHELL)
                self.shell(NEW_SHELL)
                self.put('app/current.txt', f'{OLD_APP}\n')
                self.put('shell/current.txt', f'{OLD_SHELL}\n')
                self.put('python/id', 'old')
                activation.begin_trial(self.layout, journal(state='applying', python='next'))
                for step in steps[:count]:
                    step()
                status, _ = activation.recover_at_start(self.layout, self.log)
                self.assertEqual(status, 'reverted')
                self.assertEqual(self.state(), self.reverted(failed=None))

    def test_power_cut_inside_the_runtime_swap(self):
        root = self.root
        for count, files in enumerate((('python/id', 'python.next/id'), ('python.old-7/id', 'python.next/id'),
                                       ('python.old-7/id', 'python/id'))):
            with self.subTest(count):
                self.root = root / str(count)
                self.layout = Layout(root=self.root, app=self.root / 'app' / OLD_APP)
                self.app(OLD_APP)
                for rel in files:
                    old = rel.startswith('python.old') or (rel == 'python/id' and count == 0)
                    self.put(rel, 'old' if old else 'new')
                activation.begin_trial(self.layout, journal(from_shell='', to_shell=''))
                done = activation.revert(self.layout, 'exit:1')
                self.assertTrue(done.complete)
                self.assertEqual(self.read('python/id'), 'old')
                self.assertFalse((self.root / 'python.next').exists())

    def test_power_cut_inside_a_revert_resumes_without_a_new_trial(self):
        for target in ('_revert_app', '_revert_python', '_revert_shell'):
            with self.subTest(target):
                self.installed()
                self.put('shell/failed.txt', '')
                activation.write_journal(self.layout, journal())
                with mock.patch.object(activation, target, side_effect=KeyboardInterrupt):
                    self.assertRaises(KeyboardInterrupt, activation.revert, self.layout, 'timeout')
                self.assertEqual(activation.read_journal(self.layout).state, 'applying')
                self.assertEqual(activation.recover_at_start(self.layout)[0], 'reverted')
                self.assertEqual(self.state(), self.reverted())

    def test_an_invalid_journal_is_set_aside_and_nothing_moves(self):
        self.installed()
        self.put('data/update-trial.txt', 'state=app')
        before = self.state()
        self.assertEqual(activation.recover_at_start(self.layout, self.log), ('invalid', None))
        self.assertEqual(self.state(), before | {'data/update-trial.txt': None})
        self.assertEqual(self.read('data/update-trial.txt.bad'), 'state=app')
        self.assertIn('set aside', self.lines[0])


class KeepRuntimeTest(Base):
    def test_a_pending_trial_keeps_the_runtime_it_names(self):
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())
        activation.write_journal(self.layout, journal())
        self.assertEqual(activation.runtimes_to_keep(self.layout), {'python.old-7'})
        activation.write_journal(self.layout, journal(python='next'))
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())
        self.put('data/update-trial.txt', 'state=applying\n')
        self.assertIsNone(activation.runtimes_to_keep(self.layout))


class HealthTest(Base):
    def test_three_confirmed_starts_make_the_previous_shell_prunable(self):
        self.shell(NEW_SHELL)
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.put('shell/previous.txt', f'{OLD_SHELL}\n')
        for want in (1, 2):
            self.assertEqual(activation.record_shell_start(self.layout, NEW_SHELL, True), want)
            self.assertEqual(activation.prunable_previous_shell(self.layout), '')
        self.assertEqual(activation.record_shell_start(self.layout, NEW_SHELL, True, self.log), 3)
        self.assertEqual(self.lines, [f'activation: shell {NEW_SHELL} start confirmed=yes streak=3/3'])
        self.assertEqual(activation.prunable_previous_shell(self.layout), OLD_SHELL)
        self.assertEqual(activation.record_shell_start(self.layout, NEW_SHELL, True), 3)
        activation.begin_trial(self.layout, journal())
        self.assertEqual(activation.prunable_previous_shell(self.layout), '')

    def test_a_failure_or_another_shell_starts_the_streak_again(self):
        for _ in range(3):
            activation.record_shell_start(self.layout, OLD_SHELL, True)
        self.assertEqual(activation.record_shell_start(self.layout, NEW_SHELL, True), 1)
        self.assertEqual(activation.record_shell_start(self.layout, NEW_SHELL, False), 0)
        self.assertEqual(activation.read_health(self.layout), (NEW_SHELL, 0))

    def test_a_broken_health_file_counts_as_none(self):
        for text in ('', '[]', '{"shell": 1, "streak": 3}', f'{{"shell": "{OLD_SHELL}", "streak": "3"}}',
                     f'{{"shell": "{OLD_SHELL}"}}'):
            self.lines.clear()
            self.put('shell/health.json', text)
            self.assertEqual(activation.read_health(self.layout, self.log), ('', 0), text)
            self.assertEqual(len(self.lines), 1, text)

    def test_the_journal_is_immutable(self):
        self.assertRaises(dataclasses.FrozenInstanceError, setattr, journal(), 'state', 'applying')


class StaleTrialTest(Base):
    def current(self, version=NEW_APP, shell=NEW_SHELL):
        self.installed()
        self.put('app/current.txt', f'{version}\n')
        self.put('shell/current.txt', f'{shell}\n')

    def write(self, **change):
        activation.write_journal(self.layout, journal(**change))

    def test_only_an_applied_journal_for_an_older_app_is_stale(self):
        self.assertTrue(activation.stale(journal(), '0.32.0'))
        self.assertFalse(activation.stale(journal(), NEW_APP))
        self.assertFalse(activation.stale(journal(), OLD_APP))
        self.assertFalse(activation.stale(journal(state='applying'), '0.32.0'))
        self.assertFalse(activation.stale(journal(), 'no version'))

    def test_a_stale_journal_keeps_only_a_shell_that_is_still_on_trial(self):
        self.current()
        self.write()
        kept = activation.settle_trial(self.layout, '0.32.0', self.log)
        self.assertEqual((kept.from_app, kept.to_app, kept.python, kept.from_shell, kept.to_shell, kept.nonce),
                         ('0.32.0', '0.32.0', 'same', OLD_SHELL, NEW_SHELL, NONCE))
        self.assertEqual(activation.read_journal(self.layout), kept)
        for change in ({'from_shell': NEW_SHELL}, {'to_shell': 'c' * 16}):
            self.write(**change)
            self.assertIsNone(activation.settle_trial(self.layout, '0.32.0', self.log), change)
            self.assertFalse(activation.trial_file(self.layout).exists())
        self.assertIn('is for app 0.31.0, older than 0.32.0: removed', self.lines[-1])

    def test_a_stale_journal_blocks_no_new_trial_and_a_current_one_does(self):
        self.current()
        self.write()
        self.assertTrue(activation.apply_blocked(self.layout, NEW_APP))
        self.assertFalse(activation.apply_blocked(self.layout, '0.32.0'))
        new = journal(from_app='0.32.0', to_app='0.33.0', nonce='b' * 32)
        activation.begin_trial(self.layout, new, self.log)
        self.assertEqual(activation.read_journal(self.layout), new)
        self.assertRaises(activation.JournalError, activation.begin_trial, self.layout,
                          journal(from_app='0.33.0', nonce='c' * 32))
        self.put('data/update-trial.txt', 'state=applied\n')
        self.assertTrue(activation.apply_blocked(self.layout, '0.32.0'))
        self.assertRaises(activation.JournalError, activation.begin_trial, self.layout, new)

    def test_a_trial_that_replaces_a_stale_one_goes_back_to_the_last_confirmed_shell(self):
        third = 'c' * 16
        for case, old_from, to_shell, want in (
                ('no new shell', OLD_SHELL, NEW_SHELL, OLD_SHELL),
                ('another new shell', OLD_SHELL, third, OLD_SHELL),
                ('the pending shell was the first', '', NEW_SHELL, '')):
            with self.subTest(case=case):
                self.current()
                self.write(from_shell=old_from)
                new = journal(state='applying', from_app='0.32.0', to_app='0.33.0', from_shell=NEW_SHELL,
                              to_shell=to_shell, python='same', nonce='b' * 32, from_ui='electron')
                got = activation.begin_trial(self.layout, new, self.log)
                self.assertEqual((got.from_shell, got.to_shell, got.stub), (want, to_shell, ''))
                self.assertEqual(activation.read_journal(self.layout), got)
                self.assertIn(f'activation: trial {NONCE} for app {NEW_APP} is older than 0.32.0: replaced, '
                              f'a revert goes back to shell {want or "none"}', self.lines)

    def test_the_installed_launcher_waits_for_an_unconfirmed_app_but_not_for_a_shell(self):
        self.current()
        self.assertEqual(activation.update_wait(self.layout, NEW_APP), '')
        self.write()
        self.assertIn(f'update trial {NONCE} is pending (state=applied app={OLD_APP}->{NEW_APP}',
                      activation.update_wait(self.layout, NEW_APP))
        self.write(state='applying')
        self.assertIn('state=applying', activation.update_wait(self.layout, '0.32.0'))
        self.write(from_app=NEW_APP, python='same')
        self.assertEqual(activation.update_wait(self.layout, NEW_APP), '')
        self.assertTrue(activation.trial_file(self.layout).exists())
        self.write()
        self.assertEqual(activation.update_wait(self.layout, '0.32.0'), '')
        self.put('data/update-trial.txt', 'junk')
        self.assertIn('cannot be used', activation.update_wait(self.layout, NEW_APP))


class SettleInstallTest(Base):
    def settle(self, **change):
        self.installed(python=change.get('python', 'python.old-7'))
        self.put('python.next/id', 'waiting')
        activation.write_journal(self.layout, journal(**change))
        return activation.settle_install(self.layout, NEW_APP, self.log)

    def test_the_trial_of_the_app_and_the_runtime_goes_with_a_python_next(self):
        self.assertEqual(self.settle(to_shell=OLD_SHELL), ('dropped', ('data/update-trial.txt',)))
        self.assertFalse((self.root / 'python.next').exists())
        self.assertIsNone(self.read('data/update-trial.txt'))
        self.assertEqual(self.read('python/id'), 'new')
        self.assertEqual(self.lines, [f'activation: install of app {NEW_APP} replaced app and runtime: python.next '
                                      f'removed, trial {NONCE} dropped'])

    def test_a_cut_apply_puts_the_shell_back_and_marks_nothing_failed(self):
        self.assertEqual(self.settle(state='applying', python='next'),
                         ('dropped', ('shell', 'data/update-trial.txt')))
        self.assertEqual((self.read('shell/current.txt'), self.read('shell/previous.txt')), (f'{OLD_SHELL}\n', None))
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertIsNone(self.read('data/update-trial.txt'))
        self.assertFalse((self.root / 'python.next').exists())

    def test_a_cut_apply_that_moved_no_shell_changes_no_pointer(self):
        self.settle(state='applying', to_shell=OLD_SHELL)
        self.assertEqual((self.read('shell/current.txt'), self.read('shell/previous.txt')),
                         (f'{NEW_SHELL}\n', f'{OLD_SHELL}\n'))
        self.assertIsNone(self.read('data/update-trial.txt'))

    def test_a_shell_on_trial_stays_as_a_trial_of_the_shell_alone(self):
        for change in ({}, {'from_shell': ''}, {'stub': 'old', 'python': 'python.old'}):
            with self.subTest(change=change):
                self.assertEqual(self.settle(**change), ('narrowed', ('data/update-trial.txt',)))
                kept = activation.read_journal(self.layout)
                self.assertEqual((kept.state, kept.from_app, kept.to_app, kept.python, kept.stub, kept.nonce,
                                  kept.from_ui, kept.to_shell), ('applied', NEW_APP, NEW_APP, 'same', '', NONCE,
                                                                 'electron', NEW_SHELL))
                self.assertEqual(kept.from_shell, change.get('from_shell', OLD_SHELL))
                self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
                self.assertIn(f'trial {NONCE} narrowed to the shell alone', self.lines[-1])
                self.assertEqual(activation.settle_install(self.layout, NEW_APP), ('left', ()))
                self.assertEqual(activation.read_journal(self.layout), kept)

    def test_a_shell_that_is_no_longer_current_leaves_nothing_to_try(self):
        self.assertEqual(self.settle(to_shell='1111111111111111'), ('dropped', ('data/update-trial.txt',)))
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')

    def test_a_journal_that_cannot_be_read_stays_and_python_next_still_goes(self):
        self.installed()
        self.put('python.next/id', 'waiting')
        self.put('data/update-trial.txt', 'state=applied\n')
        self.assertEqual(activation.settle_install(self.layout, NEW_APP, self.log), ('unreadable', ()))
        self.assertEqual(self.read('data/update-trial.txt'), 'state=applied\n')
        self.assertFalse((self.root / 'python.next').exists())
        self.assertIn('update-trial.txt cannot be used (JournalError), left for the start script', self.lines[-1])

    def test_with_nothing_there_it_says_nothing(self):
        self.installed()
        self.assertEqual(activation.settle_install(self.layout, NEW_APP, self.log), ('none', ()))
        self.assertEqual(self.lines, [])
        self.put('python.next/id', 'waiting')
        self.assertEqual(activation.settle_install(self.layout, NEW_APP, self.log), ('none', ()))
        self.assertEqual(self.lines, [f'activation: install of app {NEW_APP} replaced app and runtime: python.next '
                                      'removed, no trial'])


class StaleStubTrialTest(Base):
    def test_a_stale_journal_keeps_the_stub_on_trial_and_a_new_trial_takes_it_over(self):
        self.installed()
        self.put('app/current.txt', '0.32.0\n')
        activation.write_journal(self.layout, journal(from_shell=NEW_SHELL, stub=activation.STUB_OLD))
        kept = activation.settle_trial(self.layout, '0.32.0', self.log)
        self.assertEqual((kept.from_app, kept.to_app, kept.python, kept.from_shell, kept.to_shell, kept.stub),
                         ('0.32.0', '0.32.0', 'same', NEW_SHELL, NEW_SHELL, 'old'))
        self.assertTrue(activation.stub_only(kept))
        self.assertIn('kept for the stub alone', self.lines[-1])
        self.assertFalse(activation.apply_blocked(self.layout, '0.32.0'))
        self.assertIn('stub=old', activation.update_wait(self.layout, '0.32.0'))
        new = activation.begin_trial(self.layout, journal(from_app='0.32.0', to_app='0.33.0', nonce='b' * 32))
        self.assertEqual(new.stub, 'old')


class ChoiceTest(Base):
    def staged(self, previous=''):
        self.app(NEW_APP)
        self.shell(NEW_SHELL)
        self.put('app/current.txt', f'{NEW_APP}\n')
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        if previous:
            self.shell(previous)
            self.put('shell/previous.txt', f'{previous}\n')

    def trial(self):
        return activation.read_journal(self.layout)

    def test_choosing_the_new_launcher_puts_its_first_start_on_trial(self):
        self.staged()
        activation.choose_ui(self.layout, 'auto', NEW_APP, self.log)
        self.assertEqual(activation.read_ui(self.layout), 'auto')
        got = self.trial()
        self.assertEqual((got.state, got.from_app, got.to_app, got.from_shell, got.to_shell, got.python, got.from_ui),
                         ('applied', NEW_APP, NEW_APP, '', NEW_SHELL, 'same', 'tk'))
        activation.choose_ui(self.layout, 'auto', NEW_APP, self.log)
        self.assertEqual(self.trial(), got)
        done = activation.revert(self.layout, 'exit:1', self.log)
        self.assertEqual((done.app, done.python, done.shell, done.failed), ('kept', 'kept', 'restored', NEW_SHELL))
        self.assertIsNone(self.read('shell/current.txt'))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(activation.usable_shell(self.layout, NEW_APP), '')

    def test_keeping_this_launcher_drops_the_trial_it_had_armed(self):
        self.staged(previous=OLD_SHELL)
        activation.choose_ui(self.layout, 'auto', NEW_APP)
        self.assertEqual(self.trial().from_shell, OLD_SHELL)
        activation.choose_ui(self.layout, 'tk', NEW_APP, self.log)
        self.assertEqual(activation.read_ui(self.layout), 'tk')
        self.assertIsNone(self.trial())
        self.assertTrue(any('dropped: the new launcher was not chosen' in line for line in self.lines))
        pending = journal(from_app=NEW_APP, python='same')
        activation.write_journal(self.layout, pending)
        activation.choose_ui(self.layout, 'tk', NEW_APP)
        self.assertEqual(self.trial(), pending)
        self.assertRaises(ValueError, activation.choose_ui, self.layout, 'ask', NEW_APP)

    def test_a_shell_that_started_before_or_cannot_start_gets_no_trial(self):
        self.staged()
        activation.record_shell_start(self.layout, NEW_SHELL, True)
        activation.choose_ui(self.layout, 'auto', NEW_APP, self.log)
        self.assertIsNone(self.trial())
        activation.record_shell_start(self.layout, NEW_SHELL, False)
        self.app(NEW_APP, accepts='2\n')
        activation.choose_ui(self.layout, 'auto', NEW_APP, self.log)
        self.assertIsNone(self.trial())
        self.assertEqual(activation.read_ui(self.layout), 'auto')
        self.assertIn('activation: no shell trial: no usable shell', self.lines)

    def test_a_downloaded_shell_becomes_current_and_is_on_trial_only_when_chosen(self):
        self.app(NEW_APP)
        self.shell(NEW_SHELL)
        self.assertTrue(activation.adopt_shell(self.layout, NEW_SHELL, NEW_APP, self.log))
        self.assertEqual(activation.current_shell(self.layout), NEW_SHELL)
        self.assertIsNone(self.trial())
        activation.write_ui(self.layout, 'auto')
        self.shell(OLD_SHELL, '2\n')
        self.app(NEW_APP, accepts='2\n')
        self.assertTrue(activation.adopt_shell(self.layout, OLD_SHELL, NEW_APP, self.log))
        self.assertEqual(activation.read_pointer(activation.shell_previous_file(self.layout)), NEW_SHELL)
        self.assertEqual((self.trial().from_shell, self.trial().to_shell), (NEW_SHELL, OLD_SHELL))
        self.assertFalse(activation.adopt_shell(self.layout, NEW_SHELL, NEW_APP, self.log))
        self.app(NEW_APP, accepts='1\n')
        self.assertTrue(activation.adopt_shell(self.layout, NEW_SHELL, NEW_APP, self.log))
        self.assertEqual(self.trial().to_shell, NEW_SHELL)
        self.assertTrue(any('its shell cannot start with app' in line for line in self.lines))
        pending = journal(from_app=OLD_APP, to_app=NEW_APP)
        activation.write_journal(self.layout, pending)
        self.assertFalse(activation.adopt_shell(self.layout, OLD_SHELL, NEW_APP, self.log))
        self.assertEqual(self.trial(), pending)


if __name__ == '__main__':
    unittest.main()
