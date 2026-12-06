import gzip
import hashlib
import io
import json
import os
import re
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import electron_pin  # noqa: E402
import make_shell  # noqa: E402

FILES = {
    'win32': {'electron.exe': (0o777, b'MZ electron'), 'LICENSE': (0o666, b'MIT licence of Electron'),
              'LICENSES.chromium.html': (0o666, b'<html>Chromium and Node.js notices</html>'),
              'version': (0o666, b'45.4.1'), 'resources.pak': (0o666, b'pak' * 100),
              'resources/default_app.asar': (0o666, b'asar'), 'ffmpeg.dll': (0o666, b'dll')},
    'linux': {'electron': (0o755, b'\x7fELF electron'), 'chrome-sandbox': (0o755, b'\x7fELF sandbox'),
              'LICENSE': (0o644, b'MIT licence of Electron'),
              'LICENSES.chromium.html': (0o644, b'<html>Chromium and Node.js notices</html>'),
              'version': (0o644, b'45.4.1'), 'resources.pak': (0o644, b'pak' * 100),
              'resources/default_app.asar': (0o644, b'asar'), 'libffmpeg.so': (0o755, b'\x7fELF ffmpeg')},
}
LOCALES = ('en-US', 'pt-BR', 'ru', 'zh-CN', 'fr', 'de', 'ja', 'zh-TW')


def source_zip(path, platform, drop=(), add=None, stamp=(1980, 1, 1, 0, 0, 0), reverse=False):
    files = {k: v for k, v in FILES[platform].items() if k not in drop}
    for loc in LOCALES:
        files[f'locales/{loc}.pak'] = (0o644, f'locale {loc}'.encode())
    files.update(add or {})
    names = sorted(files, reverse=reverse)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in names:
            mode, data = files[name]
            info = zipfile.ZipInfo(name, stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | mode) << 16 if mode else 0
            z.writestr(info, data)
    return Path(path)


def fixture_pin(platform, path):
    real = electron_pin.PINS[platform]
    data = Path(path).read_bytes()
    return real._replace(size=len(data), sha256=hashlib.sha256(data).hexdigest())


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def pinned(self, platform, **kwargs):
        src = source_zip(self.dir / f'src-{platform}.zip', platform, **kwargs)
        patch = mock.patch.dict(electron_pin.PINS, {platform: fixture_pin(platform, src)})
        patch.start()
        self.addCleanup(patch.stop)
        return src

    def build(self, platform, out='out', **kwargs):
        src = self.pinned(platform, **kwargs)
        return make_shell.build(src, platform, self.dir / out)


class Packing(Fixture):
    def test_same_input_same_bytes(self):
        for platform in ('win32', 'linux'):
            with self.subTest(platform=platform):
                first = self.build(platform, 'one')
                src = self.dir / f'src-{platform}.zip'
                os.utime(src, (1, 1))
                second = make_shell.build(src, platform, self.dir / 'two')
                self.assertEqual(first.name, second.name)
                self.assertEqual(first.read_bytes(), second.read_bytes())
                self.assertEqual(make_shell.manifest_entry(first), make_shell.manifest_entry(second))

    def test_source_order_and_stamps_do_not_reach_the_shell(self):
        out = []
        for n, (stamp, reverse) in enumerate((((1980, 1, 1, 0, 0, 0), False), ((2026, 7, 4, 13, 45, 2), True))):
            src = source_zip(self.dir / f'src{n}.zip', 'linux', stamp=stamp, reverse=reverse)
            with mock.patch.dict(electron_pin.PINS, {'linux': fixture_pin('linux', src)}):
                dest = make_shell.pack(src, 'linux', self.dir / f'o{n}', 'f' * 64)
            out.append(dest.read_bytes())
        self.assertEqual(out[0], out[1])

    def test_tar_gz_has_no_names_times_or_owners(self):
        data = self.build('linux').read_bytes()
        self.assertEqual(data[:10], b'\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff')
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as tar:
            members = tar.getmembers()
        names = [m.name for m in members]
        self.assertEqual(names, sorted(names, key=lambda n: n.encode('utf-8')))
        for m in members:
            self.assertTrue(m.isreg(), m.name)
            self.assertEqual((m.uid, m.gid, m.uname, m.gname, m.mtime), (0, 0, '', '', make_shell.STAMP_EPOCH), m.name)
            self.assertEqual(m.mode & 0o7000, 0, f'{m.name} must never be setuid, setgid or sticky')
        modes = {m.name: m.mode for m in members}
        self.assertEqual(modes['NX2Saria-Electron'], 0o755)
        self.assertEqual(modes['chrome-sandbox'], 0o755)
        self.assertEqual(modes['libffmpeg.so'], 0o755)
        self.assertEqual(modes['LICENSE'], 0o644)
        self.assertEqual(modes['shell.json'], 0o644)

    def test_zip_has_fixed_stamps_system_and_modes(self):
        dest = self.build('win32')
        with zipfile.ZipFile(dest) as z:
            infos = z.infolist()
        names = [i.filename for i in infos]
        self.assertEqual(names, sorted(names, key=lambda n: n.encode('utf-8')))
        for i in infos:
            self.assertEqual((i.date_time, i.create_system, i.compress_type), (make_shell.STAMP, 3, zipfile.ZIP_DEFLATED))
        modes = {i.filename: (i.external_attr >> 16) & 0o7777 for i in infos}
        self.assertEqual(modes['NX2Saria-Electron.exe'], 0o755)
        self.assertEqual(modes['ffmpeg.dll'], 0o644)
        self.assertEqual(modes['shell.json'], 0o644)

    def test_only_four_locales_and_the_binary_renamed(self):
        for platform, binary in (('win32', 'NX2Saria-Electron.exe'), ('linux', 'NX2Saria-Electron')):
            with self.subTest(platform=platform):
                dest = self.build(platform, f'o-{platform}')
                names = make_shell.member_names(dest)
                self.assertEqual(sorted(n for n in names if n.startswith('locales/')),
                                 [f'locales/{n}.pak' for n in ('en-US', 'pt-BR', 'ru', 'zh-CN')])
                self.assertIn(binary, names)
                self.assertNotIn('electron' + ('.exe' if platform == 'win32' else ''), names)
                for need in ('LICENSE', 'LICENSES.chromium.html', 'version', 'resources/default_app.asar'):
                    self.assertIn(need, names)
                self.assertEqual(make_shell.problems(dest), [])

    def test_resources_app_is_the_launcher_entry(self):
        for platform in ('win32', 'linux'):
            with self.subTest(platform=platform):
                dest = self.build(platform, f'o-{platform}')
                names = make_shell.member_names(dest)
                self.assertEqual([n for n in names if n.startswith('resources/app/')],
                                 ['resources/app/main.js', 'resources/app/package.json'])
                for name in ('main.js', 'package.json'):
                    self.assertEqual(make_shell.read_member(dest, f'resources/app/{name}'),
                                     (ROOT / 'launcher-electron' / 'shell-entry' / name).read_bytes())
                self.assertNotIn(b'\r', make_shell.read_member(dest, 'resources/app/main.js'))
                package = json.loads(make_shell.read_member(dest, 'resources/app/package.json'))
                self.assertEqual(package['main'], 'main.js')

    def test_shell_json_and_interface(self):
        for platform, fmt in (('win32', 'zip'), ('linux', 'tar.gz')):
            with self.subTest(platform=platform):
                dest = self.build(platform, f'o-{platform}')
                src_sha = electron_pin.PINS[platform].sha256
                info = make_shell.read_shell_json(dest)
                self.assertEqual(info, {
                    'arch': 'x64', 'binary': electron_pin.PINS[platform].binary, 'chromium': electron_pin.CHROMIUM,
                    'electron': electron_pin.VERSION, 'format': 1, 'interface': electron_pin.INTERFACE,
                    'locales': ['en-US', 'pt-BR', 'ru', 'zh-CN'], 'node': electron_pin.NODE, 'platform': platform,
                    'revision': electron_pin.REVISION,
                    'source': {'name': electron_pin.PINS[platform].zip_name, 'sha256': src_sha}})
                self.assertEqual(make_shell.read_member(dest, 'interface.txt'), f'{electron_pin.INTERFACE}\n'.encode())
                raw = make_shell.read_member(dest, 'shell.json').decode('utf-8')
                self.assertEqual(raw, json.dumps(info, indent=1, sort_keys=True) + '\n')
                entry = make_shell.manifest_entry(dest)
                digest = hashlib.sha256(dest.read_bytes()).hexdigest()
                self.assertEqual(entry, {'name': dest.name, 'size': dest.stat().st_size, 'sha256': digest,
                                         'id': digest[:16], 'electron': electron_pin.VERSION, 'platform': platform,
                                         'arch': 'x64', 'interface': electron_pin.INTERFACE, 'format': fmt})

    def test_name_follows_the_design(self):
        self.assertEqual(electron_pin.shell_name('win32'), 'NX2Saria-shell-win32-x64-electron45.4.1-r2.zip')
        self.assertEqual(electron_pin.shell_name('linux'), 'NX2Saria-shell-linux-x64-electron45.4.1-r2.tar.gz')

    def test_no_part_file_is_left(self):
        dest = self.build('linux')
        self.assertEqual(sorted(p.name for p in dest.parent.iterdir()), [dest.name])


class Refusals(Fixture):
    def test_pin_refuses_other_bytes(self):
        src = self.pinned('linux')
        make_shell.build(src, 'linux', self.dir / 'ok')
        data = bytearray(src.read_bytes())
        data[len(data) // 2] ^= 1
        tampered = self.dir / 'tampered.zip'
        tampered.write_bytes(bytes(data))
        with self.assertRaisesRegex(SystemExit, 'is not Electron 45.4.1 for linux-x64'):
            make_shell.build(tampered, 'linux', self.dir / 'bad')
        tampered.write_bytes(src.read_bytes() + b'x')
        with self.assertRaisesRegex(SystemExit, 'is not Electron'):
            make_shell.build(tampered, 'linux', self.dir / 'bad')
        self.assertFalse((self.dir / 'bad').exists())

    def test_the_real_pin_refuses_a_stand_in(self):
        src = source_zip(self.dir / 'stand-in.zip', 'win32')
        with self.assertRaisesRegex(SystemExit, 'is not Electron 45.4.1 for win32-x64'):
            make_shell.build(src, 'win32', self.dir / 'bad')
        with self.assertRaisesRegex(SystemExit, 'does not exist'):
            make_shell.build(self.dir / 'missing.zip', 'win32', self.dir / 'bad')

    def test_cli_refuses_a_stand_in(self):
        src = source_zip(self.dir / 'stand-in.zip', 'linux')
        with self.assertRaises(SystemExit) as ctx:
            make_shell.main(['--platform', 'linux', '--electron-zip', str(src), '--out', str(self.dir / 'bad')])
        self.assertIn('is not Electron', str(ctx.exception))
        self.assertFalse((self.dir / 'bad').exists())

    def refused(self, platform, why, **kwargs):
        src = self.pinned(platform, **kwargs)
        with self.assertRaisesRegex(make_shell.ShellError, why):
            make_shell.build(src, platform, self.dir / 'bad')
        self.assertEqual([p for p in (self.dir / 'bad').glob('*')] if (self.dir / 'bad').exists() else [], [])

    def test_source_without_what_the_shell_needs(self):
        self.refused('linux', 'holds no LICENSE', drop=('LICENSE',))

    def test_source_without_chromium_notices(self):
        self.refused('linux', 'holds no LICENSES.chromium.html', drop=('LICENSES.chromium.html',))

    def test_source_without_node_notice(self):
        self.refused('win32', 'no Node.js notice',
                     add={'LICENSES.chromium.html': (0o644, b'<html>only Chromium</html>')})

    def test_source_without_binary(self):
        self.refused('win32', 'holds no electron.exe', drop=('electron.exe',))

    def test_source_of_another_version(self):
        self.refused('linux', 'is Electron 45.0.0', add={'version': (0o644, b'45.0.0')})

    def test_source_missing_a_kept_locale(self):
        src = self.dir / 'src.zip'
        with zipfile.ZipFile(src, 'w') as z:
            for name, (mode, data) in FILES['linux'].items():
                z.writestr(name, data)
            for loc in ('en-US', 'pt-BR', 'ru', 'fr'):
                z.writestr(f'locales/{loc}.pak', b'x')
        with mock.patch.dict(electron_pin.PINS, {'linux': fixture_pin('linux', src)}):
            with self.assertRaisesRegex(make_shell.ShellError, 'locales'):
                make_shell.build(src, 'linux', self.dir / 'bad')

    def test_source_with_unsafe_entries(self):
        for name in ('../escape', '/abs', 'a/../../b', 'back\\slash'):
            with self.subTest(name=name):
                src = self.dir / 'unsafe.zip'
                with zipfile.ZipFile(src, 'w') as z:
                    for n, (mode, data) in FILES['linux'].items():
                        z.writestr(n, data)
                    for loc in electron_pin.KEEP_LOCALES:
                        z.writestr(f'locales/{loc}.pak', b'x')
                    z.writestr(name, b'x')
                with mock.patch.dict(electron_pin.PINS, {'linux': fixture_pin('linux', src)}):
                    with self.assertRaisesRegex(make_shell.ShellError, 'not a plain relative path'):
                        make_shell.build(src, 'linux', self.dir / 'bad')

    def test_source_with_a_link_or_a_name_the_shell_adds(self):
        for what, add in (('not a regular file', {'libvulkan.so.1': (0o120777, b'libvulkan.so.1.4')}),
                          ('appears twice or is a name the shell adds', {'shell.json': (0o644, b'{}')}),
                          ('appears twice or is a name the shell adds', {'resources/app/main.js': (0o644, b'x')}),
                          ('loaded instead of the launcher entry', {'resources/app.asar': (0o644, b'asar')})):
            with self.subTest(what=what):
                self.refused('linux', what, add=add)


class Attach(Fixture):
    def test_attach_copies_and_describes(self):
        built = self.build('linux', 'built')
        entry = make_shell.attach(built, 'linux', self.dir / 'release')
        self.assertEqual((self.dir / 'release' / built.name).read_bytes(), built.read_bytes())
        self.assertEqual(entry, make_shell.manifest_entry(built))
        self.assertEqual(entry['format'], 'tar.gz')
        self.assertRegex(entry['id'], r'^[0-9a-f]{16}$')
        self.assertEqual(make_shell.attach(self.dir / 'release' / built.name, 'linux', self.dir / 'release'), entry)

    def test_attach_refuses_the_wrong_platform_and_broken_shells(self):
        built = self.build('linux', 'built')
        with self.assertRaisesRegex(SystemExit, 'is not the shell of win32'):
            make_shell.attach(built, 'win32', self.dir / 'release')
        wrong = self.dir / electron_pin.shell_name('win32')
        wrong.write_bytes(built.read_bytes())
        with self.assertRaises(SystemExit):
            make_shell.attach(wrong, 'win32', self.dir / 'release')
        self.assertFalse((self.dir / 'release').exists())
        junk = self.dir / electron_pin.shell_name('linux')
        junk.write_bytes(b'not an archive')
        with self.assertRaisesRegex(SystemExit, 'cannot be read as a shell'):
            make_shell.attach(junk, 'linux', self.dir / 'release')

    def test_problems_names_what_is_wrong(self):
        built = self.build('win32', 'built')
        with zipfile.ZipFile(built) as z:
            members = {i.filename: z.read(i) for i in z.infolist()}

        def rebuilt(name, change):
            path = self.dir / name
            data = dict(members)
            for key, value in change.items():
                if value is None:
                    data.pop(key, None)
                else:
                    data[key] = value
            with zipfile.ZipFile(path, 'w') as z:
                for key in sorted(data, key=lambda n: n.encode('utf-8')):
                    z.writestr(key, data[key])
            return path

        self.assertRegex(make_shell.problems(rebuilt('a.zip', {'LICENSE': None}))[0], 'no LICENSE')
        self.assertRegex('\n'.join(make_shell.problems(rebuilt('b.zip', {'locales/fr.pak': b'x'}))), 'locales')
        info = json.loads(members['shell.json'])
        info['electron'] = '45.4.0'
        self.assertRegex('\n'.join(make_shell.problems(rebuilt('c.zip', {'shell.json': json.dumps(info).encode()}))),
                         "shell.json says Electron '45.4.0'")
        self.assertRegex('\n'.join(make_shell.problems(rebuilt('d.zip', {'interface.txt': b'2\n'}))),
                         "interface.txt says '2'")
        self.assertRegex('\n'.join(make_shell.problems(rebuilt('e.zip', {'resources/app/main.js': None}))),
                         'no resources/app/main.js')
        self.assertRegex('\n'.join(make_shell.problems(rebuilt('f.zip', {'resources/app.asar': b'x'}))),
                         'loaded instead of the launcher entry')


class Pin(unittest.TestCase):
    def test_pins_are_complete(self):
        for platform, p in electron_pin.PINS.items():
            self.assertRegex(p.sha256, r'^[0-9a-f]{64}$')
            self.assertGreater(p.size, 100_000_000)
            self.assertEqual(p.zip_name, f'electron-v{electron_pin.VERSION}-{platform}-x64.zip')
            self.assertEqual(p.url, f'https://github.com/electron/electron/releases/download/v{electron_pin.VERSION}/'
                                    f'{p.zip_name}')
            self.assertEqual(electron_pin.pin(platform), p)
        self.assertEqual(sorted(electron_pin.PINS), ['linux', 'win32'])
        with self.assertRaises(SystemExit):
            electron_pin.pin('darwin')

    def test_the_package_json_electron_is_the_pinned_one(self):
        package = json.loads((ROOT / 'launcher-electron' / 'package.json').read_text(encoding='utf-8'))
        self.assertEqual(package['devDependencies']['electron'], electron_pin.VERSION)

    def test_switch_and_names_for_the_workflows(self):
        self.assertIsInstance(electron_pin.IN_RELEASE, bool)
        out = io.StringIO()
        with mock.patch.object(sys, 'stdout', out):
            self.assertEqual(electron_pin.main(['in-release']), 0)
            self.assertEqual(electron_pin.main(['shell-name', 'linux']), 0)
        self.assertEqual(out.getvalue().split(), [str(electron_pin.IN_RELEASE).lower(),
                                                 electron_pin.shell_name('linux')])
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            self.assertEqual(electron_pin.main([]), 2)

    def test_version_constants(self):
        self.assertTrue(re.fullmatch(r'\d+\.\d+\.\d+', electron_pin.VERSION))
        self.assertIsInstance(electron_pin.REVISION, int)
        self.assertIsInstance(electron_pin.INTERFACE, int)


class GzipHeader(unittest.TestCase):
    def test_python_writes_what_gzip_n_writes(self):
        raw = io.BytesIO()
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=9, mtime=0) as gz:
            gz.write(b'x')
        self.assertEqual(raw.getvalue()[:10], b'\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff')


if __name__ == '__main__':
    unittest.main()
