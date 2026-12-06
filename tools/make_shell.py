import argparse
import gzip
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import electron_pin  # noqa: E402

DESCRIPTION = ('Build the Electron shell of a release for one platform: the official Electron zip of the version '
               'tools/electron_pin.py pins, checked against its SHA-256, with only the en-US, pt-BR, ru and zh-CN '
               'locales, its binary renamed, shell.json, interface.txt and the launcher entry (resources/app) added, and '
               'packed so that the same input always gives the same bytes. Prints the file name, size, sha256 and id.')
STAMP = (1980, 1, 1, 0, 0, 0)
STAMP_EPOCH = 315532800
SHELL_FORMAT = 1
NODE_MARKER = b'Node.js'
EXTRA = ('shell.json', 'interface.txt')
ENTRY_DIR = ROOT / 'launcher-electron' / 'shell-entry'
ENTRY_FILES = ('main.js', 'package.json')
ENTRY_PREFIX = 'resources/app/'
ENTRY_NAMES = tuple(ENTRY_PREFIX + n for n in ENTRY_FILES)
OVERRIDES_ENTRY = 'resources/app.asar'
ELECTRON_SOURCES = ROOT / 'launcher-electron' / 'src'
ELECTRON_DIST = ROOT / 'launcher-electron' / 'dist'
DIST_ASSETS = ('index.html', 'style.css')
BUILD_ID = 'build-id.txt'
APP_ELECTRON = 'electron'
STUB_SOURCE = ROOT / 'launcher' / 'native' / 'nx2saria.c'
STUB_NAME = 'stub/NX2Saria.exe'
STUB_VERSION = 'stub/stub-version.txt'


class ShellError(Exception):
    pass


def keep(name):
    parts = PurePosixPath(name).parts
    if parts[0] == 'locales' and len(parts) == 2:
        return PurePosixPath(parts[1]).stem in electron_pin.KEEP_LOCALES and parts[1].endswith('.pak')
    return True


def plain(name):
    p = PurePosixPath(name)
    return not (p.is_absolute() or '..' in p.parts or '\\' in name or not p.parts)


def source_members(zf, platform):
    p = electron_pin.pin(platform)
    members = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        if not plain(info.filename):
            raise ShellError(f'{p.zip_name}: the entry {info.filename!r} is not a plain relative path')
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind and kind != stat.S_IFREG:
            raise ShellError(f'{p.zip_name}: the entry {info.filename!r} is not a regular file')
        if info.filename == OVERRIDES_ENTRY:
            raise ShellError(f'{p.zip_name}: {OVERRIDES_ENTRY} would be loaded instead of the launcher entry')
        if info.filename in members or info.filename in EXTRA or info.filename.startswith(ENTRY_PREFIX):
            raise ShellError(f'{p.zip_name}: the entry {info.filename!r} appears twice or is a name the shell adds')
        if keep(info.filename):
            members[info.filename] = info
    for need in (p.source_binary, *electron_pin.NOTICE_FILES, 'version'):
        if need not in members:
            raise ShellError(f'{p.zip_name} holds no {need}')
    if zf.read('version').decode('utf-8').strip() != electron_pin.VERSION:
        raise ShellError(f'{p.zip_name} is Electron {zf.read("version").decode("utf-8").strip()}, '
                         f'not {electron_pin.VERSION}')
    if NODE_MARKER not in zf.read('LICENSES.chromium.html'):
        raise ShellError(f'{p.zip_name}: LICENSES.chromium.html carries no Node.js notice')
    locales = sorted(PurePosixPath(n).stem for n in members if n.startswith('locales/'))
    if locales != sorted(electron_pin.KEEP_LOCALES):
        raise ShellError(f'{p.zip_name}: the locales {locales} are not {sorted(electron_pin.KEEP_LOCALES)}')
    return members


def shell_json(platform, source_sha256):
    p = electron_pin.pin(platform)
    data = {'arch': p.arch, 'binary': p.binary, 'chromium': electron_pin.CHROMIUM, 'electron': electron_pin.VERSION,
            'format': SHELL_FORMAT,
            'interface': electron_pin.INTERFACE, 'locales': sorted(electron_pin.KEEP_LOCALES), 'node': electron_pin.NODE,
            'platform': p.platform, 'revision': electron_pin.REVISION, 'source': {'name': p.zip_name, 'sha256': source_sha256}}
    return (json.dumps(data, indent=1, sort_keys=True) + '\n').encode('utf-8')


def interface_txt():
    return f'{electron_pin.INTERFACE}\n'.encode('utf-8')


def plan(zf, platform, source_sha256):
    p = electron_pin.pin(platform)
    members = source_members(zf, platform)
    entries = {}
    for name, info in members.items():
        out = p.binary if name == p.source_binary else name
        executable = bool((info.external_attr >> 16) & 0o100) or name == p.source_binary
        entries[out] = (executable, info)
    entries['shell.json'] = (False, shell_json(platform, source_sha256))
    entries['interface.txt'] = (False, interface_txt())
    for name in ENTRY_FILES:
        entries[ENTRY_PREFIX + name] = (False, (ENTRY_DIR / name).read_bytes())
    return sorted(entries.items(), key=lambda kv: kv[0].encode('utf-8'))


def opened(zf, item):
    return io.BytesIO(item) if isinstance(item, bytes) else zf.open(item)


def size_of(item):
    return len(item) if isinstance(item, bytes) else item.file_size


def write_zip(dest, zf, entries):
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        for name, (executable, item) in entries:
            info = zipfile.ZipInfo(name, STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
            with opened(zf, item) as src, out.open(info, 'w', force_zip64=size_of(item) > (1 << 30)) as f:
                shutil.copyfileobj(src, f, 1 << 20)


def write_targz(dest, zf, entries):
    with open(dest, 'wb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=9, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode='w', format=tarfile.USTAR_FORMAT) as tar:
                for name, (executable, item) in entries:
                    info = tarfile.TarInfo(name)
                    info.size = size_of(item)
                    info.mtime = STAMP_EPOCH
                    info.mode = 0o755 if executable else 0o644
                    info.uid = info.gid = 0
                    info.uname = info.gname = ''
                    with opened(zf, item) as src:
                        tar.addfile(info, src)


def sha256_file(path):
    return electron_pin.sha256_file(path)


def build(electron_zip, platform, out_dir):
    electron_zip = Path(electron_zip)
    electron_pin.verify(electron_zip, platform)
    return pack(electron_zip, platform, out_dir, electron_pin.sha256_file(electron_zip))


def pack(electron_zip, platform, out_dir, source_sha256):
    p = electron_pin.pin(platform)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / electron_pin.shell_name(platform)
    part = dest.with_name(dest.name + '.part')
    with zipfile.ZipFile(electron_zip) as zf:
        entries = plan(zf, platform, source_sha256)
        try:
            (write_zip if p.format == 'zip' else write_targz)(part, zf, entries)
            os.replace(part, dest)
        finally:
            part.unlink(missing_ok=True)
    return dest


def member_names(path):
    path = Path(path)
    if path.name.endswith('.zip'):
        with zipfile.ZipFile(path) as z:
            return [i.filename for i in z.infolist()]
    with tarfile.open(path, 'r:gz') as t:
        return [m.name for m in t.getmembers()]


def read_member(path, name):
    path = Path(path)
    if path.name.endswith('.zip'):
        with zipfile.ZipFile(path) as z:
            return z.read(name)
    with tarfile.open(path, 'r:gz') as t:
        return t.extractfile(name).read()


def read_shell_json(path):
    return json.loads(read_member(path, 'shell.json'))


def manifest_entry(path):
    path = Path(path)
    info = read_shell_json(path)
    digest = sha256_file(path)
    return {'name': path.name, 'size': path.stat().st_size, 'sha256': digest, 'id': digest[:16],
            'electron': info['electron'], 'platform': info['platform'], 'arch': info['arch'],
            'interface': info['interface'], 'format': 'zip' if path.name.endswith('.zip') else 'tar.gz'}


def problems(path):
    path = Path(path)
    name = path.name
    bad = []
    try:
        names = member_names(path)
        info = read_shell_json(path)
        version = read_member(path, 'version').decode('utf-8').strip() if 'version' in names else ''
        interface = read_member(path, 'interface.txt').decode('utf-8').strip() if 'interface.txt' in names else ''
        notice = read_member(path, 'LICENSES.chromium.html') if 'LICENSES.chromium.html' in names else b''
    except (OSError, KeyError, ValueError, tarfile.TarError, zipfile.BadZipFile, AttributeError) as e:
        return [f'{name}: cannot be read as a shell ({e.__class__.__name__}: {e})']
    for need in (*electron_pin.NOTICE_FILES, *EXTRA, *ENTRY_NAMES):
        if need not in names:
            bad.append(f'{name}: no {need}')
    if OVERRIDES_ENTRY in names:
        bad.append(f'{name}: {OVERRIDES_ENTRY} would be loaded instead of the launcher entry')
    if names != sorted(names, key=lambda n: n.encode('utf-8')) or len(set(names)) != len(names):
        bad.append(f'{name}: its entries are not unique and in sorted order')
    in_locales = [n for n in names if n.startswith('locales/')]
    locales = sorted(PurePosixPath(n).name for n in in_locales)
    if locales != sorted(f'{n}.pak' for n in electron_pin.KEEP_LOCALES):
        bad.append(f'{name}: its locales are {locales}, not {sorted(electron_pin.KEEP_LOCALES)}')
    if info.get('electron') != electron_pin.VERSION or version != electron_pin.VERSION:
        bad.append(f'{name}: shell.json says Electron {info.get("electron")!r} and `version` {version!r}, '
                   f'the pin {electron_pin.VERSION!r}')
    if interface != str(info.get('interface')):
        bad.append(f'{name}: interface.txt says {interface!r}, shell.json {info.get("interface")!r}')
    if info.get('binary') not in names:
        bad.append(f'{name}: its binary {info.get("binary")!r} is not in the archive')
    if NODE_MARKER not in notice:
        bad.append(f'{name}: LICENSES.chromium.html carries no Node.js notice')
    return bad


def refusals(shell, platform):
    shell = Path(shell)
    bad = problems(shell)
    if shell.name != electron_pin.shell_name(platform):
        bad.append(f'{shell.name} is not the shell of {platform}: {electron_pin.shell_name(platform)}')
    elif not bad and read_shell_json(shell)['platform'] != platform:
        bad.append(f'{shell.name} holds a shell for {read_shell_json(shell)["platform"]}, not {platform}')
    return bad


def attach(shell, platform, out_dir):
    shell = Path(shell)
    bad = refusals(shell, platform)
    if bad:
        raise SystemExit('the Electron shell is refused:\n  ' + '\n  '.join(bad))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if shell.resolve() != (out_dir / shell.name).resolve():
        shutil.copyfile(shell, out_dir / shell.name)
    return manifest_entry(out_dir / shell.name)


def dist_names():
    compiled = [f'{p.stem}.js' for p in ELECTRON_SOURCES.glob('*.ts')]
    return sorted([*compiled, *DIST_ASSETS, BUILD_ID])


def head_build():
    r = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', '--short=8', 'HEAD'], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ''


def dist_problems(dist):
    dist = Path(dist)
    how = 'build it with npm ci and npm run build in launcher-electron'
    if not dist.is_dir():
        return [f'{dist}: no compiled Electron interface ({how})']
    present = {p.relative_to(dist).as_posix() for p in dist.rglob('*') if p.is_file()}
    want = set(dist_names())
    bad = [f'{dist}: no {n} ({how})' for n in sorted(want - present)]
    bad += [f'{dist}: {n} is not a file of this checkout\'s interface ({how})' for n in sorted(present - want)]
    head = head_build()
    if head and BUILD_ID in present:
        built = (dist / BUILD_ID).read_text(encoding='utf-8', errors='replace').strip()
        if built != head:
            bad.append(f'{dist}: built from {built!r}, this checkout is at {head} ({how})')
    return bad


def app_files(dist):
    dist = Path(dist)
    files = [(f'{APP_ELECTRON}/{n}', (dist / n).read_bytes()) for n in dist_names()]
    files.append((f'{APP_ELECTRON}/shell-accepts.txt', interface_txt()))
    return files


def stub_revision():
    found = re.findall(r'^#define STUB_REVISION ([1-9]\d*)$', STUB_SOURCE.read_text(encoding='utf-8'), re.M)
    if len(found) != 1:
        raise ShellError(f'{STUB_SOURCE.name} does not define STUB_REVISION once as a whole number')
    return int(found[0])


def stub_files(stub):
    return [(STUB_NAME, Path(stub).read_bytes()), (STUB_VERSION, f'{stub_revision()}\n'.encode('utf-8'))]


def main(argv=None):
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--platform', choices=sorted(electron_pin.PINS), required=True)
    ap.add_argument('--electron-zip', type=Path, metavar='ZIP',
                    help="the official Electron zip from disk instead of downloading it; it is checked against the pin")
    ap.add_argument('--cache', type=Path, default=ROOT / 'build' / 'electron', help='where the download is kept')
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args(argv)
    try:
        src = electron_pin.resolve(a.electron_zip, a.cache, a.platform)
        dest = build(src, a.platform, a.out)
        bad = problems(dest)
        if bad:
            raise ShellError('\n'.join(bad))
    except ShellError as e:
        print(f'::error::{e}')
        return 1
    e = manifest_entry(dest)
    print(f'{e["name"]}  {e["size"]} bytes  sha256 {e["sha256"]}  id {e["id"]}  '
          f'(Electron {e["electron"]}, {e["platform"]}-{e["arch"]}, interface {e["interface"]}, {e["format"]})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
