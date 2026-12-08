import dataclasses
import json
import os
import re
import shutil
import tarfile
import time
import zipfile
from pathlib import Path

from . import activation, feed, net, versions

STAGED = 'staged.json'
STAGED_PYTHON = 'python.staged'
SHELL_ACCEPTS = ('electron', 'shell-accepts.txt')
SHELL_META = ('electron', 'platform', 'arch', 'interface')
SHELL_UNPACKED_RATIO = 2.3
SHELL_ID = re.compile(r'[0-9a-f]{16}')
UI_FILE = 'launcher-ui.json'
LOG_REASON = 200
LOG_ONCE = 64
_logged = set()


class UpdateError(Exception):
    pass


def read_text(path, default=''):
    try:
        return Path(path).read_text(encoding='utf-8').strip()
    except OSError:
        return default


def write_text(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(text + '\n', encoding='utf-8')
    os.replace(tmp, path)


def current(layout):
    return read_text(layout.apps / 'current.txt') or layout.version


def previous(layout):
    return read_text(layout.apps / 'previous.txt')


def runtime_id(layout):
    return read_text(layout.python / 'runtime-id.txt')


def _linux_runtime(layout):
    return os.name != 'nt' and (layout.python / 'bin' / 'python3').is_file()


def safe_extract(zip_path, dest):
    dest = Path(dest)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace('\\', '/')
            if name.startswith('/') or ':' in name.split('/')[0] or '..' in name.split('/'):
                raise UpdateError(f'{Path(zip_path).name}: unsafe path {info.filename}')
            target = (dest / name).resolve()
            if target != root and root not in target.parents:
                raise UpdateError(f'{Path(zip_path).name}: unsafe path {info.filename}')
        full = net.space_problem(dest, sum(info.file_size for info in z.infolist()),
                                 f'the files of {Path(zip_path).name}')
        if full:
            raise UpdateError(full)
        z.extractall(dest)
        if os.name != 'nt':
            for info in z.infolist():
                mode = (info.external_attr >> 16) & 0o777
                if mode:
                    target = dest / info.filename
                    if target.exists() and not target.is_dir():
                        target.chmod(mode)


def _tar_name(label, member):
    raw = member.name
    parts = [p for p in raw.split('/') if p not in ('', '.')]
    if raw.startswith('/') or '..' in parts or '\x00' in raw:
        raise UpdateError(f'{label}: unsafe path {raw}')
    return tuple(parts)


def _tar_inside(symlinks, parts):
    stack = []
    todo = list(reversed(parts))
    hops = 0
    while todo:
        part = todo.pop()
        if part in ('', '.'):
            continue
        if part == '..':
            if not stack:
                return False
            stack.pop()
            continue
        stack.append(part)
        target = symlinks.get(tuple(stack))
        if target is not None:
            hops += 1
            if hops > 40:
                return False
            stack.pop()
            todo.extend(reversed(target))
    return True


def _tar_plan(label, members):
    kinds, symlinks, plan = {}, {}, []
    for m in members:
        parts = _tar_name(label, m)
        if not parts:
            if m.isdir():
                continue
            raise UpdateError(f'{label}: unsafe path {m.name!r}')
        if m.isdir():
            kind = 'dir'
        elif m.isreg():
            kind = 'file'
        elif m.issym():
            kind = 'link'
        elif m.islnk():
            raise UpdateError(f'{label}: {m.name} is a hard link, which a shell does not use')
        else:
            raise UpdateError(f'{label}: {m.name} is a device, a pipe or another special file')
        if m.mode & 0o6000:
            raise UpdateError(f'{label}: {m.name} has the setuid or setgid bit')
        if parts in kinds and not (kind == 'dir' and kinds[parts] == 'dir'):
            raise UpdateError(f'{label}: {m.name} is in the archive twice')
        kinds[parts] = kind
        if kind == 'link':
            target = m.linkname
            if not target or target.startswith('/') or '\x00' in target:
                raise UpdateError(f'{label}: {m.name} is a link to {target!r}, outside the shell')
            symlinks[parts] = target.split('/')
        plan.append((m, parts, kind))
    for m, parts, kind in plan:
        if any(kinds.get(parts[:i]) == 'link' for i in range(1, len(parts))):
            raise UpdateError(f'{label}: {m.name} goes through a link')
        if kind == 'link' and not _tar_inside(symlinks, list(parts[:-1]) + symlinks[parts]):
            raise UpdateError(f'{label}: {m.name} is a link to {m.linkname}, outside the shell')
    return plan


def safe_extract_tar(tar_path, dest):
    dest = Path(dest)
    root = dest.resolve()
    label = Path(tar_path).name
    with tarfile.open(tar_path, 'r:gz') as t:
        plan = _tar_plan(label, t.getmembers())
        full = net.space_problem(dest, sum(m.size for m, _, kind in plan if kind == 'file'),
                                 f'the files of {label}')
        if full:
            raise UpdateError(full)
        for m, parts, kind in plan:
            target = dest.joinpath(*parts)
            real = Path(os.path.realpath(target.parent))
            if real != root and root not in real.parents:
                raise UpdateError(f'{label}: unsafe path {m.name}')
            target.parent.mkdir(parents=True, exist_ok=True)
            if kind == 'dir':
                target.mkdir(exist_ok=True)
                target.chmod((m.mode & 0o777) | 0o700)
            elif kind == 'file':
                with t.extractfile(m) as src, open(target, 'wb') as out:
                    shutil.copyfileobj(src, out)
                target.chmod((m.mode & 0o777) | 0o600)
            else:
                os.symlink(m.linkname, target)
        for m, parts, kind in plan:
            if kind == 'link':
                real = Path(os.path.realpath(dest.joinpath(*parts)))
                if real != root and root not in real.parents:
                    raise UpdateError(f'{label}: {m.name} is a link to {m.linkname}, outside the shell')


def _fetch(release, key, layout, progress, cancel, version, log=None):
    url, headers, size, sha = release.asset(key)
    entry = release.manifest[key]
    dest = layout.downloads / entry['name']
    net.download(url, dest, sha256=sha, size=size, headers=headers, progress=progress, cancel=cancel,
                 version=version, log=log)
    return dest


def stage_app(layout, release, progress=None, cancel=None, version='dev', log=None):
    zip_path = _fetch(release, 'app', layout, progress, cancel, version, log)
    ver = versions.display(release.version)
    final = layout.apps / ver
    part = layout.apps / f'{ver}.part'
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    try:
        safe_extract(zip_path, part)
        got = read_text(part / 'VERSION')
        if versions.display(got) != ver or not (part / 'launcher' / 'start.pyw').is_file():
            raise UpdateError(f'{zip_path.name} holds version {got or "?"} without a launcher, not {ver}')
        if final.exists():
            if final.resolve() == layout.app.resolve():
                raise UpdateError(f'{ver} is the version that runs now')
            shutil.rmtree(final)
        os.replace(part, final)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    zip_path.unlink(missing_ok=True)
    return final


def runtime_needed(layout, release):
    rt = release.manifest.get('runtime')
    return bool(rt) and not layout.dev and rt.get('id') != runtime_id(layout)


def stage_runtime(layout, release, progress=None, cancel=None, version='dev', dest=None, log=None):
    if not runtime_needed(layout, release):
        return False
    zip_path = _fetch(release, 'runtime', layout, progress, cancel, version, log)
    nxt = Path(dest) if dest else layout.root / 'python.next'
    shutil.rmtree(nxt, ignore_errors=True)
    part = nxt.with_name(nxt.name + '.part')
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir()
    safe_extract(zip_path, part)
    runtime_ok = ((part / 'bin' / 'python3').is_file() if _linux_runtime(layout) else (part / 'python.exe').is_file())
    if not runtime_ok or read_text(part / 'runtime-id.txt') != release.manifest['runtime']['id']:
        shutil.rmtree(part, ignore_errors=True)
        raise UpdateError(f'{zip_path.name} is not the runtime {release.manifest["runtime"]["id"]}')
    os.replace(part, nxt)
    zip_path.unlink(missing_ok=True)
    return True


def _once(log, key, line):
    if log and key not in _logged and len(_logged) < LOG_ONCE:
        _logged.add(key)
        log(line)


def shell_current(layout):
    return read_text(layout.shell / 'current.txt')


def shell_previous(layout):
    return read_text(layout.shell / 'previous.txt')


def shell_failed(layout):
    return set(read_text(layout.shell / 'failed.txt').split())


def shell_interface(layout, shell_id):
    if not isinstance(shell_id, str) or not SHELL_ID.fullmatch(shell_id):
        return None
    folder = layout.shell / shell_id
    try:
        meta = json.loads((folder / 'shell.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    text = read_text(folder / 'interface.txt')
    if not isinstance(meta, dict) or not re.fullmatch(r'[0-9]{1,6}', text):
        return None
    return int(text)


def shell_complete(layout, shell_id, interface=None):
    found = shell_interface(layout, shell_id)
    return found is not None and (interface is None or found == interface)


def shell_accepts(app_folder):
    try:
        text = (Path(app_folder).joinpath(*SHELL_ACCEPTS)).read_text(encoding='utf-8')
    except OSError:
        return None
    return {int(line) for line in map(str.strip, text.splitlines()) if re.fullmatch(r'[0-9]{1,6}', line)}


def ui_is_tk(layout):
    return activation.read_ui(layout) == 'tk'


def _release_shell(release):
    try:
        return release.shell()
    except feed.FeedError as e:
        raise UpdateError(str(e)) from e


def _verify_shell(part, label, entry):
    try:
        meta = json.loads((part / 'shell.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise UpdateError(f'{label} holds no readable shell.json') from e
    if not isinstance(meta, dict):
        raise UpdateError(f'{label}: shell.json is not an object')
    for key in SHELL_META:
        got = meta.get(key)
        if got != entry[key] or isinstance(got, bool):
            raise UpdateError(f'{label}: shell.json says {key} {got!r}, the manifest {entry[key]!r}')
    if read_text(part / 'interface.txt') != str(entry['interface']):
        raise UpdateError(f'{label}: interface.txt does not say interface {entry["interface"]}')


def _shell_space(layout, entry):
    have = 0
    for f in (layout.downloads / entry['name'], layout.downloads / (entry['name'] + '.part')):
        try:
            have += f.stat().st_size
        except OSError:
            pass
    need = max(0, entry['size'] - have) + int(entry['size'] * SHELL_UNPACKED_RATIO)
    return net.space_problem(layout.root, need, 'the Electron shell')


def _download_shell(layout, release, entry, progress, cancel, version, log):
    shell_id = entry['id']
    if shell_complete(layout, shell_id, entry['interface']):
        return False
    try:
        full = _shell_space(layout, entry)
        if full:
            raise UpdateError(full)
        archive = _fetch(release, 'shell', layout, progress, cancel, version, log)
        layout.shell.mkdir(parents=True, exist_ok=True)
        part = layout.shell / f'{shell_id}.part'
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir()
        try:
            (safe_extract if entry['format'] == 'zip' else safe_extract_tar)(archive, part)
            _verify_shell(part, archive.name, entry)
            final = layout.shell / shell_id
            shutil.rmtree(final, ignore_errors=True)
            os.replace(part, final)
            os.utime(final)
        except BaseException:
            shutil.rmtree(part, ignore_errors=True)
            raise
    except net.Cancelled:
        raise
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError, net.DownloadError, UpdateError) as e:
        reason = ' '.join(str(e).split())[:LOG_REASON]
        _once(log, ('shell failed', shell_id, reason), f'update: shell {shell_id} failed: {reason}')
        if isinstance(e, (tarfile.TarError, zipfile.BadZipFile, EOFError)):
            raise UpdateError(f'{entry["name"]} is not a usable archive: {reason}') from e
        raise
    archive.unlink(missing_ok=True)
    if log:
        log(f'update: shell {shell_id} downloaded {entry["size"]} B sha256 ok')
    return True


def stage_shell(layout, release, progress=None, cancel=None, version='dev', log=None, app_folder=None):
    if layout.dev:
        return None, 'none'
    if ui_is_tk(layout):
        return None, 'skipped'
    entry = _release_shell(release)
    if entry is None:
        return None, 'none'
    accepts = shell_accepts(app_folder) if app_folder else None
    if accepts is not None and entry['interface'] not in accepts:
        raise UpdateError(f'the {versions.display(release.version)} app does not accept shell interface '
                          f'{entry["interface"]}')
    shell_id = entry['id']
    same = shell_id == shell_current(layout) and shell_complete(layout, shell_id, entry['interface'])
    if not same:
        _download_shell(layout, release, entry, progress, cancel, version, log)
    return {'id': shell_id, 'interface': entry['interface']}, 'same' if same else shell_id


def stage_shell_only(layout, release, progress=None, cancel=None, version='dev', log=None):
    if layout.dev or ui_is_tk(layout):
        return ''
    entry = _release_shell(release)
    if entry is None:
        return ''
    shell_id = entry['id']
    accepts = shell_accepts(layout.apps / current(layout))
    if accepts is None or entry['interface'] not in accepts:
        _once(log, ('shell not accepted', shell_id, tuple(sorted(accepts or ()))),
              f'update: shell {shell_id} not staged: the app accepts interfaces '
              f'{",".join(map(str, sorted(accepts))) if accepts else "none"}, not {entry["interface"]}')
        return ''
    if shell_id in shell_failed(layout):
        _once(log, ('shell refused', shell_id), f'update: shell {shell_id} not staged: it failed to start before')
        return ''
    if shell_id == shell_current(layout) and shell_complete(layout, shell_id, entry['interface']):
        return ''
    _download_shell(layout, release, entry, progress, cancel, version, log)
    return shell_id


def prerelease(release):
    try:
        return bool(release.prerelease) or versions.parse(release.version)[1] != (1,)
    except ValueError:
        return True


def stage(layout, release, progress=None, cancel=None, version='dev', log=None):
    ver = versions.display(release.version)
    folder = stage_app(layout, release, progress=progress, cancel=cancel, version=version, log=log)
    runtime = ''
    if runtime_needed(layout, release):
        stage_runtime(layout, release, progress=progress, cancel=cancel, version=version,
                      dest=folder / STAGED_PYTHON, log=log)
        runtime = release.manifest['runtime']['id']
    shell, shell_note = stage_shell(layout, release, progress=progress, cancel=cancel, version=version, log=log,
                                    app_folder=folder)
    write_text(folder / STAGED, json.dumps({'version': ver, 'runtime': runtime, 'prerelease': prerelease(release),
                                            'notes': release.notes, 'shell': shell}))
    if log:
        log(f'update: staged {ver} app=ok runtime={"ok" if runtime else "same"} shell={shell_note}')
    keep = {ver, current(layout), previous(layout)}
    for d in layout.apps.iterdir():
        if (d.is_dir() and d.name not in keep and (d / STAGED).is_file()
                and d.resolve() != Path(layout.app).resolve()):
            shutil.rmtree(d, ignore_errors=True)
    return folder


def staged_info(layout, ver):
    folder = layout.apps / ver
    try:
        m = json.loads((folder / STAGED).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or m.get('version') != ver:
        return None
    if versions.display(read_text(folder / 'VERSION')) != ver or not (folder / 'launcher' / 'start.pyw').is_file():
        return None
    rt = m.get('runtime') or ''
    if rt and rt != runtime_id(layout) and read_text(folder / STAGED_PYTHON / 'runtime-id.txt') != rt:
        return None
    shell = m.get('shell')
    if shell is not None:
        iface = shell.get('interface') if isinstance(shell, dict) else None
        if not isinstance(iface, int) or isinstance(iface, bool) or not shell_complete(layout, shell.get('id'), iface):
            return None
    return m


def staged(layout, channel='stable', skip=''):
    best = None
    if not layout.apps.is_dir():
        return None
    for d in layout.apps.iterdir():
        if not d.is_dir() or d.name == skip or not (d / STAGED).is_file():
            continue
        try:
            if not versions.newer(d.name, layout.version) or (best and not versions.newer(d.name, best['version'])):
                continue
        except ValueError:
            continue
        m = staged_info(layout, d.name)
        if m and (channel == 'preview' or not m.get('prerelease')):
            best = m
    return best


def runtime_moves(layout, info):
    return bool(info.get('runtime')) and info['runtime'] != runtime_id(layout)


def _install_journaled(layout, ver, info, log):
    old = current(layout)
    from_shell = activation.current_shell(layout)
    to_shell = info['shell']['id'] if info.get('shell') else from_shell
    py = layout.apps / ver / STAGED_PYTHON
    nxt = layout.root / 'python.next'
    moved = runtime_moves(layout, info)
    if moved and not py.is_dir():
        raise UpdateError(f'app/{ver} has no staged runtime left to move')
    journal = activation.Journal(state='applying', from_app=old, to_app=ver, from_shell=from_shell, to_shell=to_shell,
                                 python='next' if moved else 'same', nonce=activation.new_nonce(), from_ui='electron')
    try:
        journal = activation.begin_trial(layout, journal, log)
    except (OSError, activation.JournalError) as e:
        raise UpdateError(f'the update trial could not be written: {e}') from e
    try:
        if moved:
            shutil.rmtree(nxt, ignore_errors=True)
            os.replace(py, nxt)
        switch_to(layout, ver, write=activation.write_pointer)
        if to_shell != from_shell:
            if journal.from_shell:
                activation.write_pointer(activation.shell_previous_file(layout), journal.from_shell)
            else:
                activation.shell_previous_file(layout).unlink(missing_ok=True)
            activation.write_pointer(activation.shell_current_file(layout), to_shell)
        journal = dataclasses.replace(journal, state='applied')
        activation.write_journal(layout, journal, log)
    except (OSError, UpdateError, activation.JournalError) as e:
        try:
            if moved and nxt.is_dir() and not py.exists():
                os.replace(nxt, py)
            activation.revert(layout, 'apply_failed', log)
        except (OSError, activation.JournalError) as again:
            if log:
                log(f'update: apply {ver} could not be undone, the journal is left for the next start: {again}')
        raise UpdateError(f'{ver} could not be applied: {e}') from e
    try:
        (layout.apps / ver / STAGED).unlink(missing_ok=True)
    except OSError as e:
        if log:
            log(f'update: applied {ver} but its staged marker stayed: {e}')
    return journal


def drop_prepared_runtime(layout, ver, log):
    py = layout.apps / ver / STAGED_PYTHON
    try:
        if not py.is_dir():
            return
        log(f'update: removing the prepared runtime of {ver} that nothing will use')
        began = time.monotonic()
        shutil.rmtree(py, ignore_errors=True)
        state = 'stayed' if py.exists() else 'removed'
        log(f'update: prepared runtime of {ver} {state} ms={int((time.monotonic() - began) * 1000)}')
    except OSError as e:
        log(f'update: the prepared runtime of {ver} stayed: {e}')


def install_staged(layout, ver, log=None, defer_runtime=False):
    m = staged_info(layout, ver)
    if not m:
        raise UpdateError(f'app/{ver} is not a complete staged release')
    if defer_runtime:
        return _install_journaled(layout, ver, m, log)
    py = layout.apps / ver / STAGED_PYTHON
    nxt = layout.root / 'python.next'
    moved = bool(m.get('runtime')) and m['runtime'] != runtime_id(layout)
    if moved and _linux_runtime(layout):
        live = layout.python
        old = layout.root / 'python.old'
        if live.exists():
            shutil.rmtree(old, ignore_errors=True)
            os.replace(live, old)
        try:
            os.replace(py, live)
            switch_to(layout, ver)
        except BaseException:
            if live.exists():
                shutil.rmtree(live, ignore_errors=True)
            if old.exists():
                os.replace(old, live)
            raise
        if log:
            log(f'Linux runtime switched to {runtime_id(layout)}; previous runtime kept until startup succeeds')
        (layout.apps / ver / STAGED).unlink(missing_ok=True)
        return
    if moved:
        shutil.rmtree(nxt, ignore_errors=True)
        os.replace(py, nxt)
    try:
        switch_to(layout, ver)
    except BaseException:
        if moved:
            os.replace(nxt, py)
        raise
    shutil.rmtree(py, ignore_errors=True)
    (layout.apps / ver / STAGED).unlink(missing_ok=True)


def switch_to(layout, ver, write=write_text):
    if not (layout.apps / ver / 'launcher' / 'start.pyw').is_file():
        raise UpdateError(f'app/{ver} is not a complete release')
    now = current(layout)
    if now != ver:
        write(layout.apps / 'previous.txt', now)
    write(layout.apps / 'current.txt', ver)


def rollback(layout):
    prev = previous(layout)
    if not prev or not (layout.apps / prev / 'launcher' / 'start.pyw').is_file():
        return False
    write_text(layout.apps / 'current.txt', prev)
    (layout.apps / 'previous.txt').unlink(missing_ok=True)
    return True


def prune(layout):
    now = current(layout)
    keep = {now, previous(layout)}
    if layout.apps.is_dir():
        for d in layout.apps.iterdir():
            if d.is_dir() and d.name not in keep and not _waiting(layout, d.name, now):
                shutil.rmtree(d, ignore_errors=True)
    prune_shells(layout, now)
    if layout.downloads.is_dir():
        for f in layout.downloads.iterdir():
            if f.suffix in ('.part', '.zip', '.gz', net.PART_OF):
                f.unlink(missing_ok=True)


def prune_shells(layout, now=None):
    if not layout.shell.is_dir():
        return
    now = current(layout) if now is None else now
    keep = {shell_current(layout), shell_previous(layout)}
    if layout.apps.is_dir():
        for d in layout.apps.iterdir():
            if d.is_dir() and _waiting(layout, d.name, now):
                shell = (staged_info(layout, d.name) or {}).get('shell')
                if shell:
                    keep.add(shell['id'])
    failed = shell_failed(layout)
    candidates = [d for d in layout.shell.iterdir()
                  if d.is_dir() and d.name not in keep | failed and shell_complete(layout, d.name)]
    if candidates:
        keep.add(max(candidates, key=lambda d: d.stat().st_mtime_ns).name)
    for d in layout.shell.iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)


def _waiting(layout, name, now):
    try:
        return versions.newer(name, now) and staged_info(layout, name) is not None
    except ValueError:
        return False
