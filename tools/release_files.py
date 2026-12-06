import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

DESCRIPTION = ('The checks and the page text of a release that GitHub Actions builds and publishes '
               '(.github/workflows/release.yml).')
TAG = re.compile(r'v(\d+)\.(\d+)\.(\d+)(-rc\.([1-9]\d*))?')
PRERELEASE_LINE = re.compile(r'^[\W_]*pre[-\s\u2010\u2011]?release', re.IGNORECASE)
MANIFESTS = ('NX2Saria-update.json', 'NX2navi-update.json')
LINUX_MANIFEST = 'NX2Saria-update-linux.json'
SUMS = 'SHA256SUMS.txt'
SHELL_ACCEPTS = 'electron/shell-accepts.txt'
STUB_VERSION = 'stub/stub-version.txt'
SHELL_APP_FILES = {'win32': ('electron/main.js', 'stub/NX2Saria.exe', STUB_VERSION), 'linux': ('electron/main.js',)}
SHELL_FORMATS = {'win32': 'zip', 'linux': 'tar.gz'}
SHELL_NAME = re.compile(r'NX2Saria-shell-(win32|linux)-x64-electron(\d+\.\d+\.\d+)-r[1-9]\d*\.(zip|tar\.gz)')
SHELL_KEYS = ('name', 'size', 'sha256', 'id', 'electron', 'platform', 'arch', 'interface', 'format')
SETUP_MAGIC = b'NX2NSET1'
SETUP_TRAILER = 48
SEED_INFO, SEED_ARCHIVE = 'shell-seed/shell.txt', 'shell-seed/shell.zip'
SEED_KEYS = ('id', 'sha256', 'size', 'interface')
DEFAULT_REPO = 'Larbaco/NX2Saria'


class Problem(Exception):
    pass


def text(path):
    return Path(path).read_text(encoding='utf-8').replace('\r\n', '\n')


def version_of(tag):
    m = TAG.fullmatch(tag)
    if not m:
        raise Problem(f'{tag!r} is not a release tag (vX.Y.Z or vX.Y.Z-rc.N)')
    return tag[1:], bool(m.group(4))


def version_key(tag):
    m = TAG.fullmatch(tag)
    if not m:
        raise Problem(f'{tag!r} is not a release tag (vX.Y.Z or vX.Y.Z-rc.N)')
    base = tuple(int(m.group(i)) for i in (1, 2, 3))
    return base + ((0, int(m.group(5))) if m.group(4) else (1, 0))


def check_promote(tag, stable):
    if version_of(tag)[1]:
        raise Problem(f'{tag} is a release candidate: candidates stay pre-releases')
    newest = max((t for t in stable if TAG.fullmatch(t)), key=version_key, default='')
    if newest and version_key(newest) >= version_key(tag):
        raise Problem(f'{newest} is a stable release already, not older than {tag}')
    return [f'{tag} may become the stable release (the newest stable one now: {newest or "none"})']


def check_tag(tag, root):
    ver, rc = version_of(tag)
    root = Path(root)
    found = (root / 'VERSION').read_text(encoding='utf-8').strip()
    if found != ver:
        raise Problem(f'the tag {tag} names {ver}, but VERSION at its commit says {found}')
    notes = root / 'docs' / 'releases' / f'{tag}.md'
    if not notes.is_file() or not text(notes).strip():
        raise Problem(f'{notes.relative_to(root).as_posix()} is missing or empty at the tag\'s commit')
    lines = [n for n, line in enumerate(text(notes).splitlines(), 1) if PRERELEASE_LINE.match(line)]
    if lines and not rc:
        raise Problem(f'{notes.relative_to(root).as_posix()}:{lines[0]}: a pre-release line in the notes of {ver}, '
                      'which has no -rc suffix: the update manifest keeps these notes after the release is made '
                      'stable. The release page says it is a pre-release by itself (docs/releases/README.md)')
    visible = [line.strip() for line in text(notes).splitlines() if line.strip()]
    for line in visible[:6]:
        residue = re.sub(r'\[[^]]+\]\(https?://[^)]+\)', '', line)
        residue = re.sub(r'https?://\S+', '', residue)
        if not re.sub(r'[·|\s]', '', residue):
            raise Problem(f'{notes.relative_to(root).as_posix()}: links must come after the first six non-empty lines')
    return [f'tag {tag}: version {ver}, {"a release candidate" if rc else "no suffix"}, '
            f'notes {notes.relative_to(root).as_posix()} ({len(text(notes).split())} words)']


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def shell_entry(label, manifest, platform):
    e = manifest.get('shell')
    if e is None:
        return None
    if not isinstance(e, dict):
        raise Problem(f'{label} gives its shell as something other than an object')
    name, sha = e.get('name'), e.get('sha256')
    m = SHELL_NAME.fullmatch(name) if isinstance(name, str) else None
    if not m:
        raise Problem(f'{label} names its shell file {name!r}, '
                      f'not NX2Saria-shell-{platform}-x64-electron<version>-r<n>')
    if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha):
        raise Problem(f'{label} gives its shell file no lower-case sha256')
    wanted = {'platform': platform, 'arch': 'x64', 'format': SHELL_FORMATS[platform], 'electron': m.group(2)}
    for key, value in wanted.items():
        if e.get(key) != value:
            raise Problem(f'{label}: the shell {key} is {e.get(key)!r}, {name} says {value!r}')
    if m.group(1) != platform or m.group(3) != SHELL_FORMATS[platform]:
        raise Problem(f'{label} names a shell file for another platform than {platform}: {name}')
    if e.get('id') != sha[:16]:
        raise Problem(f'{label}: the shell id {e.get("id")!r} is not the first 16 characters of its sha256')
    iface = e.get('interface')
    if not isinstance(iface, int) or isinstance(iface, bool) or iface < 1:
        raise Problem(f'{label}: the shell interface {iface!r} is not a whole number from 1')
    return {key: e.get(key) for key in SHELL_KEYS}


def shell_accepts(app_zip):
    try:
        with zipfile.ZipFile(app_zip) as z:
            if SHELL_ACCEPTS not in z.namelist():
                return None
            lines = z.read(SHELL_ACCEPTS).decode('utf-8').replace('\r\n', '\n').split('\n')
    except (zipfile.BadZipFile, UnicodeDecodeError) as e:
        raise Problem(f'{Path(app_zip).name} cannot be read for {SHELL_ACCEPTS}: {e}') from e
    accepts = set()
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if not re.fullmatch(r'[1-9]\d*', line.strip()):
            raise Problem(f'{SHELL_ACCEPTS} in {Path(app_zip).name}, line {n}: '
                          f'{line.strip()!r} is not an interface number')
        accepts.add(int(line.strip()))
    if not accepts:
        raise Problem(f'{SHELL_ACCEPTS} in {Path(app_zip).name} lists no interface')
    return accepts


def check_app_files(label, app_zip, platform):
    try:
        with zipfile.ZipFile(app_zip) as z:
            names = set(z.namelist())
            missing = [n for n in SHELL_APP_FILES[platform] if n not in names]
            if missing:
                raise Problem(f'{label} carries a shell, but {Path(app_zip).name} has no {", ".join(missing)}')
            if STUB_VERSION in SHELL_APP_FILES[platform]:
                revision = z.read(STUB_VERSION).decode('utf-8').strip()
                if not re.fullmatch(r'[1-9]\d*', revision):
                    raise Problem(f'{STUB_VERSION} in {Path(app_zip).name}: {revision!r} is not a stub revision')
    except (zipfile.BadZipFile, UnicodeDecodeError) as e:
        raise Problem(f'{Path(app_zip).name} cannot be read for the shell\'s files: {e}') from e


def check_shell(label, folder, app_name, shell, require):
    if shell is None and require:
        raise Problem(f'{label} carries no shell, and this release must (--require-shell)')
    try:
        accepts = shell_accepts(folder / app_name)
    except Problem:
        if shell is not None:
            raise
        accepts = None
    if shell is None:
        if accepts is not None:
            raise Problem(f'{app_name} lists the shell interfaces it accepts ({SHELL_ACCEPTS}), '
                          f'but {label} carries no shell')
        return f'{label}: no shell (a release without one is updated as before)'
    if accepts is None:
        raise Problem(f'{label} carries a shell, but {app_name} has no {SHELL_ACCEPTS}')
    if shell['interface'] not in accepts:
        raise Problem(f'{label}: the shell has interface {shell["interface"]}, {app_name} accepts {sorted(accepts)}')
    check_app_files(label, folder / app_name, shell['platform'])
    return (f'{label}: shell {shell["id"]} (electron {shell["electron"]}) has interface {shell["interface"]}, '
            f'which {app_name} accepts')


class Window(io.RawIOBase):
    def __init__(self, path, start, size):
        self.file = open(path, 'rb')
        self.start, self.size, self.at = start, size, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.at, io.SEEK_END: self.size}[whence]
        self.at = max(0, min(self.size, base + offset))
        return self.at

    def readinto(self, buffer):
        want = min(len(buffer), self.size - self.at)
        if want <= 0:
            return 0
        self.file.seek(self.start + self.at)
        got = self.file.readinto(memoryview(buffer)[:want])
        self.at += got
        return got

    def close(self):
        self.file.close()
        super().close()


def check_setup_shell(label, setup, ver, shell):
    setup = Path(setup)
    size = setup.stat().st_size
    with open(setup, 'rb') as f:
        if size > SETUP_TRAILER:
            f.seek(size - SETUP_TRAILER)
        trailer = f.read(SETUP_TRAILER)
    if len(trailer) != SETUP_TRAILER or trailer[:8] != SETUP_MAGIC:
        raise Problem(f'{setup.name} is not a Setup: it ends without the NX2NSET1 trailer')
    start, length = int.from_bytes(trailer[8:16], 'little'), int.from_bytes(trailer[16:24], 'little')
    if start + length + SETUP_TRAILER != size:
        raise Problem(f'{setup.name}: its trailer says the payload is {length} bytes at {start}, '
                      f'which is not the end of its {size} bytes')
    says = trailer[24:].rstrip(b'\0').decode('utf-8', 'replace')
    if says != ver:
        raise Problem(f'{setup.name}: its trailer names version {says!r}, the tag {ver}')
    try:
        with io.BufferedReader(Window(setup, start, length)) as window, zipfile.ZipFile(window) as z:
            found = {name: z.getinfo(name) for name in (SEED_INFO, SEED_ARCHIVE) if name in z.namelist()}
            if len(found) != 2:
                raise Problem(f'{label} carries a shell, but {setup.name} embeds none '
                              f'(no {SEED_INFO} and {SEED_ARCHIVE} in its payload)')
            for name, info in found.items():
                if info.compress_type != zipfile.ZIP_STORED:
                    raise Problem(f'{setup.name}: {name} is compressed; the Setup reads it stored')
            lines = z.read(SEED_INFO).decode('ascii').splitlines()
            seed = dict(line.split('=', 1) for line in lines if '=' in line)
            if len(lines) != len(SEED_KEYS) or set(seed) != set(SEED_KEYS):
                raise Problem(f'{setup.name}: {SEED_INFO} does not say {", ".join(SEED_KEYS)}, one per line')
            for key in SEED_KEYS:
                if seed[key] != str(shell[key]):
                    raise Problem(f'{setup.name}: the embedded shell {key} is {seed[key]!r}, '
                                  f'{label} says {str(shell[key])!r}')
            archive = found[SEED_ARCHIVE]
            digest = hashlib.sha256()
            with z.open(archive) as src:
                for block in iter(lambda: src.read(1 << 20), b''):
                    digest.update(block)
    except (zipfile.BadZipFile, UnicodeDecodeError, OSError, ValueError) as e:
        raise Problem(f'{setup.name}: its payload cannot be read for the embedded shell: {e}') from e
    if archive.file_size != shell['size'] or digest.hexdigest() != shell['sha256']:
        raise Problem(f'{setup.name}: the shell it embeds is not the file {shell["name"]} of {label} '
                      '(its size or sha256 differ)')
    return (f'{setup.name}: embeds shell {shell["id"]} ({shell["size"]} bytes, interface {shell["interface"]}), '
            f'the file {label} names')


def check_files(tag, notes, folder, require_shell=False, require_setup_shell=False):
    ver, _ = version_of(tag)
    folder = Path(folder)
    for name in MANIFESTS:
        if not (folder / name).is_file():
            raise Problem(f'{name} is missing')
    raw = [(folder / name).read_bytes() for name in MANIFESTS]
    if raw[0] != raw[1]:
        raise Problem(f'{MANIFESTS[0]} and {MANIFESTS[1]} differ')
    try:
        m = json.loads(raw[0])
    except ValueError as e:
        raise Problem(f'{MANIFESTS[0]} is not JSON: {e}') from e
    if not isinstance(m, dict) or m.get('format') != 1:
        raise Problem(f'{MANIFESTS[0]} is not an update manifest of format 1')
    if m.get('version') != ver:
        raise Problem(f'{MANIFESTS[0]} names version {m.get("version")!r}, the tag {ver}')
    if (m.get('notes') or '').replace('\r\n', '\n') != text(notes):
        raise Problem(f'the notes in {MANIFESTS[0]} are not {notes} of the tag\'s commit')
    want = {}
    for key in ('setup', 'app', 'runtime'):
        e = m.get(key)
        if not isinstance(e, dict) or not isinstance(e.get('name'), str) or Path(e['name']).name != e['name']:
            raise Problem(f'{MANIFESTS[0]} gives no plain file name for its {key} file')
        if e['name'] in want:
            raise Problem(f'{MANIFESTS[0]} names {e["name"]} for two files')
        want[e['name']] = (key, e.get('size'), e.get('sha256'))
    expect_app = f'NX2Saria-app-{ver}.zip'
    expect = {f'NX2Saria-Setup-{ver}.exe': 'setup', expect_app: 'app'}
    for name, key in expect.items():
        if want.get(name, (None,))[0] != key:
            raise Problem(f'{MANIFESTS[0]} does not name {name} as its {key} file')
    shell = shell_entry(MANIFESTS[0], m, 'win32')
    if shell:
        want[shell['name']] = ('shell', shell['size'], shell['sha256'])
    runtime = next(n for n, w in want.items() if w[0] == 'runtime')
    if not re.fullmatch(r'NX2Saria-runtime-[A-Za-z0-9._-]+\.zip', runtime):
        raise Problem(f'{MANIFESTS[0]} names its runtime file {runtime!r}')
    appimage = f'NX2Saria-Linux-{ver}-x86_64.AppImage'
    if not (folder / LINUX_MANIFEST).is_file():
        raise Problem(f'{LINUX_MANIFEST} is missing')
    linux_raw = (folder / LINUX_MANIFEST).read_bytes()
    try:
        lm = json.loads(linux_raw)
    except ValueError as e:
        raise Problem(f'{LINUX_MANIFEST} is not JSON: {e}') from e
    if not isinstance(lm, dict) or lm.get('format') != 1 or lm.get('version') != ver:
        raise Problem(f'{LINUX_MANIFEST} is not an update manifest of format 1 for {ver}')
    if 'setup' in lm:
        raise Problem(f'{LINUX_MANIFEST} must name the AppImage instead of a setup file')
    if (lm.get('notes') or '').replace('\r\n', '\n') != text(notes):
        raise Problem(f'the notes in {LINUX_MANIFEST} are not {notes} of the tag\'s commit')
    linux_want = {}
    for key in ('app', 'runtime', 'appimage'):
        e = lm.get(key)
        if not isinstance(e, dict) or not isinstance(e.get('name'), str) or Path(e['name']).name != e['name']:
            raise Problem(f'{LINUX_MANIFEST} gives no plain file name for its {key} file')
        if e['name'] in linux_want:
            raise Problem(f'{LINUX_MANIFEST} names {e["name"]} for two files')
        linux_want[e['name']] = (key, e.get('size'), e.get('sha256'))
    expected_linux_app = f'NX2Saria-app-linux-x86_64-{ver}.zip'
    expected_linux = {expected_linux_app: 'app',
                      f'NX2Saria-Linux-{ver}-x86_64.AppImage': 'appimage'}
    for name, key in expected_linux.items():
        if linux_want.get(name, (None,))[0] != key:
            raise Problem(f'{LINUX_MANIFEST} does not name {name} as its {key} file')
    linux_shell = shell_entry(LINUX_MANIFEST, lm, 'linux')
    if linux_shell:
        linux_want[linux_shell['name']] = ('shell', linux_shell['size'], linux_shell['sha256'])
    runtime_linux = next((n for n, w in linux_want.items() if w[0] == 'runtime'), '')
    if not re.fullmatch(r'NX2Saria-runtime-linux-x86_64-[A-Za-z0-9._-]+\.zip', runtime_linux):
        raise Problem(f'{LINUX_MANIFEST} names its runtime file {runtime_linux!r}')
    runtime_entry = lm['runtime']
    runtime_ident = runtime_entry.get('id')
    runtime_prefix = 'linux-x86_64-'
    if (not isinstance(runtime_ident, str) or not re.fullmatch(r'[A-Za-z0-9._-]+', runtime_ident)
            or not runtime_ident.startswith(runtime_prefix)
            or runtime_linux != f'NX2Saria-runtime-linux-x86_64-{runtime_ident.removeprefix(runtime_prefix)}.zip'):
        raise Problem(f'{LINUX_MANIFEST} runtime id does not match {runtime_linux!r}')
    names = sorted([*want, *MANIFESTS, LINUX_MANIFEST, *linux_want])
    present = sorted(p.name for p in folder.iterdir() if p.is_file() and p.name != SUMS)
    if present != names:
        extra, missing = sorted(set(present) - set(names)), sorted(set(names) - set(present))
        raise Problem(f'the release files are not the expected ones: missing {missing}, unexpected {extra}')
    out = []
    for name, (key, size, digest) in sorted(want.items()):
        p = folder / name
        if p.stat().st_size != size or sha256(p) != digest:
            raise Problem(f'{name}: its size or sha256 is not what {MANIFESTS[0]} says')
        out.append(f'{name}: {size} bytes, sha256 as the manifest says ({key})')
    for name, (key, size, digest) in sorted(linux_want.items()):
        p = folder / name
        if (not isinstance(size, int) or isinstance(size, bool) or size <= 0 or p.stat().st_size != size
                or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', digest)
                or sha256(p) != digest):
            raise Problem(f'{name}: its size or sha256 is not what {LINUX_MANIFEST} says')
        out.append(f'{name}: {size} bytes, sha256 as the manifest says ({key})')
    if (shell is None) != (linux_shell is None):
        raise Problem(f'{MANIFESTS[0]} and {LINUX_MANIFEST} must both carry a shell or neither')
    out.append(check_shell(MANIFESTS[0], folder, expect_app, shell, require_shell))
    if require_setup_shell:
        if shell is None:
            raise Problem(f'{MANIFESTS[0]} carries no shell, and the Setup must embed one (--require-setup-shell)')
        out.append(check_setup_shell(MANIFESTS[0], folder / f'NX2Saria-Setup-{ver}.exe', ver, shell))
    out.append(check_shell(LINUX_MANIFEST, folder, expected_linux_app, linux_shell, require_shell))
    lines = [f'{sha256(folder / n)}  {n}\n' for n in names]
    (folder / SUMS).write_text(''.join(lines), encoding='utf-8', newline='\n')
    out.append(f'{SUMS}: {len(lines)} files')
    return out


def body(tag, notes, state, repo=DEFAULT_REPO):
    ver, rc = version_of(tag)
    head = ''
    own = any(PRERELEASE_LINE.match(line) for line in text(notes).splitlines())
    if state == 'prerelease' and not (rc and own):
        head = ('**Pre-release:** a release candidate, offered only to launchers on the Preview channel.\n\n' if rc else
                f'**Pre-release:** {ver} becomes the stable release once it has been tried on Windows. Until then '
                'only launchers on the Preview channel offer it.\n\n')
    verify = (f'Every file of this release was built and uploaded by GitHub Actions and has a provenance attestation: '
              f'[verify your download](https://github.com/{repo}/blob/main/docs/install.md#verify-your-download).')
    return f'{head}{text(notes).rstrip()}\n\n{verify}\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    sub = ap.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('tag')
    t.add_argument('--tag', required=True)
    t.add_argument('--root', default='.')
    f = sub.add_parser('files')
    f.add_argument('--require-shell', action='store_true')
    f.add_argument('--require-setup-shell', action='store_true')
    f.add_argument('--tag', required=True)
    f.add_argument('--notes', required=True)
    f.add_argument('--dir', required=True)
    b = sub.add_parser('body')
    b.add_argument('--tag', required=True)
    b.add_argument('--notes', required=True)
    b.add_argument('--state', choices=('prerelease', 'stable'), required=True)
    b.add_argument('--repo', default=DEFAULT_REPO)
    pr = sub.add_parser('promote')
    pr.add_argument('--tag', required=True)
    pr.add_argument('--stable', nargs='*', default=[], help='the tags of the stable releases there are')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'tag':
            out = check_tag(a.tag, a.root)
        elif a.cmd == 'files':
            out = check_files(a.tag, a.notes, a.dir, a.require_shell, a.require_setup_shell)
        elif a.cmd == 'promote':
            out = check_promote(a.tag, a.stable)
        else:
            sys.stdout.write(body(a.tag, a.notes, a.state, a.repo))
            return 0
    except (Problem, OSError) as e:
        print(f'::error::{e}')
        return 1
    for line in out:
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
