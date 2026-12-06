import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import electron_pin  # noqa: E402
import linux_runtime  # noqa: E402
import make_launcher  # noqa: E402
import make_shell  # noqa: E402
import package_launcher_linux  # noqa: E402
import release_files  # noqa: E402
from make_shell_test import fixture_pin, source_zip  # noqa: E402

HEAD = make_shell.head_build() or 'unknown'
STUB = b'MZ the launcher program'


def interface(folder, build=HEAD, drop=(), add=()):
    folder.mkdir(parents=True)
    for name in make_shell.dist_names():
        if name not in drop:
            (folder / name).write_bytes(f'{build}\n'.encode() if name == 'build-id.txt' else f'built {name}'.encode())
    for name in add:
        (folder / name).write_bytes(b'x')
    return folder


def members(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.dist = interface(self.dir / 'dist')

    def shell(self, platform):
        src = source_zip(self.dir / f'src-{platform}.zip', platform)
        patch = mock.patch.dict(electron_pin.PINS, {platform: fixture_pin(platform, src)})
        patch.start()
        self.addCleanup(patch.stop)
        return make_shell.build(src, platform, self.dir / 'shell')

    def added(self, before, after, extra):
        self.assertEqual(sorted(set(after) - set(before)), sorted(extra))
        self.assertEqual(set(before) - set(after), set())
        self.assertEqual({n: after[n] for n in before}, before)
        for name in make_shell.dist_names():
            self.assertEqual(after[f'electron/{name}'], (self.dist / name).read_bytes())
        self.assertEqual(after['electron/shell-accepts.txt'], f'{electron_pin.INTERFACE}\n'.encode())


ELECTRON_NAMES = [f'electron/{n}' for n in (*make_shell.dist_names(), 'shell-accepts.txt')]


class Interface(Fixture):
    def test_the_files_are_what_the_build_of_the_sources_writes(self):
        names = make_shell.dist_names()
        for need in ('main.js', 'preload.js', 'renderer.js', 'index.html', 'style.css', 'build-id.txt'):
            self.assertIn(need, names)
        scripts = re.findall(r'<script src="([^"]+)"', (ROOT / 'launcher-electron' / 'src' / 'index.html').read_text(encoding='utf-8'))
        self.assertLessEqual(set(scripts), set(names))
        self.assertEqual(make_shell.dist_problems(self.dist), [])

    def test_a_missing_stale_or_other_build_is_refused(self):
        cases = (('no compiled Electron interface', self.dir / 'nowhere'),
                 ('no main.js', interface(self.dir / 'a', drop=('main.js',))),
                 ('left.js is not a file', interface(self.dir / 'b', add=('left.js',))),
                 ("built from '0000000x'", interface(self.dir / 'c', build='0000000x')))
        for why, folder in cases:
            with self.subTest(why=why):
                self.assertRegex('\n'.join(make_shell.dist_problems(folder)), why)

    def test_the_stub_version_is_the_revision_of_the_source(self):
        source = (ROOT / 'launcher' / 'native' / 'nx2saria.c').read_text(encoding='utf-8')
        revision = int(re.search(r'#define STUB_REVISION (\d+)', source).group(1))
        self.assertEqual(make_shell.stub_revision(), revision)
        stub = self.dir / 'stub.exe'
        stub.write_bytes(STUB)
        self.assertEqual(make_shell.stub_files(stub), [('stub/NX2Saria.exe', STUB),
                                                       ('stub/stub-version.txt', f'{revision}\n'.encode())])

    def test_the_interface_follows_the_release_checks(self):
        app = self.dir / 'app.zip'
        with zipfile.ZipFile(app, 'w') as z:
            for name, data in make_shell.app_files(self.dist):
                z.writestr(name, data)
        release_files.check_app_files('manifest', app, 'linux')
        self.assertEqual(release_files.shell_accepts(app), {electron_pin.INTERFACE})


class Linux(Fixture):
    def package(self, out, *args):
        python = self.dir / 'python'
        if not python.exists():
            (python / 'bin').mkdir(parents=True)
            (python / 'bin' / 'python3').write_bytes(b'python')
            (self.dir / 'kit' / 'bin').mkdir(parents=True)
            (self.dir / 'kit' / 'bin' / 'nx2navi_xlate').write_bytes(b'translator')
            (self.dir / 'x.AppImage').write_bytes(b'appimage')
        argv = ['package_launcher_linux.py', '--python', str(python), '--version', '9.9.9', '--out', str(self.dir / out),
                '--appimage', str(self.dir / 'x.AppImage'), '--kit', str(self.dir / 'kit'), *map(str, args)]
        with mock.patch.object(sys, 'argv', argv), \
                mock.patch.object(linux_runtime, 'runtime_id', return_value='linux-x86_64-py3.14.9-1'):
            package_launcher_linux.main()
        manifest = json.loads((self.dir / out / 'NX2Saria-update-linux.json').read_text(encoding='utf-8'))
        return manifest, members(self.dir / out / manifest['app']['name'])

    def test_without_the_shell_the_package_is_as_before_and_with_it_the_app_carries_the_interface(self):
        off, before = self.package('off')
        self.assertNotIn('shell', off)
        self.assertEqual([n for n in before if n.startswith(('electron/', 'stub/', 'launcher-electron/'))], [])
        on, after = self.package('on', '--shell', self.shell('linux'), '--electron-dist', self.dist)
        self.added(before, after, ELECTRON_NAMES)
        self.assertEqual(on['shell']['interface'], electron_pin.INTERFACE)
        for need in ('launcher/worker.py', 'launcher/__init__.py', 'tools/make_game.py', 'VERSION'):
            self.assertIn(need, after)
        release_files.check_app_files('manifest', self.dir / 'on' / on['app']['name'], 'linux')

    def test_an_unbuilt_interface_stops_the_package_before_it_writes(self):
        with self.assertRaisesRegex(SystemExit, 'the Electron interface is refused'):
            self.package('bad', '--shell', self.shell('linux'), '--electron-dist', self.dir / 'nowhere')
        self.assertFalse((self.dir / 'bad').exists())
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            self.package('bad', '--electron-dist', self.dist)
        self.assertIn('--electron-dist goes with --shell', err.getvalue())


class Windows(Fixture):
    def release(self, out, *args):
        def build_app(app, ver, *rest):
            for name, data in (('launcher/worker.py', b'worker'), ('VERSION', f'{ver}\n'.encode())):
                (app / name).parent.mkdir(parents=True, exist_ok=True)
                (app / name).write_bytes(data)

        def build_python(py):
            py.mkdir(parents=True)
            (py / 'runtime-id.txt').write_bytes(b'py\n')

        def build_native(work, cc, windres):
            work.mkdir(parents=True)
            (work / 'NX2Saria.exe').write_bytes(STUB)
            (work / 'setup-stub.exe').write_bytes(b'MZ setup')
            return work / 'NX2Saria.exe', work / 'setup-stub.exe'

        lock = self.dir / 'lock.json'
        lock.write_text(json.dumps({'packages': []}), encoding='utf-8')
        argv = ['make_launcher.py', '--xlate', str(self.dir), '--no-dlss', '--no-prompt-art', '--lock', str(lock),
                '--out', str(self.dir / out), '--version', '9.9.9', *map(str, args)]
        stand_ins = {'check_xlate': mock.Mock(), 'build_app': build_app, 'build_python': build_python,
                     'place_libarchive': mock.Mock(), 'python_texts': mock.Mock(),
                     'native_compiler': mock.Mock(return_value=([], [])), 'check_fast_clang': mock.Mock(),
                     'build_runtime_lib': mock.Mock(), 'build_native': build_native,
                     'runtime_id': mock.Mock(return_value='py3.14.9-1'), 'say': mock.Mock()}
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(sys, 'version_info', (3, 14, 0)), \
                mock.patch.multiple(make_launcher, **stand_ins):
            make_launcher.main()
        manifest = json.loads((self.dir / out / 'NX2Saria-update.json').read_text(encoding='utf-8'))
        return manifest, members(self.dir / out / manifest['app']['name'])

    def test_without_the_shell_the_release_is_as_before_and_with_it_the_app_carries_interface_and_stub(self):
        off, before = self.release('off')
        self.assertNotIn('shell', off)
        self.assertEqual(sorted(before), ['VERSION', 'launcher/worker.py'])
        on, after = self.release('on', '--shell', self.shell('win32'), '--electron-dist', self.dist)
        self.added(before, after, [*ELECTRON_NAMES, 'stub/NX2Saria.exe', 'stub/stub-version.txt'])
        self.assertEqual(after['stub/NX2Saria.exe'], STUB)
        self.assertEqual(after['stub/stub-version.txt'], f'{make_shell.stub_revision()}\n'.encode())
        self.assertEqual(on['shell']['interface'], electron_pin.INTERFACE)
        release_files.check_app_files('manifest', self.dir / 'on' / on['app']['name'], 'win32')

    def test_an_unbuilt_interface_stops_the_release_before_it_deletes_anything(self):
        kept = self.dir / 'kept'
        kept.mkdir()
        (kept / 'file').write_bytes(b'x')
        with self.assertRaisesRegex(SystemExit, 'the Electron interface is refused'):
            self.release('kept', '--shell', self.shell('win32'), '--electron-dist', self.dir / 'nowhere')
        with self.assertRaisesRegex(SystemExit, '--electron-dist goes with --shell'):
            self.release('kept', '--electron-dist', self.dist)
        self.assertEqual([p.name for p in kept.iterdir()], ['file'])

    def test_the_launcher_package_is_in_the_app(self):
        source = (ROOT / 'tools' / 'make_launcher.py').read_text(encoding='utf-8')
        self.assertIn("copy_tree(ROOT / 'launcher', app / 'launcher')", source)
        self.assertNotIn('worker.py', make_launcher.SKIP_DIRS)
        self.assertIn('launcher', package_launcher_linux.APP_DIRS)


class Workflows(unittest.TestCase):
    def test_both_build_the_interface_only_with_the_switch_and_with_the_pinned_node(self):
        for name in ('windows-release.yml', 'linux-appimage.yml'):
            with self.subTest(workflow=name):
                text = (ROOT / '.github' / 'workflows' / name).read_text(encoding='utf-8')
                steps = re.split(r'^      - ', text, flags=re.M)
                node = [s for s in steps if s.startswith('uses: actions/setup-node@')]
                build = [s for s in steps if s.startswith('name: Electron interface')]
                self.assertEqual((len(node), len(build)), (1, 1))
                for step in node + build:
                    self.assertIn("if: steps.switch.outputs.shell == 'true'", step)
                self.assertRegex(node[0], r'setup-node@[0-9a-f]{40} # v\d')
                self.assertIn(f"node-version: '{electron_pin.NODE}'", node[0])
                self.assertIn('npm ci --ignore-scripts', build[0])
                self.assertIn('npm run build', build[0])
                packager = 'tools/make_launcher.py' if name.startswith('windows') else 'tools/package_launcher_linux.py'
                self.assertLess(text.index('npm run build'), text.rindex(packager))


if __name__ == '__main__':
    unittest.main()
