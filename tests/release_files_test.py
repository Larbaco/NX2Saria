import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import release_files as rf  # noqa: E402

NOTES = ('- One thing a player notices.\n\nYour saves, mods and settings stay where they are when you update.\n'
         'This update includes 0.18.2 to 0.18.5, which came out as pre-releases.\n')


def repo(tmp, version, notes=NOTES, tag=None):
    root = Path(tmp) / 'repo'
    (root / 'docs' / 'releases').mkdir(parents=True)
    (root / 'VERSION').write_text(version + '\n', encoding='utf-8')
    if notes is not None:
        (root / 'docs' / 'releases' / f'{tag or "v" + version}.md').write_text(notes, encoding='utf-8')
    return root


def app_zip(accepts, platform='win32', drop=(), stub_version='3\n'):
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('launcher/start.pyw', 'x')
        if accepts is not None:
            z.writestr(rf.SHELL_ACCEPTS, accepts)
            for name in rf.SHELL_APP_FILES[platform]:
                if name not in drop:
                    z.writestr(name, stub_version if name == rf.STUB_VERSION else 'x')
    return buf.getvalue()


SHELL_NAMES = {'win32': 'NX2Saria-shell-win32-x64-electron45.4.1-r1.zip',
               'linux': 'NX2Saria-shell-linux-x64-electron45.4.1-r1.tar.gz'}


def shell_entry(platform, data, interface=1):
    sha = hashlib.sha256(data).hexdigest()
    return {'name': SHELL_NAMES[platform], 'size': len(data), 'sha256': sha, 'id': sha[:16], 'electron': '45.4.1',
            'platform': platform, 'arch': 'x64', 'interface': interface,
            'format': 'zip' if platform == 'win32' else 'tar.gz'}


def setup_exe(ver, entry=None, data=b'', deflate=False, say=None, trailer_version=None, extra=0):
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('NX2Saria.exe', b'stub of the launcher', zipfile.ZIP_DEFLATED)
        if entry is not None:
            seed = say or {key: entry[key] for key in rf.SEED_KEYS}
            text = ''.join(f'{key}={seed[key]}\n' for key in rf.SEED_KEYS).encode('ascii')
            z.writestr(rf.SEED_INFO, text, zipfile.ZIP_STORED)
            z.writestr(rf.SEED_ARCHIVE, data, zipfile.ZIP_DEFLATED if deflate else zipfile.ZIP_STORED)
    payload = buf.getvalue()
    stub = b'MZ setup stub' * 10
    named = (trailer_version or ver).encode()
    return (stub + payload + rf.SETUP_MAGIC + len(stub).to_bytes(8, 'little')
            + (len(payload) + extra).to_bytes(8, 'little') + named.ljust(24, b'\0'))


def release(tmp, ver, notes=NOTES, runtime='NX2Saria-runtime-py3.14.9-1.zip', shell=False, accepts=None,
            interface=1, embed=False, **setup):
    d = Path(tmp) / 'dist'
    d.mkdir()
    entries = {}
    if shell and accepts is None:
        accepts = '1\n'
    for key, name in (('setup', f'NX2Saria-Setup-{ver}.exe'), ('app', f'NX2Saria-app-{ver}.zip'),
                      ('runtime', runtime)):
        data = app_zip(accepts) if key == 'app' and accepts is not None else f'{key} of {ver}'.encode()
        (d / name).write_bytes(data)
        entries[key] = {'name': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    entries['runtime']['id'] = 'py3.14.9-1'
    linux_entries = {}
    for key, name in (('app', f'NX2Saria-app-linux-x86_64-{ver}.zip'),
                      ('runtime', 'NX2Saria-runtime-linux-x86_64-py3.14.9-16aa56671d40.zip'),
                      ('appimage', f'NX2Saria-Linux-{ver}-x86_64.AppImage')):
        data = app_zip(accepts, 'linux') if key == 'app' and accepts is not None else f'linux {key} of {ver}'.encode()
        (d / name).write_bytes(data)
        linux_entries[key] = {'name': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    linux_entries['runtime']['id'] = 'linux-x86_64-py3.14.9-16aa56671d40'
    if shell:
        for platform, target in (('win32', entries), ('linux', linux_entries)):
            data = f'shell {platform}'.encode()
            target['shell'] = shell_entry(platform, data, interface)
            (d / SHELL_NAMES[platform]).write_bytes(data)
    if embed:
        name = f'NX2Saria-Setup-{ver}.exe'
        data = setup_exe(ver, entries['shell'], b'shell win32', **setup) if shell else setup_exe(ver)
        (d / name).write_bytes(data)
        entries['setup'] = {'name': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    m = {'format': 1, 'version': ver, 'build': f'{ver}+abc1234', 'notes': notes, **entries, 'toolchain': 'x'}
    for name in rf.MANIFESTS:
        (d / name).write_text(json.dumps(m, indent=1), encoding='utf-8')
    lm = {'format': 1, 'version': ver, 'build': f'{ver}+abc1234', 'notes': notes,
          **linux_entries, 'toolchain': 'linux-x86_64'}
    (d / rf.LINUX_MANIFEST).write_text(json.dumps(lm, indent=1), encoding='utf-8')
    return d


class Tag(unittest.TestCase):
    def test_rc_and_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('a release candidate', rf.check_tag('v0.19.0-rc.1', repo(tmp, '0.19.0-rc.1'))[0])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('no suffix', rf.check_tag('v0.19.0', repo(tmp, '0.19.0'))[0])

    def test_refused(self):
        cases = [('v0.19.0', '0.19.0-rc.1', NOTES, 'VERSION'),
                 ('v0.19.0-rc.0', '0.19.0-rc.0', NOTES, 'not a release tag'),
                 ('v0.19.0-beta', '0.19.0-beta', NOTES, 'not a release tag'),
                 ('0.19.0', '0.19.0', NOTES, 'not a release tag'),
                 ('v0.19.0', '0.19.0', None, 'missing or empty'),
                 ('v0.19.0', '0.19.0', ' \n', 'missing or empty'),
                 ('v0.19.0', '0.19.0', NOTES + 'Pre-release: a test build.\n', 'pre-release line'),
                 ('v0.19.0', '0.19.0', NOTES + '**Prerelease** for now.\n', 'pre-release line'),
                 ('v0.19.0', '0.19.0', NOTES + '_Pre-release:_ for now.\n', 'pre-release line'),
                 ('v0.19.0', '0.19.0', NOTES + 'Pre release: for now.\n', 'pre-release line'),
                 ('v0.19.0', '0.19.0', NOTES + 'Pre\u2011release: for now.\n', 'pre-release line')]
        for tag, version, notes, why in cases:
            with self.subTest(tag=tag, version=version), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(rf.Problem, why):
                    rf.check_tag(tag, repo(tmp, version, notes, tag=tag if tag.startswith('v') else None))

    def test_rc_may_say_it_is_a_pre_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            rf.check_tag('v0.19.0-rc.2', repo(tmp, '0.19.0-rc.2', NOTES + 'Pre-release: a test build.\n'))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.notes = Path(self.tmp.name) / 'notes.md'
        self.notes.write_text(NOTES, encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_good_release_gets_its_sums(self):
        d = release(self.tmp.name, '0.19.0-rc.1')
        out = rf.check_files('v0.19.0-rc.1', self.notes, d)
        self.assertEqual(out[-1], 'SHA256SUMS.txt: 9 files')
        sums = (d / rf.SUMS).read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(sums), 9)
        for line in sums:
            digest, name = line.split('  ')
            self.assertEqual(digest, hashlib.sha256((d / name).read_bytes()).hexdigest())
        rf.check_files('v0.19.0-rc.1', self.notes, d)

    def test_crlf_notes_are_the_same_notes(self):
        d = release(self.tmp.name, '0.19.0', notes=NOTES.replace('\n', '\r\n'))
        rf.check_files('v0.19.0', self.notes, d)

    def refused(self, why, change):
        d = release(self.tmp.name, '0.19.0')
        change(d)
        with self.assertRaisesRegex(rf.Problem, why):
            rf.check_files('v0.19.0', self.notes, d)

    def manifest(self, d, edit):
        m = json.loads((d / rf.MANIFESTS[0]).read_text(encoding='utf-8'))
        edit(m)
        for name in rf.MANIFESTS:
            (d / name).write_text(json.dumps(m), encoding='utf-8')

    def test_other_notes(self):
        self.refused('notes', lambda d: self.manifest(d, lambda m: m.update(notes=NOTES + 'Edited.\n')))

    def test_other_version(self):
        self.refused('version', lambda d: self.manifest(d, lambda m: m.update(version='0.19.1')))

    def test_manifests_differ(self):
        self.refused('differ', lambda d: (d / rf.MANIFESTS[1]).write_text('{}', encoding='utf-8'))

    def test_manifest_missing(self):
        self.refused('missing', lambda d: (d / rf.MANIFESTS[1]).unlink())

    def test_changed_file(self):
        self.refused('sha256', lambda d: (d / 'NX2Saria-app-0.19.0.zip').write_bytes(b'app of 0.19.X'))

    def test_extra_file(self):
        self.refused('unexpected', lambda d: (d / 'notes.txt').write_bytes(b'x'))

    def test_no_appimage(self):
        self.refused('missing', lambda d: (d / 'NX2Saria-Linux-0.19.0-x86_64.AppImage').unlink())

    def test_linux_manifest_missing(self):
        self.refused('missing', lambda d: (d / rf.LINUX_MANIFEST).unlink())

    def test_linux_files_must_match_manifest(self):
        self.refused('sha256', lambda d: (d / 'NX2Saria-app-linux-x86_64-0.19.0.zip').write_bytes(b'changed'))

    def test_linux_runtime_asset_strips_architecture_prefix_from_id(self):
        d = release(self.tmp.name, '0.19.0')
        rf.check_files('v0.19.0', self.notes, d)
        manifest = json.loads((d / rf.LINUX_MANIFEST).read_text(encoding='utf-8'))
        self.assertEqual(manifest['runtime']['id'], 'linux-x86_64-py3.14.9-16aa56671d40')
        self.assertEqual(manifest['runtime']['name'],
                         'NX2Saria-runtime-linux-x86_64-py3.14.9-16aa56671d40.zip')

    def test_linux_runtime_asset_rejects_repeated_architecture_prefix(self):
        def duplicate_architecture(d):
            manifest = json.loads((d / rf.LINUX_MANIFEST).read_text(encoding='utf-8'))
            old = manifest['runtime']['name']
            new = 'NX2Saria-runtime-linux-x86_64-linux-x86_64-py3.14.9-16aa56671d40.zip'
            (d / old).rename(d / new)
            manifest['runtime']['name'] = new
            (d / rf.LINUX_MANIFEST).write_text(json.dumps(manifest), encoding='utf-8')
        self.refused('runtime id does not match', duplicate_architecture)

    def test_same_name_twice(self):
        self.refused('two files', lambda d: self.manifest(d, lambda m: m['runtime'].update(name=m['app']['name'])))

    def test_other_setup_name(self):
        self.refused('setup file', lambda d: self.manifest(d, lambda m: m['setup'].update(name='Setup.exe')))

    def test_odd_runtime_name(self):
        self.refused('runtime file', lambda d: self.manifest(d, lambda m: m['runtime'].update(name='runtime.exe')))

    def test_path_in_a_name(self):
        self.refused('plain file name', lambda d: self.manifest(d, lambda m: m['app'].update(name='../x.zip')))


class Shell(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.notes = Path(self.tmp.name) / 'notes.md'
        self.notes.write_text(NOTES, encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, d, platform, change):
        name = rf.LINUX_MANIFEST if platform == 'linux' else None
        if name:
            m = json.loads((d / name).read_text(encoding='utf-8'))
            change(m)
            (d / name).write_text(json.dumps(m), encoding='utf-8')
            return
        m = json.loads((d / rf.MANIFESTS[0]).read_text(encoding='utf-8'))
        change(m)
        for n in rf.MANIFESTS:
            (d / n).write_text(json.dumps(m), encoding='utf-8')

    def refused(self, why, change, platform='win32', **kw):
        d = release(self.tmp.name, '0.19.0', shell=True, **kw)
        self.edit(d, platform, change)
        with self.assertRaisesRegex(rf.Problem, why):
            rf.check_files('v0.19.0', self.notes, d)

    def test_release_with_both_shells(self):
        d = release(self.tmp.name, '0.19.0', shell=True)
        out = rf.check_files('v0.19.0', self.notes, d)
        self.assertEqual(out[-1], 'SHA256SUMS.txt: 11 files')
        sums = (d / rf.SUMS).read_text(encoding='utf-8')
        for name in SHELL_NAMES.values():
            self.assertIn(f'{hashlib.sha256((d / name).read_bytes()).hexdigest()}  {name}', sums)
        self.assertEqual(len([line for line in out if 'which NX2Saria-app' in line]), 2)
        rf.check_files('v0.19.0', self.notes, d, require_shell=True)

    def setup_refused(self, why, **setup):
        with tempfile.TemporaryDirectory() as tmp:
            d = release(tmp, '0.19.0', shell=True, embed=True, **setup)
            with self.assertRaisesRegex(rf.Problem, why):
                rf.check_files('v0.19.0', self.notes, d, require_setup_shell=True)
            rf.check_files('v0.19.0', self.notes, d)

    def test_the_setup_embeds_the_shell_the_manifest_names(self):
        d = release(self.tmp.name, '0.19.0', shell=True, embed=True)
        out = rf.check_files('v0.19.0', self.notes, d, require_shell=True, require_setup_shell=True)
        self.assertIn('NX2Saria-Setup-0.19.0.exe: embeds shell ', '\n'.join(out))
        self.assertIn('(11 bytes, interface 1), the file NX2Saria-update.json names', '\n'.join(out))

    def test_a_setup_that_embeds_nothing_is_refused_only_when_it_must_embed(self):
        d = release(self.tmp.name, '0.19.0', shell=True, embed=True)
        setup = d / 'NX2Saria-Setup-0.19.0.exe'
        bare = setup_exe('0.19.0')
        setup.write_bytes(bare)

        def change(m):
            m['setup'].update(size=len(bare), sha256=hashlib.sha256(bare).hexdigest())
        self.edit(d, 'win32', change)
        with self.assertRaisesRegex(rf.Problem, 'carries a shell, but NX2Saria-Setup-0.19.0.exe embeds none'):
            rf.check_files('v0.19.0', self.notes, d, require_setup_shell=True)
        rf.check_files('v0.19.0', self.notes, d)

    def test_a_setup_that_embeds_another_shell_is_refused(self):
        entry = shell_entry('win32', b'shell win32')
        other = shell_entry('win32', b'another shell')
        self.setup_refused('the embedded shell id is', say={**entry, 'id': other['id']})
        self.setup_refused('the embedded shell sha256 is', say={**entry, 'sha256': other['sha256']})
        self.setup_refused('the embedded shell size is', say={**entry, 'size': 12})
        self.setup_refused('the embedded shell interface is', say={**entry, 'interface': 2})

    def test_a_setup_whose_embedded_archive_differs_is_refused(self):
        d = release(self.tmp.name, '0.19.0', shell=True, embed=True)
        setup = d / 'NX2Saria-Setup-0.19.0.exe'
        entry = shell_entry('win32', b'shell win32')
        damaged = setup_exe('0.19.0', entry, b'shell Win32')
        setup.write_bytes(damaged)
        self.edit(d, 'win32', lambda m: m['setup'].update(size=len(damaged),
                                                         sha256=hashlib.sha256(damaged).hexdigest()))
        with self.assertRaisesRegex(rf.Problem, 'is not the file NX2Saria-shell-win32.* of NX2Saria-update.json'):
            rf.check_files('v0.19.0', self.notes, d, require_setup_shell=True)

    def test_a_compressed_seed_and_a_damaged_trailer_are_refused(self):
        self.setup_refused('is compressed; the Setup reads it stored', deflate=True)
        self.setup_refused('trailer names version', trailer_version='0.19.1')
        self.setup_refused('trailer says the payload is', extra=1)

    def test_a_file_that_is_no_setup_is_refused(self):
        d = release(self.tmp.name, '0.19.0', shell=True)
        with self.assertRaisesRegex(rf.Problem, 'is not a Setup'):
            rf.check_files('v0.19.0', self.notes, d, require_setup_shell=True)

    def test_a_release_without_a_shell_cannot_ask_for_one_in_the_setup(self):
        d = release(self.tmp.name, '0.19.0')
        with self.assertRaisesRegex(rf.Problem, 'carries no shell, and the Setup must embed one'):
            rf.check_files('v0.19.0', self.notes, d, require_setup_shell=True)

    def test_the_command_line_has_the_option(self):
        d = release(self.tmp.name, '0.19.0', shell=True, embed=True)
        argv = ['files', '--tag', 'v0.19.0', '--notes', str(self.notes), '--dir', str(d)]
        self.assertEqual(rf.main([*argv, '--require-setup-shell']), 0)
        bare = Path(self.tmp.name) / 'bare'
        bare.mkdir()
        d = release(str(bare), '0.19.0')
        self.assertEqual(rf.main(['files', '--tag', 'v0.19.0', '--notes', str(self.notes), '--dir', str(d),
                                  '--require-setup-shell']), 1)

    def test_release_without_shell_is_as_before(self):
        d = release(self.tmp.name, '0.19.0')
        out = rf.check_files('v0.19.0', self.notes, d)
        self.assertEqual(out[-1], 'SHA256SUMS.txt: 9 files')
        self.assertEqual(len([line for line in out if 'no shell' in line]), 2)

    def replace_app(self, d, platform, data):
        def change(m):
            (d / m['app']['name']).write_bytes(data)
            m['app'].update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.edit(d, platform, change)

    def test_the_app_of_a_shell_release_carries_what_the_shell_runs(self):
        self.assertEqual(rf.SHELL_APP_FILES,
                         {'win32': ('electron/main.js', 'stub/NX2Saria.exe', 'stub/stub-version.txt'),
                          'linux': ('electron/main.js',)})
        for platform, wanted in rf.SHELL_APP_FILES.items():
            for name in wanted:
                with self.subTest(platform=platform, missing=name), tempfile.TemporaryDirectory() as tmp:
                    d = release(tmp, '0.19.0', shell=True)
                    self.replace_app(d, platform, app_zip('1\n', platform, drop=(name,)))
                    with self.assertRaisesRegex(rf.Problem, f'has no {name}'):
                        rf.check_files('v0.19.0', self.notes, d)

    def test_a_stub_version_that_is_not_a_revision_is_refused(self):
        for text in ('', '0\n', 'three\n', '3 4\n'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                d = release(tmp, '0.19.0', shell=True)
                self.replace_app(d, 'win32', app_zip('1\n', stub_version=text))
                with self.assertRaisesRegex(rf.Problem, 'is not a stub revision'):
                    rf.check_files('v0.19.0', self.notes, d)

    def test_require_shell_refuses_a_release_without_one(self):
        d = release(self.tmp.name, '0.19.0')
        with self.assertRaisesRegex(rf.Problem, 'carries no shell'):
            rf.check_files('v0.19.0', self.notes, d, require_shell=True)

    def test_app_that_accepts_shells_needs_one(self):
        d = release(self.tmp.name, '0.19.0', accepts='1\n')
        with self.assertRaisesRegex(rf.Problem, 'carries no shell'):
            rf.check_files('v0.19.0', self.notes, d)

    def test_shell_on_one_platform_only(self):
        d = release(self.tmp.name, '0.19.0', shell=True)
        self.edit(d, 'linux', lambda m: m.pop('shell'))
        (d / SHELL_NAMES['linux']).unlink()
        with self.assertRaisesRegex(rf.Problem, 'both carry a shell or neither'):
            rf.check_files('v0.19.0', self.notes, d)

    def test_missing_shell_file(self):
        d = release(self.tmp.name, '0.19.0', shell=True)
        (d / SHELL_NAMES['win32']).unlink()
        with self.assertRaisesRegex(rf.Problem, 'missing'):
            rf.check_files('v0.19.0', self.notes, d)

    def test_changed_shell_file(self):
        d = release(self.tmp.name, '0.19.0', shell=True)
        (d / SHELL_NAMES['linux']).write_bytes(b'changed')
        with self.assertRaisesRegex(rf.Problem, 'sha256'):
            rf.check_files('v0.19.0', self.notes, d)

    def test_interface_must_be_accepted_by_the_app(self):
        self.refused('accepts \\[1, 2\\]', lambda m: None, interface=3, accepts='1\n2\n')
        with tempfile.TemporaryDirectory() as tmp:
            d = release(tmp, '0.19.0', shell=True, interface=2, accepts='1\r\n\n2\n')
            rf.check_files('v0.19.0', self.notes, d)

    def test_app_without_the_accepts_file(self):
        d = release(self.tmp.name, '0.19.0', shell=True)
        for name in ('NX2Saria-app-0.19.0.zip', 'NX2Saria-app-linux-x86_64-0.19.0.zip'):
            (d / name).write_bytes(app_zip(None))
            for manifest in (rf.MANIFESTS + (rf.LINUX_MANIFEST,)):
                m = json.loads((d / manifest).read_text(encoding='utf-8'))
                key = 'app'
                if m[key]['name'] == name:
                    m[key]['size'], m[key]['sha256'] = len(app_zip(None)), hashlib.sha256(app_zip(None)).hexdigest()
                    (d / manifest).write_text(json.dumps(m), encoding='utf-8')
        with self.assertRaisesRegex(rf.Problem, 'has no electron/shell-accepts.txt'):
            rf.check_files('v0.19.0', self.notes, d)

    def test_bad_accepts_lists(self):
        for text, why in (('x\n', 'not an interface number'), ('0\n', 'not an interface number'),
                          ('1 2\n', 'not an interface number'), ('\n\n', 'lists no interface')):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                d = release(tmp, '0.19.0', shell=True, accepts=text)
                with self.assertRaisesRegex(rf.Problem, why):
                    rf.check_files('v0.19.0', self.notes, d)

    def test_each_invalid_field(self):
        sha = '0123456789abcdef' * 4
        cases = [('sha256', 'x', 'lower-case sha256'), ('sha256', sha.upper(), 'lower-case sha256'),
                 ('id', 'x', 'shell id'), ('id', None, 'shell id'),
                 ('interface', 0, 'whole number'), ('interface', True, 'whole number'),
                 ('interface', '1', 'whole number'), ('interface', 1.0, 'whole number'),
                 ('name', 'NX2Saria-shell.zip', 'names its shell file'), ('name', '../x.zip', 'names its shell file'),
                 ('name', 5, 'names its shell file'),
                 ('electron', '45.4.0', 'shell electron'), ('arch', 'arm64', 'shell arch'),
                 ('format', 'rar', 'shell format')]
        for platform in ('win32', 'linux'):
            other = 'linux' if platform == 'win32' else 'win32'
            for key, value, why in cases + [('platform', other, 'shell platform'),
                                            ('format', 'tar.gz' if platform == 'win32' else 'zip', 'shell format')]:
                with self.subTest(platform=platform, key=key, value=value), tempfile.TemporaryDirectory() as tmp:
                    d = release(tmp, '0.19.0', shell=True)
                    self.edit(d, platform, lambda m: m['shell'].update({key: value}))
                    with self.assertRaisesRegex(rf.Problem, why):
                        rf.check_files('v0.19.0', self.notes, d)

    def test_shell_for_the_other_platform(self):
        def swap(m):
            m['shell'] = shell_entry('linux', b'shell linux')
        self.refused('another platform|shell platform', swap)

    def test_shell_not_an_object(self):
        self.refused('something other than an object', lambda m: m.update(shell='x'))

    def test_manifest_names_agree_with_the_launcher(self):
        sys.path.insert(0, str(ROOT))
        from launcher import feed
        for platform, name in SHELL_NAMES.items():
            self.assertTrue(rf.SHELL_NAME.fullmatch(name))
            self.assertTrue(feed.SHELL_NAME.fullmatch(name))
            self.assertEqual(rf.SHELL_FORMATS[platform], feed.SHELL_FORMATS[platform])
        for bad in ('NX2Saria-shell-win32-x64-electron45.4.1.zip', 'NX2Saria-shell-win32-x64-electron45.4.1-r0.zip',
                    'NX2Saria-shell-win32-x64-electron45.4-r1.zip', 'NX2Saria-shell-macos-x64-electron45.4.1-r1.zip'):
            self.assertIsNone(rf.SHELL_NAME.fullmatch(bad))
            self.assertIsNone(feed.SHELL_NAME.fullmatch(bad))

    def test_command_line_flag(self):
        d = release(self.tmp.name, '0.19.0')
        args = ['files', '--tag', 'v0.19.0', '--notes', str(self.notes), '--dir', str(d)]
        self.assertEqual(rf.main([*args, '--require-shell']), 1)
        self.assertEqual(rf.main(args), 0)


class Main(unittest.TestCase):
    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = repo(tmp, '0.19.0')
            self.assertEqual(rf.main(['tag', '--tag', 'v0.19.0', '--root', str(root)]), 0)
            self.assertEqual(rf.main(['tag', '--tag', 'v0.19.1', '--root', str(root)]), 1)


class Promote(unittest.TestCase):
    def test_order(self):
        tags = ['v0.18.9', 'v0.19.0-rc.1', 'v0.19.0-rc.2', 'v0.19.0-rc.10', 'v0.19.0', 'v0.19.1-rc.1', 'v1.0.0']
        self.assertEqual(sorted(reversed(tags), key=rf.version_key), tags)

    def test_promote(self):
        rf.check_promote('v0.19.0', ['v0.18.6', 'v0.9.2', 'v0.10.0'])
        rf.check_promote('v0.19.0', [])
        rf.check_promote('v0.19.0', ['v0.18.6', 'nightly'])
        for tag, stable, why in (('v0.19.0-rc.1', ['v0.18.6'], 'release candidate'),
                                 ('v0.19.0', ['v0.18.6', 'v0.19.0'], 'not older'),
                                 ('v0.19.0', ['v0.19.1', 'v0.18.6'], 'not older'),
                                 ('v0.19', ['v0.18.6'], 'not a release tag')):
            with self.subTest(tag=tag, stable=stable), self.assertRaisesRegex(rf.Problem, why):
                rf.check_promote(tag, stable)


class Body(unittest.TestCase):
    def test_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp) / 'n.md'
            notes.write_text(NOTES, encoding='utf-8')
            rc = rf.body('v0.19.0-rc.1', notes, 'prerelease')
            pre = rf.body('v0.19.0', notes, 'prerelease')
            stable = rf.body('v0.19.0', notes, 'stable')
            notes.write_text('Pre-release: a test build.\n' + NOTES, encoding='utf-8')
            rc_own = rf.body('v0.19.0-rc.1', notes, 'prerelease')
        self.assertTrue(rc.startswith('**Pre-release:** a release candidate'))
        self.assertTrue(pre.startswith('**Pre-release:** 0.19.0 becomes the stable release'))
        self.assertTrue(stable.startswith(NOTES.splitlines()[0]))
        self.assertEqual(rc_own.count('Pre-release'), 1)
        self.assertTrue(rc_own.startswith('Pre-release: a test build.'))
        for b in (rc, pre, stable):
            self.assertIn(NOTES.rstrip(), b)
            self.assertIn('https://github.com/Larbaco/NX2Saria/blob/main/docs/install.md#verify-your-download', b)


if __name__ == '__main__':
    unittest.main()
