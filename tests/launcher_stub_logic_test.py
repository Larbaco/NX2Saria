# needs: clang
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from launcher import activation  # noqa: E402
from launcher.paths import Layout  # noqa: E402

CASES = json.loads((ROOT / 'tests' / 'activation_selection.json').read_text(encoding='utf-8'))
GOLDEN = ROOT / 'tests' / 'fixtures' / 'stub_journals'
APP = '0.30.0'
SHELL, OTHER = '0123456789abcdef', 'fedcba9876543210'
BASE = {'state': 'applied', 'from_app': '0.30.0', 'to_app': '0.31.0', 'from_shell': SHELL, 'to_shell': OTHER,
        'python': 'python.old-7', 'nonce': 'a' * 32, 'from_ui': 'electron'}
VARIANTS = {
    'applied': {},
    'applying': {'state': 'applying', 'python': 'next'},
    'confirmed_core': {'from_app': '0.31.0', 'python': 'same'},
    'first_shell': {'from_shell': '', 'from_ui': 'tk', 'to_app': '0.30.0', 'python': 'same'},
    'no_shell': {'from_shell': '', 'to_shell': ''},
    'python_old': {'python': 'python.old'},
    'prerelease': {'to_app': '0.31.0-rc.1+build.5', 'from_app': 'v0.30.0'},
    'extra_keys': {'extra': (('added', 'later_1'), ('empty', ''), ('long_key_' + 'k' * 23, 'x' * 64))},
    'stub_old': {'stub': 'old'},
    'stub_only': {'from_app': '0.31.0', 'to_shell': SHELL, 'python': 'same', 'from_ui': 'tk', 'stub': 'old'},
}


def journal(**change):
    return activation.Journal(**{**BASE, **change})


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    msys = Path(r'C:\msys64\ucrt64\bin\clang.exe')
    if os.name == 'nt' and msys.is_file():
        return str(msys)
    for name in ('gcc', 'clang') if os.name == 'nt' else ('clang', 'cc'):
        if shutil.which(name):
            return shutil.which(name)
    return None


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = compiler()
        if not cc:
            raise unittest.SkipTest('no C compiler')
        cls.build = tempfile.TemporaryDirectory(prefix='nx2saria-stub-logic-')
        cls.addClassCleanup(cls.build.cleanup)
        cls.driver = Path(cls.build.name) / ('driver.exe' if os.name == 'nt' else 'driver')
        subprocess.run([cc, '-std=gnu11', '-O1', '-Wall', '-Wno-unused-function', '-I',
                        str(ROOT / 'launcher' / 'native'), str(ROOT / 'tests' / 'fixtures' / 'stub_logic_driver.c'),
                        '-o', str(cls.driver)], check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_driver(self, *args):
        done = subprocess.run([str(self.driver), *map(str, args)], capture_output=True, cwd=self.root, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode('utf-8').replace('\r\n', '\n')

    def c_journals(self, datas):
        names = []
        for number, data in enumerate(datas):
            name = f'j{number}'
            (self.root / name).write_bytes(data)
            names.append(name)
        said = self.run_driver('journal', *names).splitlines()
        self.assertEqual(len(said), len(names))
        return [(self.root / f'{name}.out').read_bytes() if line == 'ok' else None for name, line in zip(names, said)]


def python_reads(data):
    try:
        return activation.format_journal(activation.parse_journal(data))
    except activation.JournalError:
        return None


class JournalParityTest(Base):
    def test_the_golden_files_are_what_activation_writes(self):
        self.assertEqual(sorted(p.name for p in GOLDEN.iterdir()), sorted(f'{n}.txt' for n in VARIANTS))
        layout = Layout(root=self.root, app=self.root / 'app' / APP)
        for name, change in VARIANTS.items():
            activation.write_journal(layout, journal(**change))
            written = activation.trial_file(layout).read_bytes()
            self.assertEqual((GOLDEN / f'{name}.txt').read_bytes(), written, name)

    def test_the_stub_reads_them_and_writes_the_same_bytes(self):
        datas = [(GOLDEN / f'{name}.txt').read_bytes() for name in VARIANTS]
        self.assertEqual(self.c_journals(datas), datas)

    def test_what_activation_refuses_the_stub_refuses(self):
        good = activation.format_journal(journal()).decode()
        bad = [good[:-1], '﻿' + good, good + 'x\n', good + 'state=applied\n', good + 'Key=1\n',
               good + 'a=b c\n', good + 'a="b"\n', good + 'a=$(id)\n', good + 'a=b\\c\n', good + 'a=' + 'x' * 65 + '\n',
               good + '#comment\n', good + 'a=1\na=2\n', good + 'a=\0\n', good.replace('state=applied', 'state=done'),
               good.replace('from_ui=electron\n', ''), good.replace('python=python.old-7', 'python=../x'),
               good.replace('python=python.old-7', 'python=python'), good.replace('python=python.old-7', 'python='),
               good.replace('a' * 32, 'a' * 31), good.replace('from_app=0.30.0', 'from_app=..'),
               good.replace('from_app=0.30.0', 'from_app='), good.replace('from_app=0.30.0', 'from_app=1.'),
               good.replace(f'to_shell={OTHER}', 'to_shell='), good.replace(SHELL, SHELL.upper()), '', '\n',
               good + 'stub=\n', good + 'stub=new\n', good + 'stub=olde\n', good + 'stub=old\nstub=old\n']
        datas = [text.encode('utf-8') for text in bad]
        self.assertEqual([python_reads(d) for d in datas], [None] * len(datas))
        self.assertEqual(self.c_journals(datas), [None] * len(datas))

    def test_both_take_crlf_blank_lines_and_any_order(self):
        lines = activation.format_journal(journal()).decode().splitlines()
        data = ('\r\n'.join(reversed(lines)) + '\r\n\r\n').encode()
        self.assertEqual(self.c_journals([data]), [activation.format_journal(journal())])

    def test_random_damage_is_judged_alike(self):
        rng = random.Random(6)
        pieces = ['=', '\n', '\r', ' ', 'a', 'Z', '0', '.', '-', '_', '+', '/', '"', '\0', 'é', 'v', 'python.old-',
                  'state=applying\n', 'next', 'same', 'stub=old\n', 'stub=', 'old', '']
        good = [activation.format_journal(journal(**change)).decode() for change in VARIANTS.values()]
        datas = []
        for _ in range(1500):
            text = rng.choice(good)
            for _ in range(rng.randint(1, 3)):
                at = rng.randrange(len(text) + 1)
                text = text[:at] + rng.choice(pieces) + text[at + rng.randint(0, 3):]
            datas.append(text.encode('utf-8'))
        want = [python_reads(d) for d in datas]
        got = self.c_journals(datas)
        differ = [(d, w, g) for d, w, g in zip(datas, want, got) if w != g]
        self.assertEqual(differ, [])
        self.assertTrue(any(w is None for w in want) and any(w is not None for w in want))


class ConfirmCoreParityTest(Base):
    def python_confirms(self, change):
        layout = Layout(root=self.root / 'twin', app=self.root / 'twin' / 'app' / APP)
        activation.trial_file(layout).unlink(missing_ok=True)
        activation.write_journal(layout, journal(**change))
        done = activation.confirm_core(layout, BASE['nonce'])
        data = activation.trial_file(layout).read_bytes() if activation.trial_file(layout).exists() else None
        return {'': '0', 'confirmed': '1', 'committed': '2'}[done], data

    def c_confirms(self, change):
        (self.root / 'j').write_bytes(activation.format_journal(journal(**change)))
        said = self.run_driver('confirm', 'j').split()
        return said[0], (self.root / 'j.out').read_bytes()

    def test_the_golden_confirmed_journal_is_what_both_write_from_the_applied_one(self):
        applied = (GOLDEN / 'applied.txt').read_bytes()
        self.assertEqual(self.c_journals([applied]), [applied])
        (self.root / 'j').write_bytes(applied)
        self.assertEqual(self.run_driver('confirm', 'j').split(), ['1'])
        self.assertEqual((self.root / 'j.out').read_bytes(), (GOLDEN / 'confirmed_core.txt').read_bytes())
        self.assertEqual(self.python_confirms({}), ('1', (GOLDEN / 'confirmed_core.txt').read_bytes()))

    def test_both_confirm_alike(self):
        shell_same = {'to_shell': SHELL}
        cases = {'everything': {}, 'python only': {**shell_same}, 'app only': {'python': 'same'},
                 'app only, shell the same': {'python': 'same', **shell_same},
                 'a runtime waiting': {'python': 'next'}, 'a named old runtime': {'python': 'python.old'},
                 'prerelease': {'to_app': '0.31.0-rc.1+build.5', 'from_app': 'v0.30.0'},
                 'shell only': {'from_app': '0.31.0', 'python': 'same'},
                 'a first shell only': {'from_app': '0.31.0', 'python': 'same', 'from_shell': '', 'from_ui': 'tk'},
                 'a first shell and the app': {'from_shell': ''}, 'applying': {'state': 'applying'},
                 'extra keys': {'extra': (('added', 'later_1'), ('empty', ''))},
                 'a stub alone': {'from_app': '0.31.0', 'python': 'same', 'stub': 'old', **shell_same},
                 'a stub under a shell': {'from_app': '0.31.0', 'python': 'same', 'stub': 'old'},
                 'a stub and an app': {'stub': 'old', 'extra': (('added', '1'),)}}
        for name, change in cases.items():
            with self.subTest(name):
                python = self.python_confirms(change)
                code, data = self.c_confirms(change)
                self.assertEqual(code, python[0])
                if python[1] is not None and code == '1':
                    self.assertEqual(data, python[1])
        self.assertEqual({self.python_confirms(c)[0] for c in cases.values()}, {'0', '1', '2'})


class SettleParityTest(Base):
    INSTALLED = '0.31.0'
    ACTIONS = {'narrowed': 'shell_only', 'left': 'shell_only', 'dropped': 'removed'}

    def python_settles(self, change, current):
        root = self.root / 'twin'
        shutil.rmtree(root, ignore_errors=True)
        layout = Layout(root=root, app=root / 'app' / self.INSTALLED)
        for shell in {SHELL, OTHER}:
            (root / 'shell' / shell).mkdir(parents=True)
            (root / 'shell' / shell / 'interface.txt').write_text('1\n')
        (root / 'shell' / 'previous.txt').write_text(f'{SHELL}\n')
        if current:
            (root / 'shell' / 'current.txt').write_text(f'{current}\n')
        activation.write_journal(layout, journal(**change))
        outcome, touched = activation.settle_install(layout, self.INSTALLED)
        action = 'restored_shell' if 'shell' in touched else self.ACTIONS[outcome]
        after = activation.trial_file(layout).read_bytes() if activation.trial_file(layout).exists() else None
        return action, after

    def c_settles(self, change, current, version=None):
        (self.root / 'j').write_bytes(activation.format_journal(journal(**change)))
        said = self.run_driver('settle', 'j', self.INSTALLED if version is None else version, current).split()
        out = (self.root / 'j.out').read_bytes()
        action, write, remove, revert = said[0], *map(int, said[1:])
        return action, None if remove else out, bool(revert)

    def test_the_golden_settled_journal_is_what_both_write_from_the_applied_one(self):
        golden = (GOLDEN / 'confirmed_core.txt').read_bytes()
        for name in ('applied', 'stub_old', 'python_old'):
            with self.subTest(name):
                data = (GOLDEN / f'{name}.txt').read_bytes()
                (self.root / 'j').write_bytes(data)
                self.assertEqual(self.run_driver('settle', 'j', self.INSTALLED, OTHER).split(), ['shell_only', '1', '0', '0'])
                self.assertEqual((self.root / 'j.out').read_bytes(), golden)
                self.assertEqual(self.python_settles(activation.parse_journal(data).__dict__ | {'extra': ()}, OTHER),
                                 ('shell_only', golden))

    def test_both_settle_alike(self):
        seen = set()
        for name, change in VARIANTS.items():
            for current in (SHELL, OTHER, '', 'ffffffffffffffff'):
                with self.subTest(name, current=current):
                    python = self.python_settles(change, current)
                    action, data, revert = self.c_settles(change, current)
                    self.assertEqual((action, data), python)
                    self.assertEqual(revert, action == 'restored_shell')
                    seen.add(action)
        self.assertEqual(seen, {'shell_only', 'restored_shell', 'removed'})

    def test_a_journal_already_narrowed_is_not_written_again(self):
        data = (GOLDEN / 'confirmed_core.txt').read_bytes()
        (self.root / 'j').write_bytes(data)
        self.assertEqual(self.run_driver('settle', 'j', self.INSTALLED, OTHER).split(), ['shell_only', '0', '0', '0'])
        self.assertEqual((self.root / 'j.out').read_bytes(), data)

    def test_a_version_the_journal_cannot_name_leaves_it_as_it_is(self):
        for version in ('', 'x y', '1.', 'v', '9' * 70):
            with self.subTest(version):
                self.assertEqual(self.c_settles({}, OTHER, version)[0], 'kept_invalid')
                said = self.run_driver('settle', 'j', version, OTHER).split()
                self.assertEqual(said, ['kept_invalid', '0', '0', '0'])
                self.assertEqual((self.root / 'j.out').read_bytes(), activation.format_journal(journal()))


class SelectionParityTest(Base):
    def install(self, folder, ui, shell, interface, accepts, failed):
        def put(rel, text):
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode('utf-8'))

        if ui is not None:
            put('data/launcher-ui.json', ui)
        if shell is not None:
            put('shell/current.txt', shell + '\n')
        if interface is not None and shell and activation.SHELL_ID.fullmatch(shell.strip('﻿ \r')):
            put(f'shell/{shell.strip(chr(0xfeff) + " " + chr(13))}/interface.txt', interface)
        if accepts is not None:
            put(f'app/{APP}/electron/shell-accepts.txt', accepts)
        if failed is not None:
            put('shell/failed.txt', failed)

    def both(self, folder, argv):
        got = activation.choose(Layout(root=folder, app=folder / 'app' / APP), argv, APP)
        said = self.run_driver('select', folder, APP, *argv).split()
        return (got.ui, got.reason), (said[0], said[1])

    def test_the_shared_cases(self):
        self.assertGreaterEqual(len(CASES), 34)
        for number, case in enumerate(CASES):
            with self.subTest(case['name']):
                folder = self.root / str(number)
                self.install(folder, json.dumps({'ui': case['ui']}), case['shell'] or None,
                             f'{case["interface"]}\n' if case['shell'] else None,
                             None if case['accepts'] is None else ''.join(f'{i}\n' for i in case['accepts']),
                             ''.join(f'{i}\n' for i in case['failed']))
                python, stub = self.both(folder, case['argv'])
                self.assertEqual(python, (case['want'], case['reason']))
                self.assertEqual(stub, python)

    def test_random_installs_and_command_lines(self):
        rng = random.Random(34)
        uis = [None, '{"ui": "auto"}', '{"ui":"tk"}', '{\n "ui": "ask",\n "x": 1\n}\n', '﻿{"ui": "auto"}',
               '{"ui": "gtk"}', '{"ui": 1}', '{}', '[]', '"tk"', '', 'nonsense', '{"asked": "ui", "ui": "tk"}']
        shells = [None, SHELL, SHELL, SHELL, OTHER, SHELL.upper(), SHELL[:15], '../x', '﻿' + SHELL + '\r']
        interfaces = [None, '1\n', '1\n', '2\r\n', ' 3 \n\n', '0\n', '1 2\n', '', 'one\n', '1234567890\n']
        accepts = [None, '1\n', '1\n2\n3\n', '\n 1 \r\n\n', '', '1\nx\n', '0\n', '2\n', '3']
        failed = [None, '', SHELL + '\n', OTHER + '\n', f'x\n{SHELL}\r\n', SHELL.upper() + '\n']
        words = ['--tk', '--play', '--uninstall', '--uninstall=1', '--from', '--from=D:', '--from=', '--rolled-back',
                 '0.31.0', '--continue-update', '--continue-update=0.30.0', '--offer-electron', '--x', 'C:/dump',
                 '--', '-h', 'rebuild', '--tk=1', '--play-window', 'mods_build', '--play-window=no_game']
        seen = set()
        for number in range(500):
            folder = self.root / str(number)
            folder.mkdir()
            self.install(folder, rng.choice(uis), rng.choice(shells), rng.choice(interfaces), rng.choice(accepts),
                         rng.choice(failed))
            argv = [rng.choice(words) for _ in range(rng.choice((0, 0, 0, 1, 2, 3)))]
            python, stub = self.both(folder, argv)
            self.assertEqual(stub, python, (number, argv))
            seen.add(python[1])
        self.assertEqual(seen, {'flag_tk', 'play', 'argument', 'setting_tk', 'no_shell', 'no_accepts', 'interface',
                                'failed', 'setting_ask', 'selected'})


class StateFilesTest(Base):
    def test_failed_txt_gets_what_activation_writes(self):
        layout = Layout(root=self.root, app=self.root / 'app' / APP)
        path = activation.shell_failed_file(layout)
        path.parent.mkdir(parents=True)
        for before in ('', SHELL + '\n', f'x\n{SHELL}\r\n{SHELL.upper()}\n', OTHER + '\n'):
            path.write_bytes(before.encode())
            added, _, after = self.run_driver('failed', path, OTHER).partition('\n')
            python_added = activation.add_failed_shell(layout, OTHER)
            self.assertEqual(added == '1', python_added, before)
            if python_added:
                self.assertEqual(after, path.read_text(encoding='utf-8'), before)

    def test_the_streak_is_counted_alike(self):
        layout = Layout(root=self.root, app=self.root / 'app' / APP)
        path = activation.health_file(layout)
        path.parent.mkdir(parents=True)
        for shell, confirmed in ((SHELL, True), (SHELL, True), (SHELL, True), (SHELL, True), (OTHER, True),
                                 (OTHER, False), (OTHER, True), (SHELL, False)):
            if not path.exists():
                path.write_bytes(b'')
            valid, _, line = self.run_driver('health', path, shell, int(confirmed)).partition('\n')
            if valid == '0':
                path.unlink()
            activation.record_shell_start(layout, shell, confirmed)
            self.assertEqual(path.read_text(encoding='utf-8'), line)

    def test_the_deadline_setting(self):
        self.assertEqual(self.run_driver('ms').strip(), '45000')
        for text, want in (('1500', 1500), ('3600000', 3600000), ('0', 45000), ('', 45000), ('x', 45000),
                           ('12x', 45000), ('-5', 45000), ('3600001', 45000), ('999999999999', 45000)):
            self.assertEqual(self.run_driver('ms', text).strip(), str(want), text)


if __name__ == '__main__':
    unittest.main()
