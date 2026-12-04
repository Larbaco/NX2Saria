import argparse
import io
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import make_game as mg  # noqa: E402
from launcher import toolchain  # noqa: E402

CC = None
STATUS_DLL_NOT_FOUND = 0xC0000135


def pe_file(path, imports):
    va, raw = 0x1000, 0x200
    table = 20 * (len(imports) + 1)
    descs, names = b'', b''
    for name in imports:
        descs += struct.pack('<5I', 0, 0, 0, va + table + len(names), 0)
        names += name.encode('ascii') + b'\0'
    section = descs + bytes(20) + names
    dos = bytearray(0x80)
    dos[:2] = b'MZ'
    struct.pack_into('<I', dos, 0x3C, 0x80)
    coff = struct.pack('<HHIIIHH', 0x8664, 1, 0, 0, 0, 240, 0x22)
    opt = bytearray(240)
    struct.pack_into('<H', opt, 0, 0x20B)
    struct.pack_into('<I', opt, 108, 16)
    struct.pack_into('<II', opt, 120, va, table)
    header = struct.pack('<8sIIIIIIHHI', b'.idata', len(section), va, len(section), raw, 0, 0, 0, 0, 0xC0000040)
    head = bytes(dos) + b'PE\0\0' + coff + bytes(opt) + header
    Path(path).write_bytes(head.ljust(raw, b'\0') + section)


def db_bytes(packages):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as t:
        for name, (depends, provides) in packages.items():
            lines = ['%FILENAME%', f'{name}-1.0-1-any.pkg.tar.zst', '', '%NAME%', name, '', '%VERSION%', '1.0-1', '',
                     '%CSIZE%', '100', '', '%SHA256SUM%', '0' * 64, '']
            if depends:
                lines += ['%DEPENDS%', *depends, '']
            if provides:
                lines += ['%PROVIDES%', *provides, '']
            data = '\n'.join(lines).encode()
            info = tarfile.TarInfo(f'{name}-1.0-1/desc')
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def script(path, body):
    path.write_text('#!/bin/sh\n' + body, encoding='utf-8')
    path.chmod(0o755)
    return path


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='nx2saria-fast-clang-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)


class ResolveTest(unittest.TestCase):
    def test_runtime_split_from_libcxx_is_followed(self):
        P = toolchain.FAST_PREFIX
        db = toolchain.parse_db(db_bytes({
            P + 'clang': ([P + 'clang-libs=1.0', P + 'libc++=1.0', P + 'lld=1.0', P + 'llvm-tools=1.0', P + 'headers',
                           P + 'crt', P + 'compiler-rt=1.0', P + 'winpthreads'], ()),
            P + 'clang-libs': ([P + 'cc-libs', P + 'llvm-libs=1.0'], ()),
            P + 'llvm-libs': ([P + 'cc-libs', P + 'zstd'], ()),
            P + 'libc++': ([P + 'libc++-runtime=1.0-1'], ()),
            P + 'libc++-runtime': ([P + 'libunwind'], [P + 'cc-libs']),
            P + 'libunwind': ((), ()),
            P + 'zstd': ([P + 'cc-libs'], ()),
            P + 'lld': ([P + 'llvm-libs=1.0'], ()),
            P + 'llvm-tools': ([P + 'llvm-libs=1.0'], ()),
            P + 'headers': ((), ()),
            P + 'crt': ([P + 'headers'], ()),
            P + 'compiler-rt': ([P + 'libc++'], ()),
            P + 'winpthreads': ([P + 'libwinpthread'], ()),
            P + 'libwinpthread': ((), ()),
        }))
        got = toolchain.resolve(db, toolchain.FAST_ROOTS, P, toolchain.FAST_NOT_FOLLOWED, env='clang64')
        names = [p['name'][len(P):] for p in got]
        self.assertEqual(names[0], 'clang')
        self.assertEqual(sorted(names), sorted(['clang', 'clang-libs', 'libc++', 'libc++-runtime', 'libunwind',
                                                'llvm-libs', 'zstd']))
        self.assertTrue(all(p['env'] == 'clang64' for p in got))

    def test_ucrt64_resolution_unchanged(self):
        P = toolchain.PREFIX
        db = toolchain.parse_db(db_bytes({P + r: ((), ()) for r in toolchain.ROOTS}))
        got = toolchain.resolve(db)
        self.assertEqual([p['name'] for p in got], [P + r for r in toolchain.ROOTS])
        self.assertFalse(any('env' in p for p in got))


class MissingDllsTest(Tmp):
    def bin_folder(self, with_libcxx):
        b = self.tmp / 'clang64' / 'bin'
        b.mkdir(parents=True)
        pe_file(b / 'clang.exe', ['KERNEL32.dll', 'libLLVM-23.dll', 'libc++.dll', 'api-ms-win-crt-runtime-l1-1-0.dll'])
        pe_file(b / 'libLLVM-23.dll', ['libzstd.dll', 'kernel32.dll', 'ws2_32.dll'])
        pe_file(b / 'libzstd.dll', ['kernel32.dll'])
        if with_libcxx:
            pe_file(b / 'libc++.dll', ['kernel32.dll'])
        return b / 'clang.exe'

    def test_names_the_missing_dll_and_who_loads_it(self):
        self.assertEqual(mg.missing_dlls(self.bin_folder(False)), {'libc++.dll': 'clang.exe'})

    def test_complete_folder(self):
        self.assertEqual(mg.missing_dlls(self.bin_folder(True)), {})

    def test_a_dll_two_levels_down(self):
        exe = self.bin_folder(True)
        pe_file(exe.parent / 'libzstd.dll', ['kernel32.dll', 'libgone-1.dll'])
        self.assertEqual(mg.missing_dlls(exe), {'libgone-1.dll': 'libzstd.dll'})

    def test_system_folder(self):
        exe = self.bin_folder(True)
        system = self.tmp / 'System32'
        system.mkdir()
        for n in ('kernel32.dll', 'ws2_32.dll'):
            (system / n).write_bytes(b'dll')
        self.assertEqual(mg.missing_dlls(exe, system), {})
        (system / 'ws2_32.dll').unlink()
        self.assertEqual(mg.missing_dlls(exe, system), {'ws2_32.dll': 'libLLVM-23.dll'})

    def test_not_a_pe_file(self):
        p = self.tmp / 'clang.exe'
        p.write_bytes(b'#!/bin/sh\n')
        with self.assertRaises(ValueError):
            mg.pe_imports(p)

    def test_refused_without_running(self):
        exe = self.bin_folder(False)
        with mock.patch.object(mg.subprocess, 'run') as run:
            fast, why = mg.fast_choice(exe, exe, {})
        self.assertIsNone(fast)
        self.assertIn('libc++.dll (loaded by clang.exe)', why)
        run.assert_not_called()


@unittest.skipIf(os.name == 'nt', 'the stand-in compilers are shell scripts')
class ProbeTest(Tmp):
    VERSION = 'echo "clang version 23.1.6"\necho "Target: x86_64-w64-windows-gnu"\n'

    def test_same_version_is_used(self):
        mine = script(self.tmp / 'ucrt-clang', self.VERSION)
        fast = script(self.tmp / 'clang.exe', self.VERSION)
        self.assertEqual(mg.fast_choice(fast, mine, dict(os.environ)), (fast, ''))

    def test_another_version_is_refused(self):
        mine = script(self.tmp / 'ucrt-clang', self.VERSION)
        fast = script(self.tmp / 'clang.exe', self.VERSION.replace('23.1.6', '23.1.7'))
        got, why = mg.fast_choice(fast, mine, dict(os.environ))
        self.assertIsNone(got)
        self.assertIn('23.1.7', why)
        self.assertIn('UCRT64', why)

    def test_failing_clang_is_refused_with_its_exit(self):
        mine = script(self.tmp / 'ucrt-clang', self.VERSION)
        fast = script(self.tmp / 'clang.exe', 'exit 3\n')
        got, why = mg.fast_choice(fast, mine, dict(os.environ))
        self.assertIsNone(got)
        self.assertEqual(why, 'clang.exe --version: exit 3')

    def test_hanging_clang_is_given_up(self):
        mine = script(self.tmp / 'ucrt-clang', self.VERSION)
        fast = script(self.tmp / 'clang.exe', 'exec sleep 30\n')
        t0 = time.monotonic()
        with mock.patch.object(mg, 'CLANG_PROBE_S', 1):
            got, why = mg.fast_choice(fast, mine, dict(os.environ))
        self.assertLess(time.monotonic() - t0, 10)
        self.assertIsNone(got)
        self.assertEqual(why, 'clang.exe gave no answer to --version in 1 s')

    def test_clang_that_does_not_start(self):
        mine = script(self.tmp / 'ucrt-clang', self.VERSION)
        got, why = mg.fast_choice(self.tmp / 'clang.exe', mine, dict(os.environ))
        self.assertIsNone(got)
        self.assertIn('clang.exe did not start', why)


class ExitCauseTest(unittest.TestCase):
    def test_windows_status(self):
        self.assertEqual(mg.exit_cause(STATUS_DLL_NOT_FOUND), 'exit 0xC0000135, a DLL it loads is missing')
        with mock.patch.object(mg, 'WIN', True):
            self.assertEqual(mg.exit_cause(STATUS_DLL_NOT_FOUND - (1 << 32)),
                             'exit 0xC0000135, a DLL it loads is missing')
        with mock.patch.object(mg, 'WIN', False):
            self.assertEqual(mg.exit_cause(-9), 'signal 9')
        self.assertEqual(mg.exit_cause(0xC0000409), 'exit 0xC0000409')
        self.assertEqual(mg.exit_cause(1), 'exit 1')


@unittest.skipUnless(os.name == 'nt', 'Windows only')
class WindowsTest(Tmp):
    def setUp(self):
        super().setUp()
        if not CC:
            self.skipTest('no clang to build the test programs (--cc)')
        self.env = dict(os.environ, PATH=str(Path(CC).parent) + os.pathsep + os.environ.get('PATH', ''))

    def build(self):
        b = self.tmp / 'clang64' / 'bin'
        b.mkdir(parents=True)
        (self.tmp / 'gone.c').write_text('__declspec(dllexport) int gone(void) { return 7; }\n', encoding='utf-8')
        (self.tmp / 'main.c').write_text('__declspec(dllimport) int gone(void);\nint main(void) { return gone(); }\n',
                                         encoding='utf-8')
        implib = self.tmp / 'libgone.dll.a'
        for cmd in ([CC, '-shared', '-o', str(b / 'nx2saria-gone.dll'), str(self.tmp / 'gone.c'),
                     f'-Wl,--out-implib,{implib}'],
                    [CC, '-o', str(b / 'clang.exe'), str(self.tmp / 'main.c'), str(implib)]):
            subprocess.run(cmd, check=True, capture_output=True, env=self.env, timeout=300)
        (b / 'nx2saria-gone.dll').unlink()
        return b / 'clang.exe'

    def test_missing_dll_ends_without_a_dialog(self):
        exe = self.build()
        t0 = time.monotonic()
        ident, why = mg.clang_ident(exe, self.env)
        took = time.monotonic() - t0
        self.assertIsNone(ident)
        self.assertIn('0xC0000135', why)
        self.assertLess(took, 30)

    def test_missing_dll_refused_before_running(self):
        exe = self.build()
        fast, why = mg.fast_choice(exe, Path(CC), self.env, mg.windows_system_folder())
        self.assertIsNone(fast)
        self.assertIn('nx2saria-gone.dll (loaded by clang.exe)', why)

    def test_a_working_clang_is_accepted(self):
        self.assertEqual(mg.missing_dlls(Path(CC), mg.windows_system_folder()), {})
        self.assertEqual(mg.fast_choice(Path(CC), Path(CC), self.env, mg.windows_system_folder()), (Path(CC), ''))


def main():
    global CC
    ap = argparse.ArgumentParser(description='CLANG64 clang: the packages it needs and the probe that chooses it')
    ap.add_argument('--cc', help='a MinGW clang that builds the Windows test programs')
    a, rest = ap.parse_known_args()
    CC = a.cc or next((c for c in (r'C:\msys64\ucrt64\bin\clang.exe',) if os.name == 'nt' and Path(c).is_file()),
                      None)
    unittest.main(argv=[sys.argv[0], *rest], verbosity=2)


if __name__ == '__main__':
    main()
