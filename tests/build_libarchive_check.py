import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import build_libarchive  # noqa: E402

DESCRIPTION = """Check that tools/build_libarchive.py hands CMake no backslash in a path.

libarchive's CMakeLists.txt pastes the library paths into CMake code on Windows (TRY_MACRO_FOR_LIBRARY), where a
backslash starts an escape: D:\\a\\... stopped the Windows release build ("Invalid character escape '\\a'"). The options
made from a Windows prefix must hold forward slashes only. With a mingw cross compiler, cmake and ninja and the
libarchive source that tools/build_libarchive.py unpacked into build/libarchive-work, the configure itself is run for
Windows: the backslash form must fail as the runner did and the options of libarchive_options() must pass."""

WIN_PREFIX = PureWindowsPath(r'D:\a\NX2Saria\NX2Saria\build\libarchive-work\prefix')
TOOLCHAIN = """set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_C_COMPILER x86_64-w64-mingw32-gcc)
set(CMAKE_RC_COMPILER x86_64-w64-mingw32-windres)
"""


def configure(src, work, opts):
    tc = work / 'mingw.cmake'
    tc.write_text(TOOLCHAIN, encoding='utf-8')
    b = work / 'b'
    shutil.rmtree(b, ignore_errors=True)
    r = subprocess.run(['cmake', '-S', str(src), '-B', str(b), '-G', 'Ninja', f'-DCMAKE_TOOLCHAIN_FILE={tc}', *opts],
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    fails = []
    opts = build_libarchive.libarchive_options(WIN_PREFIX, True)
    bad = [o for o in opts if '\\' in o]
    if bad:
        fails.append('options with a backslash: ' + ', '.join(bad))
    if f'-DZLIB_LIBRARY={WIN_PREFIX.as_posix()}/lib/libz.a' not in opts:
        fails.append('ZLIB_LIBRARY is not the prefix\'s lib/libz.a in forward slashes')
    if '\\' in build_libarchive.cm(WIN_PREFIX):
        fails.append('cm() keeps a backslash')
    src = ROOT / 'build' / 'libarchive-work' / build_libarchive.PINS['libarchive'][2]
    have = all(shutil.which(t) for t in ('cmake', 'ninja', 'x86_64-w64-mingw32-gcc')) and src.is_dir()
    if have:
        with tempfile.TemporaryDirectory() as t:
            work = Path(t)
            inc = (ROOT / 'build' / 'libarchive-work' / 'prefix' / 'include').as_posix()
            plain = ['-DENABLE_TEST=OFF', '-DENABLE_LZMA=OFF', '-DENABLE_BZip2=OFF', '-DENABLE_ZSTD=OFF',
                     '-DENABLE_OPENSSL=OFF', '-DENABLE_LIBXML2=OFF', '-DENABLE_EXPAT=OFF', '-DENABLE_ICONV=OFF',
                     f'-DZLIB_INCLUDE_DIR={inc}']
            rc, out = configure(src, work, plain + [f'-DZLIB_LIBRARY={WIN_PREFIX}\\lib\\libz.a'])
            if rc == 0 or 'Invalid character escape' not in out:
                fails.append('the configure with a backslash path did not fail as the Windows runner did')
            zlib = next(o for o in opts if o.startswith('-DZLIB_LIBRARY='))
            rc, out = configure(src, work, plain + [zlib])
            if rc:
                fails.append('the configure with libarchive_options()\' ZLIB_LIBRARY failed: ' + out[-400:])
    for f in fails:
        print('FAIL', f)
    print('build_libarchive_check: %s%s' % ('FAILED' if fails else 'passed',
                                            '' if have else ' (no Windows configure: needs cmake, ninja, mingw gcc '
                                            'and build/libarchive-work)'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
