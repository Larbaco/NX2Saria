import ctypes
import ctypes.util
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from collections import namedtuple
from pathlib import Path

from . import net

MAX_ENTRIES = 20000
MAX_TOTAL = 8 << 30
MAX_RATIO = 50
RATIO_FLOOR = 64 << 20
MAX_DEPTH = 32
MAX_NAME = 255
TAR_TIMEOUT = 900
PROGRAMS = frozenset((
    '.exe', '.dll', '.so', '.dylib', '.bat', '.cmd', '.com', '.scr', '.msi', '.ps1', '.psm1', '.vbs', '.wsf', '.sh',
    '.bash', '.py', '.pyw', '.jar', '.appimage', '.lnk', '.url', '.desktop', '.reg'))
WINDOWS_DEVICES = frozenset(('CON', 'PRN', 'AUX', 'NUL', *(f'{d}{n}' for d in ('COM', 'LPT') for n in '123456789¹²³')))

Entry = namedtuple('Entry', 'name size kind')
Unpacked = namedtuple('Unpacked', 'files size left_out')


class ArchiveError(Exception):
    pass


def windows_name_problem(name):
    if name.split('.')[0].rstrip(' ').upper() in WINDOWS_DEVICES:
        return 'Windows keeps that name for a device'
    if name != name.rstrip('. '):
        return 'Windows drops a dot or a space at the end of a name'
    bad = sorted({c for c in name if c in '<>:"|?*' or ord(c) < 32})
    if bad:
        return 'Windows allows no ' + ' '.join(c if ord(c) >= 32 else f'control character {ord(c)}' for c in bad) + ' in a name'
    return ''


def is_program(name):
    return Path(name.replace('\\', '/').rstrip('/')).suffix.lower() in PROGRAMS


def check_names(names, windows=None):
    if windows is None:
        windows = os.name == 'nt'
    seen = {}
    for n in names:
        p = n.replace('\\', '/')
        if p.startswith('/') or re.match(r'^[A-Za-z]:', p) or '..' in p.split('/'):
            raise ArchiveError(f'it holds a file outside its own folder ({n})')
        parts = [s for s in p.split('/') if s and s != '.']
        if len(parts) > MAX_DEPTH:
            raise ArchiveError(f'it holds a file {len(parts)} folders deep, more than {MAX_DEPTH} ({n})')
        for part in parts:
            if len(part.encode('utf-8', 'surrogateescape')) > MAX_NAME:
                raise ArchiveError(f'it holds a name longer than {MAX_NAME} bytes ({n})')
            why = windows_name_problem(part) if windows else ''
            if why:
                raise ArchiveError(f'it holds a file Windows cannot keep under its name ({n}): {why}')
        if windows and parts:
            key = '/'.join(parts).casefold()
            other = seen.setdefault(key, n)
            if other.replace('\\', '/').strip('/') != p.strip('/'):
                raise ArchiveError(f'it holds two files whose names differ only in capitals ({other}, {n}): '
                                   'Windows would keep only one')


def check_entries(entries, archive_size, windows=None):
    if len(entries) > MAX_ENTRIES:
        raise ArchiveError(f'it holds {len(entries):,} files and folders, more than the {MAX_ENTRIES:,} a mod may have')
    for e in entries:
        if e.kind == 'link':
            raise ArchiveError(f'it holds a link ({e.name}), which a mod has no use for')
        if e.kind != 'file' and e.kind != 'dir':
            raise ArchiveError(f'it holds a special file ({e.name}), which a mod has no use for')
    if not any(e.kind == 'file' for e in entries):
        raise ArchiveError('it holds no files, or none the launcher can read')
    check_names([e.name for e in entries], windows)
    total = sum(e.size for e in entries if e.kind == 'file')
    if total > MAX_TOTAL:
        raise ArchiveError(f'its files would take {total / 1e9:,.1f} GB, more than the {MAX_TOTAL / 1e9:,.1f} GB a mod '
                           'may take')
    if total > RATIO_FLOOR and total > MAX_RATIO * max(1, archive_size):
        raise ArchiveError(f'its files would take {total / 1e6:,.0f} MB from {archive_size / 1e6:,.1f} MB, more than '
                           f'{MAX_RATIO} times its size: no mod packs that tightly')
    return total


def _zip_kind(info):
    if info.is_dir():
        return 'dir'
    mode = (info.external_attr >> 16) & 0xFFFF
    kind = stat.S_IFMT(mode)
    if not mode or kind == 0 or kind == stat.S_IFREG:
        return 'file'
    if kind == stat.S_IFDIR:
        return 'dir'
    if kind == stat.S_IFLNK:
        return 'link'
    return 'other'


def _inside(dest, name):
    parts = [s for s in name.replace('\\', '/').split('/') if s and s != '.']
    target = dest.joinpath(*parts) if parts else dest
    if os.path.commonpath([os.path.abspath(dest), os.path.abspath(target)]) != os.path.abspath(dest):
        raise ArchiveError(f'it holds a file outside its own folder ({name})')
    return target


def _unzip(archive, dest, windows):
    try:
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            entries = [Entry(i.filename, i.file_size, _zip_kind(i)) for i in infos]
            total = check_entries(entries, archive.stat().st_size, windows)
            full = net.space_problem(dest, total, 'its files')
            if full:
                raise ArchiveError(full)
            left, files, size = [], 0, 0
            for i in infos:
                target = _inside(dest, i.filename)
                if i.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if is_program(i.filename):
                    left.append(i.filename)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(target, 'wb') as out:
                    while True:
                        b = src.read(1 << 20)
                        if not b:
                            break
                        size += len(b)
                        if size > total:
                            raise ArchiveError('it holds more than its list says')
                        out.write(b)
                files += 1
            return Unpacked(files, size, left)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zipfile.LargeZipFile) as e:
        raise ArchiveError(f'it is not a zip file the launcher can read ({e})')


def tar_tool():
    if os.name == 'nt':
        t = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'tar.exe'
        return str(t) if t.is_file() else None
    return shutil.which('bsdtar')


LIST_LINE = re.compile(r'^(?P<mode>\S)\S{9}\S*\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+\S+\s+\d+\s+\S+\s(?P<rest>.*)$')
LIST_KINDS = {'-': 'file', 'd': 'dir', 'l': 'link', 'h': 'link'}


def _tar_entries(tool, archive, run):
    names = run([tool, '-tf', str(archive)]).splitlines()
    lines = run([tool, '-tvf', str(archive)]).splitlines()
    if len(lines) != len(names):
        raise ArchiveError(f'its list could not be read ({len(names)} names, {len(lines)} lines)')
    entries = []
    for n, line in zip(names, lines):
        m = LIST_LINE.match(line)
        if not m:
            raise ArchiveError(f'its list could not be read ({line[:120]})')
        kind = LIST_KINDS.get(m['mode'], 'other')
        if kind == 'file' and ' link to ' in m['rest']:
            kind = 'link'
        entries.append(Entry(n, int(m['size']), kind))
    return entries


def _walk_check(dest, total):
    files, size, n = [], 0, 0
    for root, dirs, names in os.walk(dest):
        for d in list(dirs):
            p = Path(root) / d
            if not stat.S_ISDIR(os.lstat(p).st_mode):
                raise ArchiveError(f'it put a link where a folder was ({p.relative_to(dest).as_posix()})')
        for name in names:
            p = Path(root) / name
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                raise ArchiveError(f'it put a link or a special file in its folder ({p.relative_to(dest).as_posix()})')
            files.append(p)
            size += st.st_size
        n += len(dirs) + len(names)
    if n > MAX_ENTRIES or size > max(total, 0) + (1 << 20):
        raise ArchiveError('it holds more than its list says')
    return files, size


def _untar(archive, dest, windows, tool):
    flags = {'creationflags': 0x08000000} if os.name == 'nt' else {}

    def run(cmd, what='read'):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=TAR_TIMEOUT, **flags)
        except subprocess.TimeoutExpired:
            raise ArchiveError(f'it could not be {what} in {TAR_TIMEOUT // 60} minutes: unpack it yourself into a '
                               'folder of the mods folder')
        if r.returncode:
            raise ArchiveError(f'it could not be {what} ({r.stderr.strip()[:200] or "tar " + str(r.returncode)}): '
                               'unpack it yourself into a folder of the mods folder')
        return r.stdout

    entries = _tar_entries(tool, archive, run)
    total = check_entries(entries, archive.stat().st_size, windows)
    full = net.space_problem(dest, total, 'its files')
    if full:
        raise ArchiveError(full)
    run([tool, '-xf', str(archive), '-C', str(dest)], 'unpacked')
    files, size = _walk_check(dest, total)
    left = []
    for p in files:
        rel = p.relative_to(dest).as_posix()
        if is_program(rel):
            p.unlink()
            left.append(rel)
        elif os.name != 'nt':
            os.chmod(p, 0o644)
    return Unpacked(len(files) - len(left), size, left)


LA_OK, LA_EOF, LA_WARN = 0, 1, -20
LA_KINDS = {0o100000: 'file', 0o040000: 'dir', 0o120000: 'link'}
LIBARCHIVE_NAMES = ('libarchive.dll', 'archive.dll') if os.name == 'nt' else ('libarchive.so.13', 'libarchive.so')
_lib = None


def _bind(lib):
    vp, cp, i64 = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int64
    for name, res, args in (
            ('archive_read_new', vp, []), ('archive_read_free', ctypes.c_int, [vp]),
            ('archive_read_support_filter_all', ctypes.c_int, [vp]),
            ('archive_read_support_format_7zip', ctypes.c_int, [vp]),
            ('archive_read_support_format_rar', ctypes.c_int, [vp]),
            ('archive_read_support_format_rar5', ctypes.c_int, [vp]),
            ('archive_read_open_filename', ctypes.c_int, [vp, cp, ctypes.c_size_t]),
            ('archive_read_open_filename_w', ctypes.c_int, [vp, ctypes.c_wchar_p, ctypes.c_size_t]),
            ('archive_read_next_header', ctypes.c_int, [vp, ctypes.POINTER(vp)]),
            ('archive_read_data', ctypes.c_ssize_t, [vp, vp, ctypes.c_size_t]),
            ('archive_read_data_skip', ctypes.c_int, [vp]), ('archive_error_string', cp, [vp]),
            ('archive_entry_pathname_utf8', cp, [vp]), ('archive_entry_pathname', cp, [vp]),
            ('archive_entry_filetype', ctypes.c_uint, [vp]), ('archive_entry_hardlink', cp, [vp]),
            ('archive_entry_size', i64, [vp]), ('archive_entry_size_is_set', ctypes.c_int, [vp]),
            ('archive_entry_is_encrypted', ctypes.c_int, [vp])):
        if name == 'archive_read_open_filename_w' and os.name != 'nt':
            continue
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args
    return lib


def libarchive_candidates():
    here = [Path(sys.executable).parent, Path(sys.prefix) / 'lib', Path(sys.prefix) / 'DLLs']
    found = [str(d / n) for d in here for n in LIBARCHIVE_NAMES if (d / n).is_file()]
    system = ctypes.util.find_library('archive')
    return found + ([system] if system else [])


def libarchive():
    global _lib
    if _lib is None:
        _lib = False
        for path in libarchive_candidates():
            try:
                _lib = _bind(ctypes.CDLL(path))
                break
            except (OSError, AttributeError):
                continue
    return _lib or None


class _Reader:
    def __init__(self, lib, archive):
        self.lib, self.a = lib, lib.archive_read_new()
        if not self.a:
            raise ArchiveError('the archive reader could not start')
        for f in (lib.archive_read_support_filter_all, lib.archive_read_support_format_7zip,
                  lib.archive_read_support_format_rar, lib.archive_read_support_format_rar5):
            f(self.a)
        r = (lib.archive_read_open_filename_w(self.a, str(archive), 1 << 16) if os.name == 'nt' else
             lib.archive_read_open_filename(self.a, os.fsencode(archive), 1 << 16))
        if r != LA_OK:
            self.fail('it could not be opened')

    def fail(self, what):
        msg = (self.lib.archive_error_string(self.a) or b'').decode('utf-8', 'replace').strip()
        raise ArchiveError(f'{what} ({msg[:200] or "no reason given"}): unpack it yourself into a folder of the mods '
                           'folder')

    def entries(self):
        e = ctypes.c_void_p()
        while True:
            r = self.lib.archive_read_next_header(self.a, ctypes.byref(e))
            if r == LA_EOF:
                return
            if r not in (LA_OK, LA_WARN):
                self.fail('it could not be read')
            lib = self.lib
            raw = lib.archive_entry_pathname_utf8(e) or lib.archive_entry_pathname(e) or b''
            name = raw.decode('utf-8', 'surrogateescape')
            kind = LA_KINDS.get(lib.archive_entry_filetype(e) & 0o170000, 'other')
            if lib.archive_entry_hardlink(e):
                kind = 'link'
            size = lib.archive_entry_size(e) if lib.archive_entry_size_is_set(e) else -1
            if lib.archive_entry_is_encrypted(e):
                raise ArchiveError(f'it is locked with a password ({name})')
            yield Entry(name, size, kind)

    def copy(self, out, budget):
        buf = ctypes.create_string_buffer(1 << 20)
        n = 0
        while True:
            got = self.lib.archive_read_data(self.a, buf, len(buf))
            if got < 0:
                self.fail('it could not be unpacked')
            if not got:
                return n
            n += got
            if n > budget:
                raise ArchiveError('it holds more than its list says')
            out.write(buf.raw[:got])

    def skip(self):
        self.lib.archive_read_data_skip(self.a)

    def close(self):
        if self.a:
            self.lib.archive_read_free(self.a)
            self.a = None


def _unarchive(archive, dest, windows, lib):
    r = _Reader(lib, archive)
    try:
        entries = [e for e in r.entries()]
    finally:
        r.close()
    declared = [e._replace(size=max(0, e.size)) for e in entries]
    total = check_entries(declared, archive.stat().st_size, windows)
    budget = total if all(e.size >= 0 for e in entries if e.kind == 'file') else MAX_TOTAL
    full = net.space_problem(dest, total, 'its files')
    if full:
        raise ArchiveError(full)
    r = _Reader(lib, archive)
    left, files, size = [], 0, 0
    try:
        for k, e in enumerate(r.entries()):
            if k >= len(entries) or e.name != entries[k].name or e.kind != entries[k].kind:
                raise ArchiveError('it reads differently the second time')
            target = _inside(dest, e.name)
            if e.kind == 'dir':
                target.mkdir(parents=True, exist_ok=True)
                continue
            if is_program(e.name):
                left.append(e.name)
                r.skip()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, 'wb') as out:
                size += r.copy(out, budget - size)
            files += 1
    finally:
        r.close()
    if size > RATIO_FLOOR and size > MAX_RATIO * max(1, archive.stat().st_size):
        raise ArchiveError(f'its files took {size / 1e6:,.0f} MB from {archive.stat().st_size / 1e6:,.1f} MB, more than '
                           f'{MAX_RATIO} times its size: no mod packs that tightly')
    return Unpacked(files, size, left)


def unpack(archive, dest, windows=None, tool=None):
    archive, dest = Path(archive), Path(dest)
    if windows is None:
        windows = os.name == 'nt'
    dest.mkdir(parents=True)
    try:
        if archive.suffix.lower() == '.zip':
            return _unzip(archive, dest, windows)
        lib = None if tool else libarchive()
        if lib:
            return _unarchive(archive, dest, windows, lib)
        tool = tool or tar_tool()
        if not tool:
            raise ArchiveError(f'this PC has no tool for {archive.suffix} files: unpack it yourself into a folder of '
                               'the mods folder')
        return _untar(archive, dest, windows, tool)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
