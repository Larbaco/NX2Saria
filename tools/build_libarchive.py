import argparse
import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESCRIPTION = ('Build the libarchive the launcher reads .7z and .rar mods with (launcher/mod_archive.py): a shared '
               'libarchive 3.8.1 that only reads and writes archives, with zlib, xz, bzip2 and Zstandard linked in, '
               'from the official source archives pinned by sha256. Writes libarchive.dll (Windows, MSYS2 UCRT64 '
               'clang) or libarchive.so.13 (Linux) and the licence texts into --out.')
PINS = {
    'libarchive': ('https://github.com/libarchive/libarchive/releases/download/v3.8.1/libarchive-3.8.1.tar.xz',
                   '19f917d42d530f98815ac824d90c7eaf648e9d9a50e4f309c812457ffa5496b5', 'libarchive-3.8.1'),
    'zlib': ('https://github.com/madler/zlib/releases/download/v1.3.1/zlib-1.3.1.tar.gz',
             '9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23', 'zlib-1.3.1'),
    'xz': ('https://github.com/tukaani-project/xz/releases/download/v5.8.1/xz-5.8.1.tar.gz',
           '507825b599356c10dca1cd720c9d0d0c9d5400b9de300af00e4d1ea150795543', 'xz-5.8.1'),
    'bzip2': ('https://sourceware.org/pub/bzip2/bzip2-1.0.8.tar.gz',
              'ab5a03176ee106d3f0fa90e381da478ddae405918153cca248e682cd0c4a2269', 'bzip2-1.0.8'),
    'zstd': ('https://github.com/facebook/zstd/releases/download/v1.5.7/zstd-1.5.7.tar.gz',
             'eb33e51f49a15e023950cd7825ca74a4a2b43db8354825ac24fc1b7ee09e6fa3', 'zstd-1.5.7'),
}
LICENCES = {'libarchive': 'COPYING', 'zlib': 'LICENSE', 'xz': 'COPYING.0BSD', 'bzip2': 'LICENSE', 'zstd': 'LICENSE'}
BZIP2_CMAKE = '''cmake_minimum_required(VERSION 3.16)
project(bzip2 C)
add_library(bz2 STATIC blocksort.c huffman.c crctable.c randtable.c compress.c decompress.c bzlib.c)
target_compile_definitions(bz2 PRIVATE _FILE_OFFSET_BITS=64)
install(TARGETS bz2 ARCHIVE DESTINATION lib)
install(FILES bzlib.h DESTINATION include)
'''
OFF = ('TEST', 'TAR', 'CPIO', 'CAT', 'UNZIP', 'OPENSSL', 'MBEDTLS', 'NETTLE', 'LIBB2', 'LZ4', 'LZO', 'LIBXML2', 'EXPAT',
       'PCREPOSIX', 'PCRE2POSIX', 'LibGCC', 'CNG', 'XATTR', 'ACL', 'ICONV', 'INSTALL')
LIB_NAME = 'libarchive.dll' if os.name == 'nt' else 'libarchive.so.13'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
WINDOWS_DLLS = frozenset(('kernel32.dll', 'advapi32.dll', 'ole32.dll', 'xmllite.dll', 'user32.dll', 'bcrypt.dll',
                          'msvcrt.dll', 'ucrtbase.dll'))


def build_id():
    h = hashlib.sha256()
    for name in sorted(PINS):
        h.update(f'{name}={PINS[name][1]}\n'.encode())
    h.update(BZIP2_CMAKE.encode() + ' '.join(OFF).encode())
    return h.hexdigest()[:12]


def fetch(name, cache):
    url, sha, _top = PINS[name]
    dest = cache / url.rsplit('/', 1)[1]
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha:
        return dest
    cache.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + '.part')
    print(f'download {url}', flush=True)
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, 'wb') as f:
        shutil.copyfileobj(r, f, 1 << 20)
    got = hashlib.sha256(tmp.read_bytes()).hexdigest()
    if got != sha:
        tmp.unlink()
        sys.exit(f'{url}: sha256 {got}, pinned {sha}')
    tmp.replace(dest)
    return dest


def tool_env():
    env = dict(os.environ)
    if os.name == 'nt':
        if not (MSYS_BIN / 'clang.exe').is_file():
            sys.exit(f'{MSYS_BIN} has no clang.exe: install MSYS2 UCRT64 clang, cmake and ninja')
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
        env['CC'] = 'clang'
    else:
        env.setdefault('CC', shutil.which('clang') or 'cc')
    for t in ('cmake', 'ninja'):
        if not shutil.which(t, path=env['PATH']):
            sys.exit(f'{t} is needed to build libarchive')
    return env


def run(cmd, env):
    print('+ ' + ' '.join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], env=env, check=True)


def cm(path):
    return path.as_posix()


def cmake(src, build, prefix, env, *opts, target=None):
    run(['cmake', '-S', cm(src), '-B', cm(build), '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=MinSizeRel',
         '-DCMAKE_POSITION_INDEPENDENT_CODE=ON', f'-DCMAKE_INSTALL_PREFIX={cm(prefix)}',
         f'-DCMAKE_PREFIX_PATH={cm(prefix)}', *opts], env)
    run(['cmake', '--build', cm(build)] + (['--target', target] if target else []), env)


def libarchive_options(prefix, windows):
    lib, inc = prefix / 'lib', cm(prefix / 'include')
    flags = '-s' if windows else '-Wl,--exclude-libs,ALL -s'
    return ['-DBUILD_SHARED_LIBS=ON', *(f'-DENABLE_{o}=OFF' for o in OFF), '-DENABLE_ZLIB=ON', '-DENABLE_LZMA=ON',
            '-DENABLE_BZip2=ON', '-DENABLE_ZSTD=ON', f'-DZLIB_LIBRARY={cm(lib / "libz.a")}', f'-DZLIB_INCLUDE_DIR={inc}',
            f'-DLIBLZMA_LIBRARY={cm(lib / "liblzma.a")}', f'-DLIBLZMA_INCLUDE_DIR={inc}',
            f'-DBZIP2_LIBRARY_RELEASE={cm(lib / "libbz2.a")}', f'-DBZIP2_INCLUDE_DIR={inc}',
            f'-DZSTD_LIBRARY={cm(lib / "libzstd.a")}', f'-DZSTD_INCLUDE_DIR={inc}', '-DCMAKE_C_FLAGS=-DLZMA_API_STATIC',
            f'-DCMAKE_SHARED_LINKER_FLAGS={flags}']


def build(out, work, cache):
    out, work = Path(out), Path(work)
    stamp = out / 'build-id.txt'
    if (out / LIB_NAME).is_file() and stamp.is_file() and stamp.read_text().strip() == build_id():
        print(f'{out / LIB_NAME}: up to date ({build_id()})')
        return out / LIB_NAME
    env = tool_env()
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    src = {}
    for name in PINS:
        with tarfile.open(fetch(name, cache)) as t:
            t.extractall(work, filter='data')
        src[name] = work / PINS[name][2]
    prefix = work / 'prefix'
    lib = prefix / 'lib'
    (src['bzip2'] / 'CMakeLists.txt').write_text(BZIP2_CMAKE, encoding='utf-8')
    cmake(src['bzip2'], work / 'b-bzip2', prefix, env)
    run(['cmake', '--install', cm(work / 'b-bzip2')], env)
    cmake(src['zlib'], work / 'b-zlib', prefix, env, '-DZLIB_BUILD_EXAMPLES=OFF', target='zlibstatic')
    zlib_a = next(p for p in (work / 'b-zlib').iterdir() if p.name in ('libz.a', 'libzlibstatic.a', 'libzlib.a'))
    lib.mkdir(parents=True, exist_ok=True)
    (prefix / 'include').mkdir(parents=True, exist_ok=True)
    shutil.copy2(zlib_a, lib / 'libz.a')
    for h in ('zlib.h',):
        shutil.copy2(src['zlib'] / h, prefix / 'include' / h)
    shutil.copy2(work / 'b-zlib' / 'zconf.h', prefix / 'include' / 'zconf.h')
    cmake(src['xz'], work / 'b-xz', prefix, env, '-DBUILD_SHARED_LIBS=OFF', '-DXZ_NLS=OFF', '-DXZ_DOC=OFF',
          *(f'-DXZ_TOOL_{t}=OFF' for t in ('XZ', 'XZDEC', 'LZMADEC', 'LZMAINFO', 'SCRIPTS', 'SYMLINKS',
                                           'SYMLINKS_LZMA')))
    run(['cmake', '--install', cm(work / 'b-xz')], env)
    cmake(src['zstd'] / 'build' / 'cmake', work / 'b-zstd', prefix, env, '-DZSTD_BUILD_SHARED=OFF',
          '-DZSTD_BUILD_PROGRAMS=OFF', '-DZSTD_BUILD_TESTS=OFF', '-DZSTD_LEGACY_SUPPORT=OFF')
    run(['cmake', '--install', cm(work / 'b-zstd')], env)
    cmake(src['libarchive'], work / 'b-libarchive', prefix, env, *libarchive_options(prefix, os.name == 'nt'),
          target='archive')
    made = (work / 'b-libarchive' / 'bin' / 'libarchive.dll' if os.name == 'nt' else
            (work / 'b-libarchive' / 'libarchive' / 'libarchive.so.13').resolve())
    config = (work / 'b-libarchive' / 'config.h').read_text(encoding='utf-8', errors='replace')
    missing = [h for h in ('HAVE_ZLIB_H', 'HAVE_LZMA_H', 'HAVE_BZLIB_H', 'HAVE_ZSTD_H') if f'#define {h} 1' not in config]
    if missing:
        sys.exit(f'libarchive was configured without {", ".join(missing)}')
    shutil.rmtree(out, ignore_errors=True)
    (out / 'licenses').mkdir(parents=True)
    shutil.copy2(made, out / LIB_NAME)
    for name, text in LICENCES.items():
        shutil.copy2(src[name] / text, out / 'licenses' / f'{name}.txt')
    check(out / LIB_NAME)
    stamp.write_text(build_id() + '\n', encoding='utf-8')
    print(f'{out / LIB_NAME}: {(out / LIB_NAME).stat().st_size:,} bytes ({build_id()})')
    return out / LIB_NAME


def check(path):
    lib = ctypes.CDLL(str(Path(path).resolve()))
    lib.archive_version_details.restype = ctypes.c_char_p
    details = lib.archive_version_details().decode()
    for need in ('zlib', 'liblzma', 'bz2lib', 'libzstd'):
        if need not in details:
            sys.exit(f'{path}: {details}: no {need}')
    print(details)
    if os.name == 'nt':
        r = subprocess.run([str(MSYS_BIN / 'objdump.exe'), '-p', str(path)], capture_output=True, text=True)
        dlls = [ln.split(':', 1)[1].strip() for ln in r.stdout.splitlines() if 'DLL Name:' in ln]
        extra = [d for d in dlls if d.lower() not in WINDOWS_DLLS and not d.lower().startswith('api-ms-win-')]
        if r.returncode or not dlls or extra:
            sys.exit(f'{path} imports {", ".join(extra) or "nothing readable"}: it must import Windows\' own DLLs only')
    else:
        r = subprocess.run(['ldd', str(path)], capture_output=True, text=True)
        extra = [ln.split()[0] for ln in r.stdout.splitlines()
                 if ln.strip() and not ln.strip().startswith(('linux-vdso', 'libc.so', '/lib64/ld-linux'))]
        if extra:
            sys.exit(f'{path} needs {", ".join(extra)}: it must need the C library only')


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--out', type=Path, default=ROOT / 'build' / 'libarchive', help='where the library goes')
    ap.add_argument('--work', type=Path, default=ROOT / 'build' / 'libarchive-work', help='the build folder')
    ap.add_argument('--cache', type=Path, default=ROOT / 'build' / 'dl', help='where the source archives are kept')
    a = ap.parse_args()
    build(a.out, a.work, a.cache)


if __name__ == '__main__':
    main()
