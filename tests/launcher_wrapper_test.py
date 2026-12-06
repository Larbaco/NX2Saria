# needs: linux
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import appimage_install  # noqa: E402
from launcher import activation  # noqa: E402
from launcher.paths import Layout  # noqa: E402

CASES = json.loads((ROOT / 'tests' / 'activation_selection.json').read_text(encoding='utf-8'))
OLD_APP, NEW_APP = '0.30.0', '0.31.0'
OLD_SHELL, NEW_SHELL = '0123456789abcdef', 'fedcba9876543210'
NONCE = 'a' * 32
TOOLS = ('dirname', 'basename', 'cat', 'date', 'mkdir', 'rm', 'mv', 'sed', 'tr', 'head', 'tail', 'grep', 'cut', 'sort',
         'uniq', 'wc', 'od', 'sleep')

FAKE_PYTHON = '''#!/bin/sh
case "$2" in -c) exec "$REAL_PYTHON" "$@" ;; esac
{ echo python; for a in "$@"; do echo "arg=$a"; done; echo "env=${NX2SARIA_READY_FILE-unset}|${NX2SARIA_ENTRY-unset}"
  echo "id=$(cat "$(dirname "$0")/../id" 2>/dev/null)"; echo end; } >> "$FAKE_RECORD"
sleep "${FAKE_PYTHON_SLEEP:-0}"
exit "${FAKE_PYTHON_EXIT:-0}"
'''

FAKE_ELECTRON = '''#!/bin/sh
D=$(dirname "$0")
N=$(basename "$D")
read mode first second < "$D/mode"
{ echo electron; echo "shell=$N"; for a in "$@"; do echo "arg=$a"; done; echo "ready=$NX2SARIA_READY_FILE"
  echo "entry=$NX2SARIA_ENTRY"; echo end; } >> "$FAKE_RECORD"
echo $$ > "$FAKE_STATE/$N.pid"
case "$mode" in
  ok)
    mkdir -p "$(dirname "$NX2SARIA_READY_FILE")"
    : > "$NX2SARIA_READY_FILE"
    sleep "${first:-0}"
    exit "${second:-0}" ;;
  busy)
    mkdir -p "$(dirname "$NX2SARIA_READY_FILE")"
    printf 'busy\n' > "$NX2SARIA_READY_FILE"
    sleep "${first:-0}"
    exit "${second:-0}" ;;
  exit)
    exit "${first:-0}" ;;
  hang)
    sleep 300 &
    echo $! > "$FAKE_STATE/$N.child"
    wait ;;
  lock)
    setsid sh -c 'exec 9>>"$1"; flock -n 9 || exit 1; echo $$ > "$2"; sleep "$3"' sh "$LOCK_FILE" "$FAKE_STATE/holder.pid" "${first:-5}" &
    while [ ! -s "$FAKE_STATE/holder.pid" ]; do sleep 0.05; done
    exit "${second:-1}" ;;
esac
'''


def alive(pid):
    try:
        os.kill(pid, 0)
        state = Path(f'/proc/{pid}/status').read_text()
    except (ProcessLookupError, FileNotFoundError):
        return False
    return not re.search(r'^State:\s*Z', state, re.M)


def gone(pid, wait=3.0):
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return not alive(pid)


def journal(**change):
    return activation.Journal(**{'state': 'applied', 'from_app': OLD_APP, 'to_app': NEW_APP, 'from_shell': OLD_SHELL,
                                 'to_shell': NEW_SHELL, 'python': 'python.old-7', 'nonce': NONCE,
                                 'from_ui': 'electron', **change})


def snapshot(root):
    skip = {'logs', 'ready'}
    found = {}
    for path in sorted(Path(root).rglob('*')):
        rel = path.relative_to(root)
        if rel.parts[0] == 'data' and len(rel.parts) > 1 and rel.parts[1] in skip:
            continue
        if rel.as_posix() == 'shell/health.json':
            continue
        found[rel.as_posix()] = None if path.is_dir() else path.read_bytes()
    return found


class Base(unittest.TestCase):
    SHELL = 'sh'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.record = self.top / 'record.txt'
        self.state = self.top / 'state'
        self.state.mkdir()
        self.locks = []
        self.addCleanup(self.release_everything)
        self.fresh('install')

    def release_everything(self):
        for f in self.locks:
            f.close()
        for name in ('holder.pid',):
            try:
                os.kill(int((self.state / name).read_text()), signal.SIGKILL)
            except (OSError, ValueError):
                pass

    def fresh(self, name):
        self.root = self.top / name
        self.put('python/bin/python3', FAKE_PYTHON, 0o755)
        appimage_install._write_wrapper(self.root)

    @property
    def layout(self):
        return Layout(root=self.root, app=self.root / 'app' / OLD_APP)

    def put(self, rel, text='', mode=None):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        if mode:
            path.chmod(mode)
        return path

    def read(self, rel):
        path = self.root / rel
        return path.read_text(encoding='utf-8') if path.is_file() else None

    def app(self, version, accepts='1\n'):
        self.put(f'app/{version}/launcher/start.pyw')
        if accepts is not None:
            self.put(f'app/{version}/electron/shell-accepts.txt', accepts)

    def shell(self, shell_id, mode='ok 0 0', interface='1\n'):
        self.put(f'shell/{shell_id}/interface.txt', interface)
        self.put(f'shell/{shell_id}/mode', mode + '\n')
        self.put(f'shell/{shell_id}/NX2Saria-Electron', FAKE_ELECTRON, 0o755)

    def installed(self, python='python.old-7', new_mode='ok 0 0', old_mode='ok 0 0', ui='auto'):
        self.app(OLD_APP)
        self.app(NEW_APP)
        self.shell(OLD_SHELL, old_mode)
        self.shell(NEW_SHELL, new_mode)
        self.put('app/current.txt', f'{NEW_APP}\n')
        self.put('app/previous.txt', f'{OLD_APP}\n')
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.put('shell/previous.txt', f'{OLD_SHELL}\n')
        self.put('data/launcher-ui.json', json.dumps({'ui': ui}))
        self.put('python/id', 'old' if python in ('same', 'next') else 'new')
        if python == 'next':
            self.put('python.next/id', 'new')
            self.put('python.next/bin/python3', FAKE_PYTHON, 0o755)
        elif python != 'same':
            self.put(f'{python}/id', 'old')
            self.put(f'{python}/bin/python3', FAKE_PYTHON, 0o755)

    def write_journal(self, **change):
        activation.write_atomic(self.root / 'data' / 'update-trial.txt', activation.format_journal(journal(**change)))

    def hold_lock(self):
        path = self.root / 'data' / 'launcher.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, 'a+')
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.locks.append(f)
        return f

    def env(self, path=None, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(('NX2SARIA_', 'NX2NAVI_', 'PYTHON', 'FAKE_'))}
        env.update(FAKE_RECORD=str(self.record), FAKE_STATE=str(self.state), REAL_PYTHON=sys.executable,
                   LOCK_FILE=str(self.root / 'data' / 'launcher.lock'), NX2SARIA_CONFIRM_MS='1500')
        if path is not None:
            env['PATH'] = path
        env.update(extra)
        return env

    def limited_path(self, without):
        folder = self.top / 'bin'
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for name in TOOLS + tuple(n for n in ('setsid', 'flock') if n not in without):
            found = shutil.which(name)
            if found:
                (folder / name).symlink_to(found)
        return str(folder)

    def command(self, *args):
        return [shutil.which(self.SHELL), str(self.root / 'nx2saria-launcher'), *args]

    def run_wrapper(self, *args, timeout=60, **env):
        self.record.unlink(missing_ok=True)
        return subprocess.run(self.command(*args), env=self.env(**env), capture_output=True, text=True,
                              timeout=timeout)

    def calls(self):
        out, current = [], None
        if not self.record.is_file():
            return out
        for line in self.record.read_text().splitlines():
            if line in ('python', 'electron'):
                current = {'who': line, 'args': []}
            elif line == 'end':
                out.append(current)
            elif line.startswith('arg='):
                current['args'].append(line[4:])
            else:
                key, _, value = line.partition('=')
                current[key] = value
        return out

    def log(self):
        path = self.root / 'data' / 'logs' / 'launcher.log'
        return path.read_text().splitlines() if path.is_file() else []

    def log_has(self, pattern):
        return any(re.search(pattern, line) for line in self.log())

    def tk_args(self, version, *args):
        return ['-I', str(self.root / 'app' / version / 'launcher' / 'start.pyw'), *args]

    def pid(self, name):
        return int((self.state / name).read_text())


class SelectionTest(Base):
    def test_table(self):
        for number, case in enumerate(CASES):
            with self.subTest(case['name']):
                self.fresh(f'case{number}')
                self.app(OLD_APP, None if case['accepts'] is None else ''.join(f'{i}\n' for i in case['accepts']))
                self.put('app/current.txt', f'{OLD_APP}\n')
                self.put('data/launcher-ui.json', json.dumps({'ui': case['ui']}))
                if case['shell']:
                    self.put('shell/current.txt', case['shell'] + '\n')
                    self.shell(case['shell'], interface=f'{case["interface"]}\n')
                self.put('shell/failed.txt', ''.join(f'{i}\n' for i in case['failed']))
                result = self.run_wrapper(*case['argv'])
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.calls()
                self.assertEqual(len(calls), 1, calls)
                if case['want'] == 'electron':
                    self.assertEqual(calls[0]['who'], 'electron')
                    self.assertEqual(calls[0]['args'], [str(self.root / 'app' / OLD_APP / 'electron'), *case['argv']])
                    self.assertRegex(calls[0]['ready'], re.escape(str(self.root / 'data' / 'ready')) + '/[0-9a-f]{32}$')
                    self.assertEqual(calls[0]['entry'], str(self.root / 'nx2saria-launcher'))
                else:
                    extra = ['--offer-electron'] if case['want'] == 'ask' else []
                    self.assertEqual(calls[0]['who'], 'python')
                    self.assertEqual(calls[0]['args'], self.tk_args(OLD_APP, *case['argv'], *extra))
                    self.assertEqual(calls[0]['env'], 'unset|unset')
                if case['shell']:
                    self.assertTrue(self.log_has(rf'launcher: start ui={case["want"]} reason={case["reason"]} '), self.log())
                    if case['want'] == 'electron':
                        self.assertTrue(self.log_has(r'launcher: start ui=electron .* confirm_ms=1500 streak=0$'))
                else:
                    self.assertEqual(self.log(), [])

    def test_the_start_line_names_the_shell_as_activation_choose_does(self):
        seen = set()
        for number, case in enumerate(CASES):
            if not case['shell']:
                continue
            with self.subTest(case['name']):
                self.fresh(f'parity{number}')
                self.app(OLD_APP, None if case['accepts'] is None else ''.join(f'{i}\n' for i in case['accepts']))
                self.put('app/current.txt', f'{OLD_APP}\n')
                self.put('data/launcher-ui.json', json.dumps({'ui': case['ui']}))
                self.put('shell/current.txt', case['shell'] + '\n')
                self.shell(case['shell'], interface=f'{case["interface"]}\n')
                self.put('shell/failed.txt', ''.join(f'{i}\n' for i in case['failed']))
                said = []
                chosen = activation.choose(self.layout, case['argv'], OLD_APP, said.append)
                self.assertEqual(self.run_wrapper(*case['argv']).returncode, 0)
                start, = [line for line in self.log() if 'launcher: start ' in line]
                fields = r'ui=(\S+) reason=(\S+) setting=(\S+) app=(\S+) shell=(\S+) interface=(\S+)'
                wrapper = re.search(fields, start).groups()
                module = re.search(fields, said[-1]).groups()
                self.assertEqual(wrapper[:2], (chosen.ui, chosen.reason))
                self.assertEqual(wrapper[4:], module[4:])
                if chosen.reason not in ('flag_tk', 'play', 'argument'):
                    self.assertEqual(wrapper, module)
                seen.add((chosen.reason, module[4] != 'none'))
        self.assertEqual(seen, {(reason, True) for reason in ('flag_tk', 'play', 'argument', 'setting_tk',
                                                              'no_accepts', 'interface', 'failed', 'setting_ask',
                                                              'selected')})

    def test_a_tk_setting_over_a_current_shell_still_names_the_shell(self):
        self.installed()
        self.put('data/launcher-ui.json', json.dumps({'ui': 'tk'}))
        before = snapshot(self.root)
        self.assertEqual(self.run_wrapper().returncode, 0)
        self.assertEqual([c['args'] for c in self.calls()], [self.tk_args(NEW_APP)])
        self.assertEqual(snapshot(self.root), before)
        self.assertIn(f'launcher: start ui=tk reason=setting_tk setting=tk app={NEW_APP} shell={NEW_SHELL} interface=1',
                      self.log()[0])
        said = []
        activation.choose(self.layout, [], NEW_APP, said.append)
        self.assertEqual(said[-1].removeprefix('activation: '),
                         f'start ui=tk reason=setting_tk setting=tk app={NEW_APP} shell={NEW_SHELL} interface=1')

    def test_a_tk_install_without_a_shell_writes_no_log(self):
        self.app(OLD_APP)
        self.put('app/current.txt', f'{OLD_APP}\n')
        result = self.run_wrapper('--play')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls()[0]['args'], self.tk_args(OLD_APP, '--play'))
        self.assertEqual(self.log(), [])

    def test_the_tk_command_line_is_the_one_of_the_old_wrapper(self):
        self.installed()
        self.put('data/launcher-ui.json', json.dumps({'ui': 'tk'}))
        for args in ([], ['--tk'], ['--play'], ['check', '--json'], ['--from', 'a b', '--tk'], ['']):
            with self.subTest(args=args):
                result = self.run_wrapper(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([c['args'] for c in self.calls()], [self.tk_args(NEW_APP, *args)])

    def test_the_tk_exit_status_is_kept(self):
        self.installed()
        self.put('data/launcher-ui.json', json.dumps({'ui': 'tk'}))
        self.put('app/previous.txt', f'{NEW_APP}\n')
        self.assertEqual(self.run_wrapper(FAKE_PYTHON_EXIT='9').returncode, 9)

    def test_ui_file_forms(self):
        self.installed()
        for text, want in (('{"ui": "tk"}', 'tk'), ('{\n "ui": "tk",\n "other": 1\n}\n', 'tk'),
                           ('﻿{"ui":"auto"}', 'electron'), ('{"ui": "ask"}\r\n', 'ask'), ('', 'ask'),
                           ('not json', 'ask'), ('[]', 'ask'), ('{"ui": 3}', 'ask'), ('{"ui": "Tk"}', 'ask'),
                           ('{"x": 1}', 'ask')):
            with self.subTest(text=text):
                self.put('data/launcher-ui.json', text)
                (self.root / 'data' / 'logs' / 'launcher.log').unlink(missing_ok=True)
                self.run_wrapper()
                self.assertTrue(self.log_has(rf'launcher: start ui={want} '), self.log())
                self.assertEqual(self.log_has('launcher-ui.json has no valid ui'), text in ('', 'not json', '[]', '{"ui": 3}', '{"ui": "Tk"}', '{"x": 1}'))

    def test_a_missing_ui_file_asks(self):
        self.installed()
        (self.root / 'data' / 'launcher-ui.json').unlink()
        self.run_wrapper()
        self.assertTrue(self.log_has(r'launcher: start ui=ask reason=setting_ask setting=ask'))
        self.assertFalse(self.log_has('has no valid ui'))

    def test_pointer_forms(self):
        self.installed()
        for pointer, interface, want in ((f'﻿{NEW_SHELL}\r\n', '1\r\n', 'electron'), (NEW_SHELL.upper(), '1', 'tk'),
                                         (NEW_SHELL[:15], '1', 'tk'), ('../x', '1', 'tk'), (NEW_SHELL, '0', 'tk'),
                                         (NEW_SHELL, '1\n2', 'tk'), (NEW_SHELL, '', 'tk'), (NEW_SHELL, '1 2', 'tk')):
            with self.subTest(pointer=pointer, interface=interface):
                self.put('shell/current.txt', pointer)
                self.put(f'shell/{NEW_SHELL}/interface.txt', interface)
                self.assertEqual(self.run_wrapper().returncode, 0)
                self.assertEqual(self.calls()[0]['who'], 'electron' if want == 'electron' else 'python')

    def test_accept_list_forms(self):
        self.installed()
        for text, want in (('1\n2\n', 'electron'), ('\n 1 \r\n\n', 'electron'), ('', 'python'), ('1\nx\n', 'python'),
                           ('0\n', 'python'), ('2\n', 'python'), ('﻿1\n', 'electron')):
            with self.subTest(text=text):
                self.put(f'app/{NEW_APP}/electron/shell-accepts.txt', text)
                self.run_wrapper()
                self.assertEqual(self.calls()[0]['who'], want)

    def test_an_unsafe_version_has_no_accepts(self):
        self.installed()
        self.put('app/current.txt', '../x\n')
        self.put('app/../x/launcher/start.pyw')
        self.run_wrapper()
        self.assertEqual(self.calls()[0]['who'], 'python')
        self.assertTrue(self.log_has('reason=no_accepts'))

    def test_failed_txt_with_blanks_and_noise(self):
        self.installed()
        self.put('shell/failed.txt', f'junk\n\n  {NEW_SHELL}  \r\n')
        self.run_wrapper()
        self.assertEqual(self.calls()[0]['who'], 'python')
        self.assertTrue(self.log_has('reason=failed'))

    def test_without_setsid_the_start_is_tk_and_says_why(self):
        self.installed()
        self.run_wrapper(path=self.limited_path(('setsid',)))
        self.assertEqual([c['who'] for c in self.calls()], ['python'])
        self.assertTrue(self.log_has('launcher: start ui=tk reason=no_setsid '))

    def test_the_shell_is_not_started_without_the_marker_folder(self):
        self.installed()
        self.put('data/ready', 'a file')
        self.run_wrapper()
        self.assertEqual([c['who'] for c in self.calls()], ['python'])
        self.assertTrue(self.log_has('cannot create data/ready'))


class ElectronStartTest(Base):
    def test_a_confirmed_trial_commits_and_counts_the_start(self):
        self.installed(new_mode='ok 0.4 3')
        self.write_journal()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 3, result.stderr)
        call, = self.calls()
        self.assertEqual(call['who'], 'electron')
        self.assertEqual(call['shell'], NEW_SHELL)
        self.assertEqual(call['ready'], str(self.root / 'data' / 'ready' / NONCE))
        self.assertEqual(call['args'], [str(self.root / 'app' / NEW_APP / 'electron')])
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertEqual(activation.read_health(self.layout), (NEW_SHELL, 1))
        self.assertEqual(self.read('shell/health.json'), '{"shell": "fedcba9876543210", "streak": 1}\n')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(sorted(p.name for p in (self.root / 'data' / 'ready').iterdir()), [])
        self.assertTrue(self.log_has(rf'launcher: start ui=electron reason=selected setting=auto app={NEW_APP} '
                                     rf'shell={NEW_SHELL} interface=1 confirm_ms=1500 streak=0$'))
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} confirmed in \d+ ms app={NEW_APP} shell={NEW_SHELL}$'))
        self.assertTrue(self.log_has(rf'wrapper: shell {NEW_SHELL} start confirmed=yes streak=1/3$'))

    def test_the_stub_key_of_a_trial_is_accepted_and_ignored(self):
        self.installed(new_mode='ok 0.4 0')
        self.write_journal(stub='old')
        self.put('NX2Saria.exe.old', 'x')
        self.assertEqual(self.run_wrapper().returncode, 0)
        self.assertIsNone(self.read('data/update-trial.txt'))
        self.assertIsNone(self.read('data/update-trial.txt.bad'))
        self.assertEqual(self.read('NX2Saria.exe.old'), 'x')
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} confirmed in \d+ ms '))

    def test_a_failed_start_with_the_stub_key_reverts_everything_else(self):
        self.installed(new_mode='exit 4')
        self.write_journal(stub='old')
        self.put('NX2Saria.exe.old', 'x')
        self.assertEqual(self.run_wrapper().returncode, 0)
        self.assertIsNone(self.read('data/update-trial.txt'))
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertEqual(self.read('NX2Saria.exe.old'), 'x')
        self.assertFalse((self.root / 'NX2Saria.exe').exists())

    def test_an_unknown_stub_value_sets_the_journal_aside(self):
        self.installed()
        self.put('data/update-trial.txt', activation.format_journal(journal()).decode() + 'stub=new\n')
        self.assertEqual(self.run_wrapper().returncode, 0)
        self.assertTrue(self.log_has(r'wrapper: update-trial.txt is invalid \(bad stub\); set aside'))

    def test_a_busy_marker_confirms_the_start_but_commits_and_reverts_nothing(self):
        self.installed(new_mode='busy 0.4 0')
        self.write_journal()
        before = self.read('data/update-trial.txt')
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call['who'] for call in self.calls()], ['electron'])
        self.assertEqual(self.read('data/update-trial.txt'), before)
        self.assertEqual(activation.read_health(self.layout), ('', 0))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertTrue(self.log_has(r'wrapper: electron up in \d+ ms but another launcher holds the lock: nothing committed$'))
        self.assertFalse(self.log_has(r'wrapper: trial .* confirmed'))
        self.assertFalse(self.log_has(r'wrapper: rolled back'))

    def test_the_trial_arguments_reach_the_shell(self):
        self.installed()
        self.write_journal()
        self.assertEqual(self.run_wrapper('--continue-update', OLD_APP).returncode, 0)
        self.assertEqual(self.calls()[0]['args'], [str(self.root / 'app' / NEW_APP / 'electron'),
                                                   '--continue-update', OLD_APP])

    def test_an_ordinary_start_counts_confirmed_starts_up_to_three(self):
        self.installed()
        seen = []
        for _ in range(5):
            self.assertEqual(self.run_wrapper().returncode, 0)
            seen.append(activation.read_health(self.layout))
        self.assertEqual(seen, [(NEW_SHELL, 1), (NEW_SHELL, 2), (NEW_SHELL, 3), (NEW_SHELL, 3), (NEW_SHELL, 3)])
        self.assertTrue(self.log_has(r'wrapper: electron start confirmed in \d+ ms$'))
        self.assertFalse(self.log_has('trial'))
        self.assertTrue(self.log_has('launcher: start ui=electron .* streak=2$'))

    def test_another_shell_starts_the_count_again(self):
        self.installed()
        self.put('shell/health.json', '{"shell": "%s", "streak": 3}\n' % OLD_SHELL)
        self.run_wrapper()
        self.assertEqual(activation.read_health(self.layout), (NEW_SHELL, 1))

    def test_an_invalid_health_file_starts_the_count_again(self):
        self.installed()
        for text in ('', 'x', '{"shell": "zz", "streak": 2}', '{"shell": "%s", "streak": -1}' % NEW_SHELL,
                     '{"shell": "%s"}' % NEW_SHELL):
            with self.subTest(text=text):
                self.put('shell/health.json', text)
                (self.root / 'data' / 'logs' / 'launcher.log').unlink(missing_ok=True)
                self.run_wrapper()
                self.assertEqual(activation.read_health(self.layout), (NEW_SHELL, 1))
                self.assertTrue(self.log_has('health.json is invalid; the streak starts again'))

    def test_a_trial_that_exits_at_once_with_code_zero_is_reverted_and_the_previous_launcher_starts(self):
        self.installed(new_mode='exit 0')
        self.write_journal()
        result = self.run_wrapper('--continue-update', OLD_APP)
        self.assertEqual(result.returncode, 0, result.stderr)
        first, second = self.calls()
        self.assertEqual((first['shell'], second['shell']), (NEW_SHELL, OLD_SHELL))
        self.assertEqual(second['args'], [str(self.root / 'app' / OLD_APP / 'electron'), '--rolled-back', NEW_APP])
        self.assertNotEqual(second['ready'], first['ready'])
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertFalse((self.root / 'app' / 'previous.txt').exists())
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('python/id'), 'old')
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertTrue(self.log_has(rf'wrapper: shell {NEW_SHELL} start confirmed=no streak=0/3$'))
        self.assertTrue(self.log_has(rf'wrapper: rolled back reason=exit:0 app={OLD_APP}<-{NEW_APP}:restored '
                                     rf'python=restored shell={OLD_SHELL}<-{NEW_SHELL}:restored failed={NEW_SHELL}$'))
        self.assertTrue(self.log_has(rf'launcher: start ui=electron reason=selected setting=auto app={OLD_APP} '
                                     rf'shell={OLD_SHELL} .* streak=0$'))
        self.assertTrue(self.log_has(rf'wrapper: shell {OLD_SHELL} start confirmed=yes streak=1/3$'))

    def test_the_exit_code_is_the_reason(self):
        self.installed(new_mode='exit 7')
        self.write_journal()
        self.run_wrapper()
        self.assertTrue(self.log_has('wrapper: rolled back reason=exit:7 '))

    def test_a_trial_that_never_confirms_is_killed_with_its_children_and_reverted(self):
        self.installed(new_mode='hang')
        self.write_journal()
        began = time.monotonic()
        result = self.run_wrapper(NX2SARIA_CONFIRM_MS='1200')
        spent = time.monotonic() - began
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(spent, 1.2)
        self.assertLess(spent, 15)
        self.assertTrue(gone(self.pid(f'{NEW_SHELL}.pid')))
        self.assertTrue(gone(self.pid(f'{NEW_SHELL}.child')))
        self.assertEqual([c['shell'] for c in self.calls()], [NEW_SHELL, OLD_SHELL])
        self.assertTrue(self.log_has('wrapper: rolled back reason=timeout '))
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')

    def test_one_hop_then_tk(self):
        self.installed(new_mode='exit 1', old_mode='exit 2')
        self.write_journal()
        result = self.run_wrapper('--continue-update', OLD_APP)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertEqual([c['who'] for c in calls], ['electron', 'electron', 'python'])
        self.assertEqual(calls[1]['args'], [str(self.root / 'app' / OLD_APP / 'electron'), '--rolled-back', NEW_APP])
        self.assertEqual(calls[2]['args'], self.tk_args(OLD_APP, '--rolled-back', NEW_APP))
        self.assertEqual(calls[2]['env'], 'unset|unset')
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertTrue(self.log_has('wrapper: the previous launcher failed too; opening Tk'))
        self.assertTrue(self.log_has(rf'wrapper: shell {OLD_SHELL} start confirmed=no streak=0/3$'))

    def test_without_a_journal_a_failure_opens_tk_once_and_reverts_nothing(self):
        self.installed(new_mode='exit 2')
        result = self.run_wrapper('--from', '/some dir')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertEqual([c['who'] for c in calls], ['electron', 'python'])
        self.assertEqual(calls[1]['args'], self.tk_args(NEW_APP, '--from', '/some dir'))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertTrue(self.log_has('wrapper: electron start failed reason=exit:2 '))
        self.assertTrue(self.log_has('wrapper: no update trial; opening Tk once'))
        self.assertEqual(activation.read_health(self.layout), (NEW_SHELL, 0))

    def test_a_timeout_without_a_journal_opens_tk_once(self):
        self.installed(new_mode='hang')
        self.run_wrapper(NX2SARIA_CONFIRM_MS='800')
        self.assertEqual([c['who'] for c in self.calls()], ['electron', 'python'])
        self.assertTrue(gone(self.pid(f'{NEW_SHELL}.child')))
        self.assertTrue(self.log_has('wrapper: electron start failed reason=timeout '))

    def test_a_failure_after_the_marker_reverts_nothing(self):
        self.installed(new_mode='ok 0.3 5')
        self.write_journal()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 5)
        self.assertEqual([c['who'] for c in self.calls()], ['electron'])
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))

    def test_a_marker_from_an_earlier_run_does_not_confirm(self):
        self.installed(new_mode='exit 1')
        self.write_journal()
        self.put(f'data/ready/{NONCE}')
        self.run_wrapper()
        self.assertTrue(self.log_has('wrapper: rolled back reason=exit:1 '))

    def test_a_malformed_confirm_deadline_is_the_default(self):
        self.installed()
        self.run_wrapper(NX2SARIA_CONFIRM_MS='soon')
        self.assertTrue(self.log_has('confirm_ms=45000 '))

    def test_the_journal_changing_during_the_start_is_not_reverted(self):
        self.installed(new_mode='exit 1')
        self.write_journal()
        self.shell(NEW_SHELL, 'exit 1')
        (self.root / 'shell' / NEW_SHELL / 'NX2Saria-Electron').write_text(
            FAKE_ELECTRON.replace('case "$mode"', f'printf "x" >> "$FAKE_ROOT/data/update-trial.txt"\ncase "$mode"'))
        self.run_wrapper(FAKE_ROOT=str(self.root))
        self.assertTrue(self.root.joinpath('data', 'update-trial.txt').is_file())
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertTrue(self.log_has('wrapper: not reverted: the journal changed during the start'))
        self.assertEqual(self.calls()[-1]['who'], 'python')

    def test_a_terminated_wrapper_stops_the_shell_and_keeps_the_trial(self):
        self.installed(new_mode='hang')
        self.write_journal()
        proc = subprocess.Popen(self.command(), env=self.env(NX2SARIA_CONFIRM_MS='30000'), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        until = time.monotonic() + 10
        while not (self.state / f'{NEW_SHELL}.child').is_file() and time.monotonic() < until:
            time.sleep(0.05)
        time.sleep(0.3)
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 143)
        self.assertTrue(gone(self.pid(f'{NEW_SHELL}.pid')))
        self.assertTrue(gone(self.pid(f'{NEW_SHELL}.child')))
        self.assertEqual(activation.read_journal(self.layout).state, 'applied')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertEqual([c['who'] for c in self.calls()], ['electron'])


class ElectronStartUnderBashTest(ElectronStartTest):
    SHELL = 'bash'


@unittest.skipUnless(shutil.which('bash'), 'needs bash')
class BashSelectionTest(SelectionTest):
    SHELL = 'bash'


class LockTest(Base):
    def test_an_applying_journal_is_reverted_before_anything_starts(self):
        self.installed()
        self.write_journal(state='applying')
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        first, = self.calls()
        self.assertEqual(first['shell'], OLD_SHELL)
        self.assertEqual(first['args'], [str(self.root / 'app' / OLD_APP / 'electron'), '--rolled-back', NEW_APP])
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertEqual(self.read('python/id'), 'old')
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertTrue(self.log_has(rf'wrapper: rolled back reason=applying app={OLD_APP}<-{NEW_APP}:restored '
                                     rf'python=restored shell={OLD_SHELL}<-{NEW_SHELL}:restored failed=none$'))
        self.assertLess([i for i, line in enumerate(self.log()) if 'rolled back' in line][0],
                        [i for i, line in enumerate(self.log()) if 'launcher: start' in line][0])

    def test_an_applying_journal_with_the_lock_held_is_left_alone(self):
        self.installed()
        self.write_journal(state='applying')
        before = snapshot(self.root)
        self.hold_lock()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('python/id'), 'new')
        self.assertEqual(activation.read_journal(self.layout).state, 'applying')
        after = snapshot(self.root)
        self.assertEqual({k: v for k, v in after.items() if k != 'data/launcher.lock'},
                         {k: v for k, v in before.items() if k != 'data/launcher.lock'})
        self.assertEqual(len([line for line in self.log() if 'revert skipped, lock held' in line]), 1)
        call, = self.calls()
        self.assertEqual(call['shell'], NEW_SHELL)
        self.assertEqual(call['args'], [str(self.root / 'app' / NEW_APP / 'electron')])
        self.assertNotEqual(call['ready'], str(self.root / 'data' / 'ready' / NONCE))

    def test_an_applying_journal_with_the_lock_held_and_a_failing_shell_still_reverts_nothing(self):
        self.installed(new_mode='exit 1')
        self.write_journal(state='applying')
        self.hold_lock()
        self.run_wrapper()
        self.assertEqual([c['who'] for c in self.calls()], ['electron', 'python'])
        self.assertEqual(activation.read_journal(self.layout).state, 'applying')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertIsNone(self.read('shell/failed.txt'))

    def test_a_pending_trial_with_the_lock_held_is_not_a_trial_start(self):
        self.installed()
        self.write_journal()
        self.hold_lock()
        self.assertEqual(self.run_wrapper().returncode, 0)
        call, = self.calls()
        self.assertNotEqual(call['ready'], str(self.root / 'data' / 'ready' / NONCE))
        self.assertEqual(activation.read_journal(self.layout).state, 'applied')
        self.assertFalse(self.log_has('trial'))
        self.assertTrue(self.log_has('wrapper: electron start confirmed in'))

    def test_a_failure_while_another_process_holds_the_lock_reverts_nothing(self):
        self.installed(new_mode='lock 8 1')
        self.write_journal()
        began = time.monotonic()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(time.monotonic() - began, 2.5)
        self.assertEqual([c['who'] for c in self.calls()], ['electron', 'python'])
        self.assertEqual(activation.read_journal(self.layout).state, 'applied')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertEqual(self.read('python/id'), 'new')
        self.assertTrue(self.log_has('wrapper: revert skipped, lock held'))
        self.assertFalse(self.log_has('rolled back'))

    def test_a_lock_that_frees_within_the_grace_lets_the_revert_run(self):
        self.installed(new_mode='lock 1 1')
        self.write_journal()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c['shell'] for c in self.calls() if c['who'] == 'electron'], [NEW_SHELL, OLD_SHELL])
        self.assertTrue(self.log_has('wrapper: rolled back reason=exit:1 '))
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')

    def test_the_lock_is_checked_with_python_where_flock_is_missing(self):
        path = self.limited_path(('flock',))
        self.installed()
        self.write_journal(state='applying')
        self.hold_lock()
        self.run_wrapper(path=path)
        self.assertTrue(self.log_has('wrapper: revert skipped, lock held'))
        self.assertEqual(activation.read_journal(self.layout).state, 'applying')
        self.locks.pop().close()
        self.run_wrapper(path=path)
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')

    def test_a_lock_that_cannot_be_checked_counts_as_held(self):
        self.installed()
        self.write_journal(state='applying')
        self.put('data/launcher.lock')
        self.put('python/bin/python3', '#!/bin/sh\nexit 3\n', 0o755)
        self.run_wrapper(path=self.limited_path(('flock',)))
        self.assertEqual(activation.read_journal(self.layout).state, 'applying')
        self.assertTrue(self.log_has('wrapper: revert skipped, lock held'))

    def test_a_free_lock_file_is_free(self):
        self.installed()
        self.write_journal(state='applying')
        self.put('data/launcher.lock')
        self.run_wrapper()
        self.assertIsNone(activation.read_journal(self.layout))


class RuntimeSwapTest(Base):
    def old_folder(self):
        found, = self.root.glob('python.old-*')
        return found.name

    def test_a_waiting_runtime_is_swapped_in_before_the_trial_start(self):
        self.installed(python='next')
        self.write_journal(python='next')
        result = self.run_wrapper('--continue-update', OLD_APP)
        self.assertEqual(result.returncode, 0, result.stderr)
        old = self.old_folder()
        self.assertEqual((self.read('python/id'), self.read(f'{old}/id')), ('new', 'old'))
        self.assertFalse((self.root / 'python.next').exists())
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertTrue(self.log_has(rf'wrapper: swap runtime done old={old} trial={NONCE}$'))

    def test_a_failed_trial_gets_the_swapped_out_runtime_back(self):
        self.installed(python='next', new_mode='exit 4')
        self.write_journal(python='next')
        self.run_wrapper()
        self.assertEqual((self.read('python/id'), self.read('python.failed/id')), ('old', 'new'))
        self.assertEqual(list(self.root.glob('python.old-*')), [])
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertTrue(self.log_has('wrapper: rolled back reason=exit:4 .* python=restored '))

    def test_a_tk_start_after_the_swap_records_the_folder_and_confirms(self):
        self.installed(python='next', ui='tk')
        self.write_journal(python='next')
        self.assertEqual(self.run_wrapper().returncode, 0)
        old = self.old_folder()
        self.assertEqual(self.calls()[0]['id'], 'new')
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} app confirmed by Tk, shell pending .* python={old} '))

    def test_a_held_lock_leaves_the_runtime_waiting(self):
        self.installed(python='next', ui='tk')
        self.write_journal(python='next')
        self.hold_lock()
        self.run_wrapper()
        self.assertEqual((self.read('python/id'), self.read('python.next/id')), ('old', 'new'))
        self.assertTrue(self.log_has('wrapper: swap runtime skipped: lock held'))


class RevertTest(Base):
    VARIANTS = {
        'all together': {},
        'app alone': {'python': 'same', 'from_shell': NEW_SHELL},
        'python alone': {'from_app': NEW_APP, 'from_shell': NEW_SHELL},
        'shell alone': {'from_app': NEW_APP, 'python': 'same'},
        'python waiting': {'python': 'next'},
        'a first shell': {'from_shell': ''},
        'nothing to undo': {'from_app': NEW_APP, 'from_shell': NEW_SHELL, 'python': 'same'},
    }

    def prepare(self, change):
        self.installed(python=change.get('python', 'python.old-7'), new_mode='exit 4')
        if change.get('from_shell') == '':
            self.put('shell/previous.txt', '')
        self.write_journal(**change)

    def test_the_wrapper_undoes_what_activation_revert_undoes(self):
        for name, change in self.VARIANTS.items():
            for state, reason in (('applying', 'applying'), ('applied', 'exit:4')):
                with self.subTest(name, state=state):
                    self.fresh(f'{name}-{state}'.replace(' ', '_'))
                    self.prepare({**change, 'state': state})
                    twin = self.top / f'twin-{name}-{state}'.replace(' ', '_')
                    shutil.copytree(self.root, twin)
                    if state == 'applied' and change.get('python') == 'next':
                        os.replace(twin / 'python', twin / 'python.old-1')
                        os.replace(twin / 'python.next', twin / 'python')
                        activation.write_atomic(twin / 'data' / 'update-trial.txt',
                                                activation.format_journal(journal(**{**change, 'python': 'python.old-1'})))
                    done = activation.revert(Layout(root=twin, app=twin / 'app' / OLD_APP), reason)
                    self.assertTrue(done.complete)
                    self.run_wrapper()
                    self.assertEqual(snapshot(self.root), snapshot(twin))
                    if state == 'applied':
                        self.assertTrue(self.log_has(f'wrapper: rolled back reason={reason} '))

    def test_the_log_names_what_each_part_did(self):
        self.prepare({'state': 'applying', 'python': 'next', 'from_app': NEW_APP, 'from_shell': NEW_SHELL})
        self.run_wrapper()
        self.assertTrue(self.log_has(rf'wrapper: rolled back reason=applying app={NEW_APP}<-{NEW_APP}:kept '
                                     rf'python=dropped shell={NEW_SHELL}<-{NEW_SHELL}:kept failed=none$'))

    def test_a_missing_old_app_is_not_restored(self):
        self.prepare({'state': 'applying'})
        shutil.rmtree(self.root / 'app' / OLD_APP)
        self.run_wrapper()
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertTrue(self.log_has(f'app={OLD_APP}<-{NEW_APP}:missing '))
        self.assertIsNone(activation.read_journal(self.layout))

    def test_a_failed_runtime_is_set_aside(self):
        self.prepare({'state': 'applying'})
        self.put('python.failed/stale', 'x')
        self.run_wrapper()
        self.assertEqual(self.read('python.failed/id'), 'new')
        self.assertIsNone(self.read('python.failed/stale'))
        self.assertEqual(self.read('python/id'), 'old')

    def test_a_revert_can_run_twice(self):
        self.prepare({'state': 'applying'})
        text = (self.root / 'data' / 'update-trial.txt').read_bytes()
        self.run_wrapper()
        once = snapshot(self.root)
        activation.write_atomic(self.root / 'data' / 'update-trial.txt', text)
        self.run_wrapper()
        self.assertEqual(snapshot(self.root), once)

    @unittest.skipIf(os.geteuid() == 0, 'root ignores folder permissions')
    def test_a_step_that_fails_keeps_the_journal(self):
        self.prepare({'state': 'applying'})
        shutil.rmtree(self.root / 'python.old-7')
        (self.root / 'shell').chmod(0o555)
        self.addCleanup((self.root / 'shell').chmod, 0o755)
        self.run_wrapper()
        self.assertEqual(activation.read_journal(self.layout).state, 'applying')
        self.assertTrue(self.log_has('wrapper: rollback incomplete, journal kept for the next start: shell;'))
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')

    def test_an_invalid_journal_is_set_aside(self):
        for number, text in enumerate(('junk\n', 'state=applied\n', 'state=applied', 'a=1\na=2\n',
                                       activation.format_journal(journal()).decode().replace('to_app=0.31.0', 'to_app=../x'),
                                       activation.format_journal(journal()).decode().replace('python=python.old-7',
                                                                                             'python=../old'))):
            with self.subTest(text=text):
                self.fresh(f'invalid{number}')
                self.installed(ui='tk')
                self.put('data/update-trial.txt', text)
                self.run_wrapper()
                self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
                self.assertEqual(self.read('data/update-trial.txt.bad'), text)
                self.assertTrue(self.log_has(r'wrapper: update-trial.txt is invalid \(.+\); set aside as update-trial.txt.bad$'))
                self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
                self.assertEqual([c['who'] for c in self.calls()], ['python'])

    def test_a_journal_for_a_tk_start_is_left_for_the_next_electron_start(self):
        self.installed()
        self.write_journal()
        before = (self.root / 'data' / 'update-trial.txt').read_bytes()
        for args in (['--play'], ['--tk'], ['check']):
            self.assertEqual(self.run_wrapper(*args).returncode, 0)
            self.assertEqual([c['who'] for c in self.calls()], ['python'])
            self.assertEqual(activation.read_journal(self.layout), journal(from_app=NEW_APP, python='same'))
            self.write_journal()
            self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), before)
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')

    def test_the_previous_launcher_after_a_revert_can_be_tk(self):
        self.installed(new_mode='exit 1')
        self.put('shell/previous.txt', '')
        self.write_journal(from_shell='', from_ui='tk')
        self.assertEqual(self.run_wrapper('--continue-update', OLD_APP).returncode, 0)
        electron, tk = self.calls()
        self.assertEqual(tk['args'], self.tk_args(OLD_APP, '--rolled-back', NEW_APP))
        self.assertFalse((self.root / 'shell' / 'current.txt').exists())
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')

    def test_the_old_tk_rollback_still_works_after_a_revert(self):
        self.installed(new_mode='exit 1', ui='tk')
        self.put('app/previous.txt', f'{OLD_APP}\n')
        self.put('python.old/bin/python3', FAKE_PYTHON, 0o755)
        self.put('python.old/id', 'older')
        self.run_wrapper(FAKE_PYTHON_EXIT='86')
        tk = self.calls()
        self.assertEqual([c['args'] for c in tk], [self.tk_args(NEW_APP), self.tk_args(OLD_APP, '--rolled-back', NEW_APP)])
        self.assertEqual(self.read('python/id'), 'older')
        self.assertTrue(self.log_has(rf'wrapper: {NEW_APP} exited 86; back to {OLD_APP}$'))


class ChosenInTkTest(Base):
    def staged(self, mode):
        self.app(NEW_APP)
        self.shell(NEW_SHELL, mode)
        self.put('app/current.txt', f'{NEW_APP}\n')
        self.put('shell/current.txt', f'{NEW_SHELL}\n')
        self.run_wrapper()
        self.assertEqual(self.calls()[0]['args'], self.tk_args(NEW_APP, '--offer-electron'))
        activation.choose_ui(self.layout, 'auto', NEW_APP)
        self.assertEqual(activation.read_journal(self.layout).to_shell, NEW_SHELL)

    def test_the_first_start_after_the_offer_commits_the_trial(self):
        self.staged('ok 0 0')
        self.assertEqual(self.run_wrapper().returncode, 0)
        self.assertEqual([c['who'] for c in self.calls()], ['electron'])
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertTrue(self.log_has(r'wrapper: trial [0-9a-f]{32} confirmed in '))

    def test_a_new_launcher_that_does_not_come_up_gives_back_the_installed_one(self):
        self.staged('exit 1')
        self.assertEqual(self.run_wrapper().returncode, 0)
        electron, tk = self.calls()
        self.assertEqual(tk['args'], self.tk_args(NEW_APP, '--rolled-back', NEW_APP))
        self.assertFalse((self.root / 'shell' / 'current.txt').exists())
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertIsNone(activation.read_journal(self.layout))


class TkConfirmsTest(Base):
    CONFIRMED = {'from_app': NEW_APP, 'python': 'same'}

    def tk_start(self, *args, **env):
        result = self.run_wrapper(*args, **env)
        self.assertEqual(result.returncode, int(env.get('FAKE_PYTHON_EXIT', 0)), result.stderr)
        return result

    def test_a_tk_start_confirms_the_app_and_the_runtime_and_leaves_the_shell_on_trial(self):
        self.installed(ui='tk')
        self.write_journal()
        self.tk_start()
        self.assertEqual([c['who'] for c in self.calls()], ['python'])
        self.assertEqual(activation.read_journal(self.layout), journal(**self.CONFIRMED))
        self.assertEqual(activation.runtimes_to_keep(self.layout), set())
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertEqual(self.read('python/id'), 'new')
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} app confirmed by Tk, shell pending app={OLD_APP}->{NEW_APP} '
                                     rf'python=python.old-7 shell={OLD_SHELL}->{NEW_SHELL}$'))
        self.assertEqual(len([line for line in self.log() if 'confirmed by Tk' in line]), 1)

    def test_it_also_confirms_on_an_ask_start(self):
        self.installed(ui='ask')
        self.write_journal()
        self.tk_start()
        self.assertEqual(self.calls()[0]['args'], self.tk_args(NEW_APP, '--offer-electron'))
        self.assertEqual(activation.read_journal(self.layout), journal(**self.CONFIRMED))

    def test_the_wrapper_writes_what_activation_confirm_core_writes(self):
        variants = {'all together': {}, 'python alone': {'to_shell': OLD_SHELL}, 'app alone': {'python': 'same'},
                    'app alone, shell the same': {'python': 'same', 'to_shell': OLD_SHELL},
                    'shell alone': {'from_app': NEW_APP, 'python': 'same'},
                    'a first shell': {'from_shell': '', 'from_app': NEW_APP, 'python': 'same', 'from_ui': 'tk'},
                    'app and a first shell': {'from_shell': ''}}
        for name, change in variants.items():
            with self.subTest(name):
                self.fresh(name.replace(' ', '_').replace(',', ''))
                self.installed(python=change.get('python', 'python.old-7'), ui='tk')
                self.write_journal(**change)
                twin = self.top / ('twin-' + name.replace(' ', '_').replace(',', ''))
                shutil.copytree(self.root, twin)
                twin_layout = Layout(root=twin, app=twin / 'app' / OLD_APP)
                activation.confirm_core(twin_layout, NONCE)
                self.run_wrapper()
                self.assertEqual(snapshot(self.root), snapshot(twin))

    def test_a_confirmed_app_is_not_reverted_when_the_shell_fails_later(self):
        self.installed(ui='tk', new_mode='exit 1', old_mode='ok 0 0')
        self.write_journal()
        self.tk_start()
        self.put('data/launcher-ui.json', json.dumps({'ui': 'auto'}))
        (self.root / 'data' / 'logs' / 'launcher.log').unlink()
        result = self.run_wrapper('--continue-update', OLD_APP)
        self.assertEqual(result.returncode, 0, result.stderr)
        first, second = self.calls()
        self.assertEqual((first['shell'], second['shell']), (NEW_SHELL, OLD_SHELL))
        self.assertEqual(second['args'], [str(self.root / 'app' / NEW_APP / 'electron'), '--rolled-back', NEW_APP])
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('app/previous.txt'), f'{OLD_APP}\n')
        self.assertEqual(self.read('python/id'), 'new')
        self.assertTrue((self.root / 'python.old-7').is_dir())
        self.assertFalse((self.root / 'python.failed').exists())
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertIsNone(self.read('shell/previous.txt'))
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertTrue(self.log_has(rf'wrapper: rolled back reason=exit:1 app={NEW_APP}<-{NEW_APP}:kept python=kept '
                                     rf'shell={OLD_SHELL}<-{NEW_SHELL}:restored failed={NEW_SHELL}$'))
        self.assertFalse(self.log_has('confirmed by Tk'))

    def test_a_timeout_after_the_tk_confirmation_reverts_only_the_shell_too(self):
        self.installed(ui='tk', new_mode='hang')
        self.write_journal()
        self.tk_start()
        self.put('data/launcher-ui.json', json.dumps({'ui': 'auto'}))
        self.run_wrapper(NX2SARIA_CONFIRM_MS='800')
        self.assertTrue(self.log_has('wrapper: rolled back reason=timeout '))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('python/id'), 'new')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')

    def test_without_the_confirmation_the_same_failure_reverts_everything(self):
        self.installed(ui='auto', new_mode='exit 1')
        self.write_journal()
        self.run_wrapper()
        self.assertEqual(self.read('app/current.txt'), f'{OLD_APP}\n')
        self.assertEqual(self.read('python/id'), 'old')

    def test_a_confirmed_shell_that_comes_up_commits_the_journal(self):
        self.installed(ui='tk')
        self.write_journal()
        self.tk_start()
        self.put('data/launcher-ui.json', json.dumps({'ui': 'auto'}))
        self.assertEqual(self.run_wrapper().returncode, 0)
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} confirmed in \d+ ms '))
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')

    def test_a_tk_start_that_fails_quickly_confirms_nothing(self):
        self.installed(ui='tk')
        self.put('app/previous.txt', f'{NEW_APP}\n')
        self.write_journal()
        before = (self.root / 'data' / 'update-trial.txt').read_bytes()
        self.tk_start(FAKE_PYTHON_EXIT='86')
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), before)
        self.assertFalse(self.log_has('confirmed by Tk'))

    def test_a_tk_session_that_ends_badly_after_the_quick_window_still_confirms(self):
        self.installed(ui='tk')
        self.write_journal()
        self.tk_start(FAKE_PYTHON_EXIT='3', FAKE_PYTHON_SLEEP='6.5')
        self.assertEqual(activation.read_journal(self.layout), journal(**self.CONFIRMED))

    def test_with_the_lock_held_nothing_is_confirmed(self):
        self.installed(ui='tk')
        self.write_journal()
        before = (self.root / 'data' / 'update-trial.txt').read_bytes()
        self.hold_lock()
        self.tk_start()
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), before)
        self.assertFalse(self.log_has('confirmed by Tk'))

    def test_with_the_lock_held_a_later_electron_failure_reverts_nothing_of_a_confirmed_journal(self):
        self.installed(new_mode='lock 8 1')
        self.write_journal(**self.CONFIRMED)
        before = (self.root / 'data' / 'update-trial.txt').read_bytes()
        self.run_wrapper()
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), before)
        self.assertEqual(self.read('shell/current.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('shell/failed.txt'))
        self.assertTrue(self.log_has('wrapper: revert skipped, lock held'))

    def test_a_trial_that_changes_only_the_shell_is_not_touched_by_a_tk_start(self):
        self.installed(python='same', ui='tk')
        self.write_journal(from_app=NEW_APP, python='same', from_shell='')
        before = (self.root / 'data' / 'update-trial.txt').read_bytes()
        self.tk_start()
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), before)
        self.assertFalse(self.log_has('confirmed by Tk'))

    def test_an_app_only_trial_is_finished_by_the_tk_start(self):
        self.installed(python='same', ui='tk')
        self.write_journal(python='same', to_shell=OLD_SHELL)
        self.tk_start()
        self.assertIsNone(activation.read_journal(self.layout))
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} confirmed by Tk, nothing pending '
                                     rf'app={OLD_APP}->{NEW_APP} python=same$'))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')

    @unittest.skipIf(os.geteuid() == 0, 'root ignores folder permissions')
    def test_a_runtime_still_waiting_is_not_confirmed(self):
        self.installed(python='next', ui='tk')
        self.write_journal(python='next')
        self.put('data/logs/launcher.log')
        self.put('data/launcher.lock')
        self.root.chmod(0o555)
        self.addCleanup(self.root.chmod, 0o755)
        self.tk_start()
        before = (self.root / 'data' / 'update-trial.txt').read_bytes()
        self.assertTrue(self.log_has('wrapper: swap runtime failed: python could not move'))
        self.tk_start()
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), before)
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} not confirmed by Tk: python.next is waiting$'))

    def test_a_journal_that_changed_during_the_tk_start_is_not_confirmed(self):
        self.installed(ui='tk')
        self.write_journal()
        self.put('python/bin/python3', FAKE_PYTHON.replace('sleep "${FAKE_PYTHON_SLEEP:-0}"',
                                                           'printf "x" >> "$FAKE_ROOT/data/update-trial.txt"'), 0o755)
        self.tk_start(FAKE_ROOT=str(self.root))
        self.assertTrue(self.log_has(rf'wrapper: trial {NONCE} not confirmed by Tk: the journal changed during the start$'))
        self.assertTrue((self.root / 'data' / 'update-trial.txt').read_bytes().endswith(b'x'))

    def test_the_old_tk_rollback_does_not_confirm(self):
        self.installed(ui='tk')
        self.put('python.old/bin/python3', FAKE_PYTHON, 0o755)
        self.put('python.old/id', 'older')
        self.write_journal()
        self.tk_start(FAKE_PYTHON_EXIT='86')
        self.assertFalse(self.log_has('confirmed by Tk'))


class TkConfirmsUnderBashTest(TkConfirmsTest):
    SHELL = 'bash'


class AfterAnInstallerRepairTest(Base):
    def repair(self):
        bundle = self.top / 'bundle'
        kit, py = bundle / 'usr' / 'kit', bundle / 'usr' / 'python'
        (kit / 'launcher').mkdir(parents=True)
        (kit / 'launcher' / 'start.pyw').write_text('')
        (kit / 'VERSION').write_text(f'{NEW_APP}\n')
        (py / 'bin').mkdir(parents=True)
        (py / 'bin' / 'python3').write_text(FAKE_PYTHON)
        (py / 'bin' / 'python3').chmod(0o755)
        (py / 'id').write_text('repaired')
        (bundle / 'nx2saria.png').write_bytes(b'icon')
        share = self.top / 'share'
        with mock.patch.dict(os.environ, {'XDG_DATA_HOME': str(share), 'XDG_CONFIG_HOME': str(self.top / 'config')}), \
             mock.patch.object(appimage_install.shutil, 'which', return_value=None):
            appimage_install._install(bundle, self.root)

    def test_a_cut_apply_is_not_undone_over_the_repaired_install(self):
        self.installed(python='next')
        self.write_journal(state='applying', python='next')
        self.assertTrue((self.root / 'python.next').is_dir())
        self.repair()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        call, = self.calls()
        self.assertEqual((call['who'], call['id']), ('python', 'repaired'))
        self.assertEqual(call['args'], self.tk_args(NEW_APP))
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertFalse((self.root / 'python.next').exists())
        self.assertFalse(self.log_has('swap runtime') or self.log_has('rolled back'), self.log())
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')

    def test_a_shell_that_fails_after_a_repair_goes_back_alone(self):
        self.installed(python='python.old-7', new_mode='exit 1', ui='auto')
        self.write_journal()
        self.repair()
        self.put(f'app/{NEW_APP}/electron/shell-accepts.txt', '1\n')
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(c['who'], c['shell']) for c in self.calls()], [('electron', NEW_SHELL), ('electron', OLD_SHELL)])
        self.assertEqual(self.calls()[1]['args'], [str(self.root / 'app' / NEW_APP / 'electron'), '--rolled-back', NEW_APP])
        self.assertEqual(self.read('app/current.txt'), f'{NEW_APP}\n')
        self.assertEqual(self.read('shell/current.txt'), f'{OLD_SHELL}\n')
        self.assertEqual(self.read('shell/failed.txt'), f'{NEW_SHELL}\n')
        self.assertIsNone(self.read('data/update-trial.txt'))
        self.assertEqual(self.read('python/id'), 'repaired')
        self.assertTrue(self.log_has(rf'wrapper: rolled back reason=exit:1 app={NEW_APP}<-{NEW_APP}:kept python=kept '
                                     rf'shell={OLD_SHELL}<-{NEW_SHELL}:restored failed={NEW_SHELL}$'), self.log())


class AfterAnInstallerRepairUnderBashTest(AfterAnInstallerRepairTest):
    SHELL = 'bash'


if __name__ == '__main__':
    unittest.main()
