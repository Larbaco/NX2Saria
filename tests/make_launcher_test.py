import hashlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import electron_pin  # noqa: E402
import make_launcher  # noqa: E402
import make_shell  # noqa: E402
import release_files  # noqa: E402
from make_shell_test import fixture_pin, source_zip  # noqa: E402


class Payload(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.folder = self.dir / 'NX2Saria'
        for rel, text in (('NX2Saria.exe', 'stub'), ('app/current.txt', '1.0.0\n'), ('python/pythonw.exe', 'py')):
            path = self.folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        source = source_zip(self.dir / 'electron.zip', 'win32')
        pins = mock.patch.dict(electron_pin.PINS, {'win32': fixture_pin('win32', source)})
        pins.start()
        self.addCleanup(pins.stop)
        self.shell = make_shell.build(source, 'win32', self.dir / 'shell-out')
        self.plain = make_launcher.zip_dir(self.folder, self.dir / 'plain.zip').read_bytes()

    def payload(self, name, shell, switch):
        said = io.StringIO()
        with mock.patch.object(electron_pin, 'IN_RELEASE', switch), mock.patch.object(sys, 'stdout', said):
            dest = make_launcher.build_payload(self.folder, self.dir / name, shell)
        return dest, said.getvalue()

    def test_without_the_switch_the_payload_is_the_folder_alone_byte_for_byte(self):
        for name, shell, switch, why in (('a.zip', self.shell, False, 'IN_RELEASE is off'),
                                         ('b.zip', None, False, 'no --shell'),
                                         ('c.zip', None, True, 'no --shell')):
            with self.subTest(name=name):
                dest, said = self.payload(name, shell, switch)
                self.assertEqual(dest.read_bytes(), self.plain)
                self.assertIn(why, said)

    def test_with_the_switch_the_shell_and_its_entry_are_stored_after_the_folder(self):
        dest, said = self.payload('on.zip', self.shell, True)
        data = self.shell.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        with zipfile.ZipFile(self.dir / 'plain.zip') as plain, zipfile.ZipFile(dest) as z:
            names = z.namelist()
            self.assertEqual(names, plain.namelist() + ['shell-seed/shell.txt', 'shell-seed/shell.zip'])
            self.assertIsNone(z.testzip())
            for name in ('shell-seed/shell.txt', 'shell-seed/shell.zip'):
                info = z.getinfo(name)
                self.assertEqual((info.compress_type, info.date_time), (zipfile.ZIP_STORED, make_shell.STAMP))
            self.assertEqual(z.read('shell-seed/shell.zip'), data)
            self.assertEqual(z.read('shell-seed/shell.txt').decode('ascii'),
                             f'id={digest[:16]}\nsha256={digest}\nsize={len(data)}\n'
                             f'interface={electron_pin.INTERFACE}\n')
        self.assertIn(f'Electron shell {digest[:16]} embedded, {len(data)} bytes', said)
        self.assertEqual(self.payload('again.zip', self.shell, True)[0].read_bytes(), dest.read_bytes())

    def test_the_release_check_reads_the_setup_the_way_it_is_made(self):
        entry = make_shell.manifest_entry(self.shell)
        for switch, embeds in ((True, True), (False, False)):
            with self.subTest(switch=switch):
                payload, _ = self.payload(f'check-{switch}.zip', self.shell, switch)
                setup = make_launcher.make_setup(self.shell, payload, self.dir / f'Setup-{switch}.exe', '1.0.0')
                if embeds:
                    line = release_files.check_setup_shell('manifest', setup, '1.0.0', entry)
                    self.assertIn(f'embeds shell {entry["id"]} ({entry["size"]} bytes', line)
                else:
                    with self.assertRaisesRegex(release_files.Problem, 'embeds none'):
                        release_files.check_setup_shell('manifest', setup, '1.0.0', entry)

    def test_no_release_folder_name_collides_with_the_seed(self):
        self.assertFalse((self.folder / make_launcher.SEED_FOLDER).exists())
        source = (ROOT / 'launcher' / 'native' / 'setup.c').read_text(encoding='utf-8')
        self.assertIn(f'"{make_launcher.SEED_FOLDER}/shell.zip"', source)
        self.assertIn(f'"{make_launcher.SEED_FOLDER}/shell.txt"', source)


if __name__ == '__main__':
    unittest.main()
