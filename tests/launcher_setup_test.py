import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import electron_pin  # noqa: E402
import make_launcher  # noqa: E402
import make_shell  # noqa: E402
from launcher import activation, locks  # noqa: E402
from launcher.paths import Layout  # noqa: E402
from make_shell_test import fixture_pin, source_zip  # noqa: E402

VERSION = '1.2.0'
OLDER = '1.1.0'
OTHER = 'fedcba9876543210'
FIRST = '0123456789abcdef'
NONCE = 'a' * 32
GOLDEN = ROOT / 'tests' / 'fixtures' / 'stub_journals' / 'first_shell.txt'
ELECTRON = 'NX2Saria-Electron.exe'
BUILT = {}


def toolchain():
    if os.name == 'nt':
        if not os.environ.get('NX2SARIA_SETUP_TEST_REGISTRY'):
            return None
        for name in (os.environ.get('CC'), 'gcc', 'x86_64-w64-mingw32-gcc'):
            if name and shutil.which(name):
                return shutil.which(name), []
        return None
    cc, wine = shutil.which('x86_64-w64-mingw32-gcc'), shutil.which('wine')
    return (cc, [wine]) if cc and wine else None


def zlib_flags():
    prefix = os.environ.get('NX2SARIA_MINGW_ZLIB')
    return [f'-I{Path(prefix) / "include"}', f'-L{Path(prefix) / "lib"}'] if prefix else []


def setUpModule():
    found = toolchain()
    if not found:
        raise unittest.SkipTest('needs x86_64-w64-mingw32-gcc and wine, or on Windows a C compiler with '
                                'NX2SARIA_SETUP_TEST_REGISTRY=1 (Setup writes the Apps entry of the account)')
    cc, runner = found
    build = tempfile.TemporaryDirectory(prefix='nx2saria-setup-')
    unittest.addModuleCleanup(build.cleanup)
    stub = Path(build.name) / 'setup-stub.exe'
    done = subprocess.run([cc, '-municode', '-mwindows', '-O2', '-Wall', '-static', *zlib_flags(),
                           str(ROOT / 'launcher' / 'native' / 'setup.c'), '-o', str(stub), '-l:libz.a', '-lbcrypt',
                           '-lshell32', '-lole32', '-luuid', '-ladvapi32'], capture_output=True, text=True)
    if done.returncode and ('zlib.h' in done.stderr or 'libz.a' in done.stderr):
        raise unittest.SkipTest('needs the mingw zlib headers and libz.a (NX2SARIA_MINGW_ZLIB=<prefix>)')
    if done.returncode or done.stderr:
        raise AssertionError(done.stderr)
    env = dict(os.environ)
    env.pop('NX2SARIA_SETUP_FREE_BYTES', None)
    if runner:
        prefix = Path(env.get('WINEPREFIX') or ROOT / 'build' / 'test' / 'wine-setup')
        prefix.mkdir(parents=True, exist_ok=True)
        env.update(WINEPREFIX=str(prefix), WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml=')
        subprocess.run([runner[0], 'cmd', '/c', 'exit'], env=env, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=600)
    started = Path(build.name) / 'NX2Saria.exe'
    fake = Path(build.name) / 'fake.exe'
    flags = ['-municode', '-mwindows', '-O2', '-Wall', '-static']
    subprocess.run([cc, *flags, str(ROOT / 'launcher' / 'native' / 'nx2saria.c'), '-o', str(started), '-lshell32',
                    '-lole32', '-luuid'], check=True)
    subprocess.run([cc, *flags, str(ROOT / 'tests' / 'fixtures' / 'stub_fake_ui.c'), '-o', str(fake), '-lshell32'],
                   check=True)
    BUILT.update(stub=stub, started=started, fake=fake, runner=runner, env=env)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.root = self.dir / 'installed'
        self.layout = Layout(root=self.root, app=self.root / 'app' / VERSION)
        self.folder = self.dir / 'NX2Saria'
        for rel, text in (('NX2Saria.exe', 'new stub'), ('app/current.txt', f'{VERSION}\n'),
                          (f'app/{VERSION}/launcher/start.pyw', ''), ('python/pythonw.exe', 'new python')):
            self.put(self.folder, rel, text)
        source = source_zip(self.dir / 'electron.zip', 'win32', add={'big.bin': (0o644, os.urandom(300000))})
        pins = mock.patch.dict(electron_pin.PINS, {'win32': fixture_pin('win32', source)})
        pins.start()
        self.addCleanup(pins.stop)
        self.shell = make_shell.build(source, 'win32', self.dir / 'shell-out')
        self.entry = make_shell.manifest_entry(self.shell)
        self.id = self.entry['id']

    def put(self, base, rel, text=''):
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        return path

    def setup_exe(self, switch=True, damage=False):
        with mock.patch.object(electron_pin, 'IN_RELEASE', switch), mock.patch.object(sys, 'stdout', io.StringIO()):
            payload = make_launcher.build_payload(self.folder, self.dir / 'payload.zip', self.shell)
        if damage:
            data = bytearray(payload.read_bytes())
            at = data.index(self.shell.read_bytes())
            data[at + self.entry['size'] // 2] ^= 1
            payload.write_bytes(bytes(data))
        return make_launcher.make_setup(BUILT['stub'], payload, self.dir / 'Setup.exe', VERSION)

    def run_setup(self, exe, **environment):
        dest = str(self.root)
        if BUILT['runner']:
            dest = 'Z:' + dest.replace('/', '\\')
        done = subprocess.run([*BUILT['runner'], str(exe), '--quiet', '--no-launch', '--no-shortcuts', '--dest', dest],
                              env=dict(BUILT['env'], **environment), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=180)
        return done.returncode

    def snapshot(self, *folders):
        found = {}
        for folder in folders:
            base = self.root / folder
            for path in ([base] if base.is_file() else sorted(base.rglob('*'))):
                if path.is_file():
                    found[path.relative_to(self.root).as_posix()] = (path.read_bytes(), path.stat().st_mtime_ns)
        return found

    def log(self):
        lines = (self.root / 'data' / 'logs' / 'launcher.log').read_text(encoding='utf-8').splitlines()
        for line in lines:
            self.assertRegex(line, r'^\d\d:\d\d:\d\d setup: ')
        return [line[len('00:00:00 setup: '):] for line in lines]

    def shell_files(self):
        with zipfile.ZipFile(self.shell) as z:
            return {name: z.read(name) for name in z.namelist()}


class FreshInstall(Base):
    def test_the_shell_is_unpacked_verified_and_selected(self):
        self.put(self.root, f'shell/{self.id}.part/left-over', 'cut earlier')
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        files = self.shell_files()
        installed = self.root / 'shell' / self.id
        self.assertEqual({p.relative_to(installed).as_posix(): p.read_bytes()
                          for p in installed.rglob('*') if p.is_file()}, files)
        self.assertEqual(sorted(p.name for p in (self.root / 'shell').iterdir()), sorted([self.id, 'current.txt']))
        self.assertEqual((self.root / 'shell' / 'current.txt').read_bytes(), f'{self.id}\n'.encode())
        self.assertEqual(activation.current_shell(self.layout), self.id)
        written = (self.root / 'data' / 'launcher-ui.json').read_bytes()
        activation.write_ui(self.layout, 'auto')
        self.assertEqual(written, (self.root / 'data' / 'launcher-ui.json').read_bytes())
        self.assertFalse((self.root / 'shell-seed').exists())
        self.assertEqual((self.root / 'NX2Saria.exe').read_text(), 'new stub')
        choice = activation.select_ui((), 'auto', self.id, electron_pin.INTERFACE, (electron_pin.INTERFACE,), ())
        self.assertEqual(choice.ui, 'electron')
        journal_line, first, last = self.log()
        size = sum(map(len, files.values()))
        self.assertRegex(journal_line, r'^shell trial journal written nonce=[0-9a-f]{32}$')
        self.assertRegex(first, rf'^shell {self.id} installed: sha256 ok, {len(files)} files, {size} B in \d+ ms; '
                                'launcher-ui.json ui=auto$')
        self.assertRegex(last, rf'^version={VERSION} over=fresh result=ok files={len(files) + 4} bytes=\d+ ms=\d+ '
                               rf'shell_seed={self.id} shell=installed$')

    def test_the_first_start_of_the_shell_is_a_trial(self):
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        data = (self.root / 'data' / 'update-trial.txt').read_bytes()
        journal = activation.parse_journal(data)
        self.assertEqual(activation.format_journal(journal), data)
        self.assertEqual((journal.state, journal.from_app, journal.to_app, journal.from_shell, journal.to_shell,
                          journal.python, journal.from_ui, journal.stub, journal.extra),
                         ('applied', VERSION, VERSION, '', self.id, 'same', 'tk', '', ()))
        self.assertFalse(activation.stub_only(journal))
        self.assertFalse(activation.core_pending(journal))
        self.assertTrue(activation.tk_shell_trial(journal))
        self.assertEqual(activation.read_journal(self.layout), journal)
        golden = GOLDEN.read_bytes().replace(b'0.30.0', VERSION.encode()).replace(b'fedcba9876543210', self.id.encode())
        self.assertEqual(data, golden.replace(b'a' * 32, journal.nonce.encode()))
        self.assertEqual(self.log()[0], f'shell trial journal written nonce={journal.nonce}')
        self.assertEqual(list((self.root / 'data' / 'ready').glob('*')) if (self.root / 'data' / 'ready').exists()
                         else [], [])

    def test_every_fresh_install_gets_its_own_nonce(self):
        seen = set()
        for number in range(2):
            self.root = self.dir / f'installed-{number}'
            self.layout = Layout(root=self.root, app=self.root / 'app' / VERSION)
            self.assertEqual(self.run_setup(self.setup_exe()), 0)
            seen.add(activation.read_journal(self.layout).nonce)
        self.assertEqual(len(seen), 2)

    def test_a_damaged_shell_installs_nothing(self):
        self.assertEqual(self.run_setup(self.setup_exe(damage=True)), 2)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['data'])
        self.assertFalse((self.root / 'data' / 'launcher-ui.json').exists())
        self.assertIn(f'shell {self.id} not installed: size or sha256 differ from the setup\'s entry', self.log()[0])
        self.assertRegex(self.log()[-1], r'over=fresh result=failed files=0 .* shell=failed$')

    def test_too_little_free_space_stops_before_anything_is_written(self):
        self.assertEqual(self.run_setup(self.setup_exe(), NX2SARIA_SETUP_FREE_BYTES='1000'), 2)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['data'])
        self.assertRegex(self.log()[0], r'^not enough free space: need \d{6,} B, free 1000 B$')

    def test_without_a_shell_in_the_setup_there_is_neither_shell_nor_ui_choice(self):
        self.assertEqual(self.run_setup(self.setup_exe(switch=False)), 0)
        self.assertFalse((self.root / 'shell').exists())
        self.assertFalse((self.root / 'data' / 'launcher-ui.json').exists())
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        line, = self.log()
        self.assertRegex(line, r'over=fresh result=ok files=4 .* shell_seed=none shell=none$')


class OverAnExistingInstall(Base):
    def existing(self, version='1.1.0'):
        self.put(self.root, 'app/current.txt', f'{version}\n')
        self.put(self.root, f'app/{version}/launcher/start.pyw')
        self.put(self.root, 'python/pythonw.exe', 'old python')
        self.put(self.root, 'NX2Saria.exe', 'old stub')

    def state(self):
        self.put(self.root, f'shell/{OTHER}/interface.txt', '1\n')
        self.put(self.root, 'shell/current.txt', f'{OTHER}\n')
        self.put(self.root, 'shell/failed.txt', '0123456789abcdef\n')
        self.put(self.root, 'data/launcher-ui.json', json.dumps({'ui': 'tk'}))
        self.put(self.root, 'data/update-trial.txt', 'state=applied\n')
        self.put(self.root, f'data/ready/{"a" * 32}', 'ready')
        return self.snapshot('shell', 'data/launcher-ui.json', 'data/update-trial.txt', 'data/ready')

    def test_the_shell_the_choice_and_the_journal_stay_as_they_were(self):
        self.existing()
        before = self.state()
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual(self.snapshot('shell', 'data/launcher-ui.json', 'data/update-trial.txt', 'data/ready'), before)
        self.assertEqual((self.root / 'NX2Saria.exe').read_text(), 'new stub')
        self.assertEqual((self.root / 'app' / 'current.txt').read_text(), f'{VERSION}\n')
        settled, line = self.log()
        self.assertEqual(settled, 'settled trial unknown action=kept_invalid')
        self.assertRegex(line, rf'over=existing result=ok .* shell_seed={self.id} shell=kept$')

    def test_an_install_without_a_shell_gets_neither_shell_nor_choice(self):
        self.existing()
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertFalse((self.root / 'shell').exists())
        self.assertFalse((self.root / 'data' / 'launcher-ui.json').exists())

    def test_running_the_setup_twice_repairs_and_keeps_the_shell(self):
        exe = self.setup_exe()
        self.assertEqual(self.run_setup(exe), 0)
        before = self.snapshot('shell', 'data/launcher-ui.json')
        (self.root / 'NX2Saria.exe').unlink()
        self.assertEqual(self.run_setup(exe), 0)
        self.assertEqual(self.snapshot('shell', 'data/launcher-ui.json'), before)
        self.assertTrue((self.root / 'NX2Saria.exe').is_file())
        self.assertRegex(self.log()[-1], r'over=existing result=ok .* shell=kept$')

    def test_a_repair_leaves_the_first_shell_trial_as_it_was(self):
        exe = self.setup_exe()
        self.assertEqual(self.run_setup(exe), 0)
        before = self.snapshot('shell', 'data/launcher-ui.json', 'data/update-trial.txt')
        self.assertIn('data/update-trial.txt', before)
        self.assertEqual(self.run_setup(exe), 0)
        self.assertEqual(self.snapshot('shell', 'data/launcher-ui.json', 'data/update-trial.txt'), before)
        self.assertEqual(sum(line.startswith('shell trial journal written') for line in self.log()), 1)

    def test_a_newer_install_is_not_touched(self):
        self.existing('9.0.0')
        before = self.state()
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual(self.snapshot('shell', 'data/launcher-ui.json', 'data/update-trial.txt', 'data/ready'), before)
        self.assertEqual((self.root / 'NX2Saria.exe').read_text(), 'old stub')
        left, line = self.log()
        self.assertEqual(left, 'trial left as it was')
        self.assertRegex(line, r'over=newer result=ok files=0 bytes=0 .* shell_seed=none shell=none$')


class SettlesTheTrial(Base):
    def existing(self, current_shell=OTHER):
        self.put(self.root, 'app/current.txt', f'{OLDER}\n')
        self.put(self.root, f'app/{OLDER}/launcher/start.pyw')
        self.put(self.root, 'python/pythonw.exe', 'old python')
        self.put(self.root, 'NX2Saria.exe', 'old stub')
        self.put(self.root, 'python.next/pythonw.exe', 'waiting')
        for shell in (FIRST, OTHER):
            self.put(self.root, f'shell/{shell}/interface.txt', '1\n')
        if current_shell:
            self.put(self.root, 'shell/current.txt', f'{current_shell}\n')
        self.put(self.root, 'shell/previous.txt', f'{FIRST}\n')

    def trial(self, **change):
        base = dict(state='applied', from_app='1.0.0', to_app=OLDER, from_shell=OTHER, to_shell=OTHER,
                    python='python.old-3', nonce=NONCE, from_ui='electron')
        return activation.Journal(**{**base, **change})

    def put_trial(self, **change):
        activation.write_journal(self.layout, self.trial(**change))
        return (self.root / 'data' / 'update-trial.txt').read_bytes()

    def pointers(self):
        return {rel: (self.root / rel).read_text(encoding='utf-8') if (self.root / rel).exists() else None
                for rel in ('shell/current.txt', 'shell/previous.txt')}

    def same_files_as_python(self, before, **change):
        twin = self.dir / 'twin'
        shutil.rmtree(twin, ignore_errors=True)
        for rel, text in before.items():
            if text is not None:
                self.put(twin, rel, text)
        for shell in (FIRST, OTHER):
            self.put(twin, f'shell/{shell}/interface.txt', '1\n')
        layout = Layout(root=twin, app=twin / 'app' / VERSION)
        activation.write_journal(layout, self.trial(**change))
        activation.settle_install(layout, VERSION)
        want = twin / 'data' / 'update-trial.txt'
        file = self.root / 'data' / 'update-trial.txt'
        self.assertEqual(file.read_bytes() if file.exists() else None, want.read_bytes() if want.exists() else None)
        self.assertEqual(self.pointers(), {rel: (twin / rel).read_text(encoding='utf-8') if (twin / rel).exists()
                                           else None for rel in before})

    def test_an_app_trial_and_a_python_next_go_with_the_install(self):
        self.existing()
        self.put_trial()
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertFalse((self.root / 'python.next').exists())
        self.assertEqual((self.root / 'shell' / 'current.txt').read_text(), f'{OTHER}\n')
        self.assertEqual((self.root / 'python' / 'pythonw.exe').read_text(), 'new python')
        python_next, settled, summary = self.log()
        self.assertEqual((python_next, settled), ('python.next removed', f'settled trial {NONCE} action=removed'))
        self.assertRegex(summary, r'over=existing result=ok ')

    def test_a_shell_on_trial_becomes_a_trial_of_the_shell_alone(self):
        for number, change in enumerate(({'from_shell': FIRST}, {'from_shell': ''},
                                         {'from_shell': FIRST, 'python': 'python.old', 'stub': 'old'})):
            with self.subTest(change):
                self.root = self.dir / f'installed-{number}'
                self.layout = Layout(root=self.root, app=self.root / 'app' / VERSION)
                self.existing()
                self.put_trial(**change)
                before = self.pointers()
                self.assertEqual(self.run_setup(self.setup_exe()), 0)
                kept = activation.read_journal(self.layout)
                self.assertEqual((kept.state, kept.from_app, kept.to_app, kept.python, kept.stub, kept.nonce,
                                  kept.from_shell, kept.to_shell), ('applied', VERSION, VERSION, 'same', '', NONCE,
                                                                    change['from_shell'], OTHER))
                self.same_files_as_python(before, **change)
                self.assertFalse((self.root / 'python.next').exists())
                self.assertEqual(self.log()[:2], ['python.next removed', f'settled trial {NONCE} action=shell_only'])

    def test_a_shell_trial_that_is_already_the_shell_alone_is_left_as_it_is(self):
        self.existing()
        data = self.put_trial(from_shell=FIRST, from_app=VERSION, to_app=VERSION, python='same')
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), data)
        self.assertEqual(self.log()[:2], ['python.next removed', f'settled trial {NONCE} action=shell_only'])

    def test_a_trial_for_a_shell_that_is_no_longer_current_is_removed(self):
        self.existing(current_shell=FIRST)
        self.put_trial(from_shell='')
        before = self.pointers()
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertEqual((self.root / 'shell' / 'current.txt').read_text(), f'{FIRST}\n')
        self.same_files_as_python(before, from_shell='')
        self.assertEqual(self.log()[1], f'settled trial {NONCE} action=removed')

    def test_a_cut_apply_puts_the_shell_pointers_back(self):
        for number, from_shell in enumerate((FIRST, '')):
            with self.subTest(from_shell):
                self.root = self.dir / f'installed-{number}'
                self.layout = Layout(root=self.root, app=self.root / 'app' / VERSION)
                self.existing()
                self.put_trial(state='applying', python='next', from_shell=from_shell)
                before = self.pointers()
                self.assertEqual(self.run_setup(self.setup_exe()), 0)
                self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
                self.assertEqual((self.root / 'shell' / 'current.txt').exists(), bool(from_shell))
                self.assertFalse((self.root / 'shell' / 'previous.txt').exists())
                self.assertFalse((self.root / 'shell' / 'failed.txt').exists())
                self.same_files_as_python(before, state='applying', python='next', from_shell=from_shell)
                self.assertEqual(self.log()[1], f'settled trial {NONCE} action=restored_shell')

    def test_an_applying_journal_that_moved_no_shell_is_only_removed(self):
        self.existing()
        self.put_trial(state='applying')
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertEqual((self.root / 'shell' / 'previous.txt').read_text(), f'{FIRST}\n')
        self.assertEqual(self.log()[1], f'settled trial {NONCE} action=removed')

    def test_a_journal_that_cannot_be_used_stays_for_the_start_script(self):
        self.existing()
        self.put(self.root, 'data/update-trial.txt', 'state=applied\n')
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), b'state=applied\n')
        self.assertFalse((self.root / 'python.next').exists())
        self.assertEqual(self.log()[:2], ['python.next removed', 'settled trial unknown action=kept_invalid'])

    def test_with_no_trial_and_no_python_next_it_says_nothing(self):
        self.existing()
        shutil.rmtree(self.root / 'python.next')
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        line, = self.log()
        self.assertRegex(line, r'over=existing result=ok ')

    def test_a_newer_install_keeps_its_trial_and_python_next(self):
        self.existing()
        self.put(self.root, 'app/current.txt', '9.0.0\n')
        self.put(self.root, 'app/9.0.0/launcher/start.pyw')
        data = self.put_trial(from_shell=FIRST)
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), data)
        self.assertEqual((self.root / 'python.next' / 'pythonw.exe').read_text(), 'waiting')
        self.assertEqual(self.log()[0], 'trial left as it was')

    def test_a_fresh_install_settles_nothing_and_keeps_its_own_trial(self):
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual(sum(line.startswith(('settled', 'python.next', 'trial left')) for line in self.log()), 0)
        self.assertEqual(activation.read_journal(self.layout).to_shell, self.id)

    def test_a_launcher_that_holds_the_lock_stops_the_setup_before_anything_changes(self):
        self.existing()
        data = self.put_trial(from_shell=FIRST)
        before = self.snapshot('python.next', 'python', 'shell', 'data/update-trial.txt', 'app', 'NX2Saria.exe')
        release = self.hold_lock()
        started = time.monotonic()
        self.assertEqual(self.run_setup(self.setup_exe()), 2)
        self.assertGreaterEqual(time.monotonic() - started, 2.5)
        release()
        self.assertEqual(self.snapshot('python.next', 'python', 'shell', 'data/update-trial.txt', 'app', 'NX2Saria.exe'),
                         before)
        self.assertEqual((self.root / 'data' / 'update-trial.txt').read_bytes(), data)
        lock, left, summary = self.log()
        self.assertEqual((lock, left), ('another launcher holds the lock: nothing installed', 'trial left as it was'))
        self.assertRegex(summary, r'over=existing result=failed files=0 bytes=0 ')

    def hold_lock(self):
        lock = self.root / 'data' / 'launcher.lock'
        lock.parent.mkdir(parents=True, exist_ok=True)
        if not BUILT['runner']:
            held = locks.FileLock(lock, 'the test')
            self.addCleanup(held.release)
            return held.release
        held, stop = self.dir / 'held', self.dir / 'stop'
        holder = subprocess.Popen([*BUILT['runner'], str(BUILT['fake']), '--hold', str(lock), str(held), str(stop)],
                                  env=BUILT['env'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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


class FirstStart(Base):
    def setUp(self):
        super().setUp()
        shutil.copy2(BUILT['started'], self.folder / 'NX2Saria.exe')
        self.put(self.folder, f'app/{VERSION}/electron/shell-accepts.txt', f'{electron_pin.INTERFACE}\n')
        shutil.copy2(BUILT['fake'], self.folder / 'python' / 'pythonw.exe')
        self.fake = BUILT['fake'].read_bytes()

    def shell_with(self, plan):
        source = source_zip(self.dir / 'electron-fake.zip', 'win32', add={'electron.exe': (0o777, self.fake)})
        with mock.patch.dict(electron_pin.PINS, {'win32': fixture_pin('win32', source)}):
            self.shell = make_shell.build(source, 'win32', self.dir / 'shell-fake')
        self.entry = make_shell.manifest_entry(self.shell)
        self.id = self.entry['id']
        self.plan = plan

    def install(self):
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertTrue((self.root / 'shell' / self.id / ELECTRON).is_file())
        (self.root / 'shell' / self.id / 'plan.txt').write_text(self.plan, encoding='utf-8')

    def start(self, *args, confirm_ms=20000):
        env = dict(BUILT['env'], NX2SARIA_CONFIRM_MS=str(confirm_ms))
        for name in ('NX2SARIA_READY_FILE', 'NX2SARIA_ENTRY', 'NX2SARIA_LAUNCHER_ROOT'):
            env.pop(name, None)
        done = subprocess.run([*BUILT['runner'], str(self.root / 'NX2Saria.exe'), *args], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        return done.returncode

    def calls(self):
        path = self.root / 'calls.txt'
        rows = [line.split('\t') for line in path.read_text(encoding='utf-8').splitlines()] if path.is_file() else []
        return [(row[0], row[4:]) for row in rows]

    def stub_log(self):
        lines = (self.root / 'data' / 'logs' / 'launcher.log').read_text(encoding='utf-8').splitlines()
        return [line[len('00:00:00 stub: '):] for line in lines if ' stub: ' in line]

    def said(self, start):
        found = [line for line in self.stub_log() if line.startswith(start)]
        self.assertTrue(found, f'no line starting {start!r} in {self.stub_log()}')
        return found[0]

    def test_a_shell_that_does_not_come_up_ends_on_tk_and_is_not_tried_again(self):
        self.shell_with('exit 3\n')
        self.install()
        nonce = activation.read_journal(self.layout).nonce
        started = time.monotonic()
        self.assertEqual(self.start(), 0)
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual([name for name, _ in self.calls()], [ELECTRON, 'pythonw.exe'])
        self.assertEqual(self.calls()[1][1][1:], ['--rolled-back', VERSION])
        self.assertEqual((self.root / 'shell' / 'failed.txt').read_text(), f'{self.id}\n')
        self.assertFalse((self.root / 'shell' / 'current.txt').exists())
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertEqual((self.root / 'app' / 'current.txt').read_text(), f'{VERSION}\n')
        self.assertEqual(activation.failed_shells(self.layout), (self.id,))
        self.said(f'start ui=electron reason=selected setting=auto app={VERSION} shell={self.id} interface=1 '
                  f'trial={nonce}')
        self.said(f'rolled back reason=exit:3 app {VERSION}<-{VERSION}:kept shell none<-{self.id}:restored python kept '
                  f'failed={self.id} trial={nonce}')
        (self.root / 'calls.txt').unlink()
        self.assertEqual(self.start(), 0)
        self.assertEqual([name for name, _ in self.calls()], ['pythonw.exe'])
        self.assertEqual(self.calls()[0][1][1:], [])
        self.assertIn(f'start ui=tk reason=no_shell setting=auto app={VERSION} shell=none interface=0 trial=none '
                      'lock=free', self.stub_log())

    def test_a_shell_that_comes_up_commits_the_trial(self):
        self.shell_with('marker\n')
        self.install()
        nonce = activation.read_journal(self.layout).nonce
        self.assertEqual(self.start(), 0)
        self.assertEqual([name for name, _ in self.calls()], [ELECTRON])
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertEqual(activation.current_shell(self.layout), self.id)
        self.assertFalse((self.root / 'shell' / 'failed.txt').exists())
        self.assertRegex(self.said(f'trial {nonce} confirmed in '), r' \d+ ms$')
        self.assertEqual(activation.read_health(self.layout), (self.id, 1))


if __name__ == '__main__':
    unittest.main()
