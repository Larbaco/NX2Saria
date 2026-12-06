import sys
from pathlib import Path
from typing import NamedTuple

VERSION = '45.4.1'
CHROMIUM = '156.0.8078.100'
NODE = '24.22.3'
REVISION = 2
INTERFACE = 1
IN_RELEASE = False
LICENSE_URL = f'https://github.com/electron/electron/blob/v{VERSION}/LICENSE'
KEEP_LOCALES = ('en-US', 'pt-BR', 'ru', 'zh-CN')
NOTICE_FILES = ('LICENSE', 'LICENSES.chromium.html')
SHELL_PREFIX = 'NX2Saria-shell'
BINARY_NAME = 'NX2Saria-Electron'


class Pin(NamedTuple):
    platform: str
    arch: str
    zip_name: str
    url: str
    size: int
    sha256: str
    format: str
    source_binary: str
    binary: str


def _zip_name(platform):
    return f'electron-v{VERSION}-{platform}-x64.zip'


def _url(platform):
    return f'https://github.com/electron/electron/releases/download/v{VERSION}/{_zip_name(platform)}'


PINS = {
    'win32': Pin('win32', 'x64', _zip_name('win32'), _url('win32'), 158296013,
                 '2ba6223afa9121f42831fefe92c434334907540165294fc56697449d12e7cfe9', 'zip', 'electron.exe',
                 f'{BINARY_NAME}.exe'),
    'linux': Pin('linux', 'x64', _zip_name('linux'), _url('linux'), 123983877,
                 'e1d077c7a087d7e344350ea0c5cd2b7dc5af3d9bf7979474f38e0fc1a560b875', 'tar.gz', 'electron',
                 BINARY_NAME),
}


def pin(platform):
    if platform not in PINS:
        raise SystemExit(f'no Electron pin for {platform!r} (one of {", ".join(sorted(PINS))})')
    return PINS[platform]


def shell_name(platform):
    p = pin(platform)
    return f'{SHELL_PREFIX}-{p.platform}-{p.arch}-electron{VERSION}-r{REVISION}.{p.format}'


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def verify(path, platform):
    p = pin(platform)
    path = Path(path)
    if not path.is_file():
        raise SystemExit(f'{path} does not exist')
    if path.stat().st_size != p.size or sha256_file(path) != p.sha256:
        raise SystemExit(f'{path} is not Electron {VERSION} for {p.platform}-{p.arch} (size or SHA-256 differ from '
                         'tools/electron_pin.py); a newer Electron needs VERSION and the size and SHA-256 of every '
                         "platform changed there first, from the SHASUMS256.txt of Electron's release")
    return path


def resolve(local, cache_dir, platform):
    p = pin(platform)
    if local:
        return verify(local, platform)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from launcher import net
    dest = Path(cache_dir) / p.zip_name
    if not (dest.is_file() and sha256_file(dest) == p.sha256):
        print(f'download {p.url}', flush=True)
    net.download(p.url, dest, sha256=p.sha256, size=p.size)
    return dest


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ['in-release']:
        print('true' if IN_RELEASE else 'false')
        return 0
    if len(argv) == 2 and argv[0] == 'shell-name':
        print(shell_name(argv[1]))
        return 0
    print('usage: electron_pin.py in-release | shell-name <win32|linux>', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
