import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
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
from launcher import activation  # noqa: E402
from launcher.paths import Layout  # noqa: E402
from make_shell_test import fixture_pin, source_zip  # noqa: E402

VERSION = '1.2.0'
OTHER = 'fedcba9876543210'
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
    BUILT.update(stub=stub, runner=runner, env=env)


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
        self.assertFalse((self.root / 'data' / 'update-trial.txt').exists())
        self.assertFalse((self.root / 'shell-seed').exists())
        self.assertEqual((self.root / 'NX2Saria.exe').read_text(), 'new stub')
        choice = activation.select_ui((), 'auto', self.id, electron_pin.INTERFACE, (electron_pin.INTERFACE,), ())
        self.assertEqual(choice.ui, 'electron')
        first, last = self.log()
        size = sum(map(len, files.values()))
        self.assertRegex(first, rf'^shell {self.id} installed: sha256 ok, {len(files)} files, {size} B in \d+ ms; '
                                'launcher-ui.json ui=auto$')
        self.assertRegex(last, rf'^version={VERSION} over=fresh result=ok files={len(files) + 4} bytes=\d+ ms=\d+ '
                               rf'shell_seed={self.id} shell=installed$')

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
        line, = self.log()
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

    def test_a_newer_install_is_not_touched(self):
        self.existing('9.0.0')
        before = self.state()
        self.assertEqual(self.run_setup(self.setup_exe()), 0)
        self.assertEqual(self.snapshot('shell', 'data/launcher-ui.json', 'data/update-trial.txt', 'data/ready'), before)
        self.assertEqual((self.root / 'NX2Saria.exe').read_text(), 'old stub')
        line, = self.log()
        self.assertRegex(line, r'over=newer result=ok files=0 bytes=0 .* shell_seed=none shell=none$')


if __name__ == '__main__':
    unittest.main()
