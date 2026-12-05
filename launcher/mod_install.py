import hashlib
import json
import os
import re
import shutil
import time
from collections import namedtuple
from pathlib import Path

from . import mod_layout, mods, net
from .gamebanana import HOSTS, GameBananaError, checked_ok

SOURCE = 'nx2saria-source.json'
MAX_DOWNLOAD = 2 << 30


class InstallError(Exception):
    pass


def folder_name(mod_name, variant, several):
    name = f'{mod_name} - {variant}' if several and variant else mod_name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip().rstrip('. ') or mods.UNNAMED
    if mods.windows_name_problem(name):
        name = f'{name}_'
    return name[:120].rstrip('. ') or mods.UNNAMED


def archive_suffix(file):
    suffix = Path(file.name).suffix.lower()
    if suffix not in mods.ARCHIVES:
        raise InstallError(f'{file.name} is no archive the launcher unpacks (.zip, .7z or .rar)')
    return suffix


def md5_file(path):
    h = hashlib.md5(usedforsecurity=False)
    with open(path, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def tree_names(folder):
    out = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            out.append((Path(root) / f).relative_to(folder).as_posix())
    return out


def source_record(page, file, root):
    return {'site': 'gamebanana', 'mod': page.id, 'mod_name': page.name, 'author': page.author, 'page': page.page,
            'file': file.id, 'file_name': file.name, 'md5': file.md5, 'file_added': file.added,
            'version': file.version or page.version, 'description': file.description, 'variant': root.path,
            'installed': int(time.time())}


def source_of(mod_folder):
    try:
        d = json.loads((Path(mod_folder) / SOURCE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get('site') == 'gamebanana' and isinstance(d.get('mod'), int) else None


def variants_on(game_dir):
    found = mods.scan(game_dir, details=False)
    by_mod = {}
    for m in found:
        if not m.enabled:
            continue
        src = source_of(m.path)
        if src:
            by_mod.setdefault(src['mod'], (src.get('mod_name', ''), []))[1].append(m.name)
    return [(mid, name, names) for mid, (name, names) in sorted(by_mod.items()) if len(names) > 1]


def variants_line(mid, name, names):
    return (f'mods: {", ".join(names)} are variants of the same GameBanana mod ({name}, {mid}) and are on together: '
            'where they change the same file, the one higher in the load order wins')


def _refuse(page, file):
    if page.gone:
        raise InstallError(f'{page.name} is no longer offered on GameBanana')
    if file.size > MAX_DOWNLOAD:
        raise InstallError(f'{file.name} is {file.size / 1e9:.1f} GB, more than a mod the launcher downloads '
                           f'({MAX_DOWNLOAD / 1e9:.1f} GB)')
    return archive_suffix(file)


def fetch(ctx, file, stage, suffix, progress, cancel, step, hosts):
    step('begin', 'mod_download')
    archive = stage / f'gamebanana-{file.id}{suffix}'
    try:
        net.download(file.url, archive, size=file.size, progress=progress, cancel=cancel, version=ctx.version,
                     log=ctx.log, hosts=hosts)
    except net.NoSpace:
        raise
    except net.DownloadError as e:
        raise InstallError(f'{file.name} could not be downloaded ({e})') from None
    step('finish', 'mod_download')
    step('begin', 'mod_check')
    got = md5_file(archive)
    if got != file.md5:
        raise InstallError(f'{file.name} does not match GameBanana\'s checksum (MD5 {got}, expected {file.md5}): '
                           'it was not installed')
    step('finish', 'mod_check', 'MD5 OK')
    step('begin', 'mod_unpack')
    unpacked = stage / 'unpacked'
    try:
        done = mods.unpack(archive, unpacked)
    except mods.ModError as e:
        raise InstallError(f'{file.name} could not be unpacked: {e}') from None
    if done.left_out:
        ctx.log(f'mods: {mods._left_out_note(file.name, done.left_out)}')
    return unpacked, mod_layout.classify(tree_names(unpacked)), done


def install(ctx, game_dir, page, file, chosen, progress=None, cancel=None, step=None, hosts=HOSTS):
    step = step or (lambda sid, *a: None)
    suffix = _refuse(page, file)
    if not chosen:
        raise InstallError('no variant was chosen')
    folder = mods.ensure_mods_dir(game_dir)
    stage = mods._staging(folder)
    try:
        unpacked, layout, done = fetch(ctx, file, stage, suffix, progress, cancel, step, hosts)
        roots = {r.path: r for r in layout.roots}
        missing = [p for p in chosen if p not in roots]
        if missing:
            raise InstallError(f'{file.name} holds no {", ".join(missing) or "mod"} once unpacked')
        step('finish', 'mod_unpack')
        step('begin', 'mod_install')
        several = len(layout.roots) > 1
        targets, code = [], False
        for path in chosen:
            root = roots[path]
            src = unpacked / path if path else unpacked
            made = stage / f'mod-{len(targets)}'
            shutil.move(str(src), str(made))
            (made / SOURCE).write_text(json.dumps(source_record(page, file, root), indent=1) + '\n', encoding='utf-8')
            target = mods._move_in(made, folder, folder_name(page.name, root.name, several))
            if target.name in mods._names(game_dir, 'MODS_DISABLED'):
                mods.set_enabled(game_dir, target.name, True)
            targets.append(target)
            code = code or mod_layout.has_code(root)
        step('finish', 'mod_install')
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    ctx.log(f'mods: gamebanana: mod {page.id} file {file.id} ({file.size:,} bytes, MD5 OK, {done.files} files) '
            f'installed as {", ".join(t.name for t in targets)}; code: {"yes" if code else "no"}')
    for mid, name, names in variants_on(game_dir):
        if mid == page.id:
            ctx.log(variants_line(mid, name, names))
    return targets, code


def _variant(root_path):
    return root_path.rsplit('/', 1)[-1].casefold() if root_path else ''


def match_root(layout, variant):
    if not layout.roots:
        return None
    want = _variant(variant)
    same = [r for r in layout.roots if _variant(r.path) == want]
    if len(same) == 1:
        return same[0]
    if len(layout.roots) == 1:
        return layout.roots[0]
    return None


Update = namedtuple('Update', 'name source page installed files why')


def find_update(page, src):
    fid, md5 = src.get('file'), src.get('md5')
    if page.gone:
        return [], 'gone'
    here = next((f for f in page.files if f.id == fid), None)
    if here is not None:
        return ([], 'current') if here.md5 == md5 else ([here], 'changed')
    if not page.files:
        return [], 'no files'
    desc = (src.get('description') or '').strip().casefold()
    same = [f for f in page.files if desc and (f.description or '').strip().casefold() == desc]
    if len(same) == 1:
        return same, 'new file'
    if len(page.files) == 1:
        return list(page.files), 'new file'
    return list(page.files), 'choose'


def check_updates(ctx, game_dir, client):
    found, counts = [], {'current': 0, 'new': 0, 'gone': 0, 'unread': 0}
    for m in mods.scan(game_dir, details=False):
        src = source_of(m.path)
        if not src:
            continue
        try:
            page = client.mod(src['mod'])
        except GameBananaError as e:
            counts['unread'] += 1
            found.append(Update(m.name, src, None, None, [], str(e)))
            continue
        files, why = find_update(page, src)
        if why == 'current':
            counts['current'] += 1
            continue
        if why in ('gone', 'no files'):
            counts['gone'] += 1
        else:
            counts['new'] += 1
        found.append(Update(m.name, src, page, src.get('file'), files, why))
    if sum(counts.values()):
        ctx.log(f'mods: gamebanana: updates checked for {sum(counts.values())} mod(s): {counts["new"]} with a new '
                f'file, {counts["current"]} current, {counts["gone"]} no longer offered, {counts["unread"]} could not be '
                'read')
    return found


UpdateWarning = namedtuple('UpdateWarning', 'code check what')


def update_warning(client, game_dir, name, file):
    folder = mods.mods_dir(game_dir) / name
    src = source_of(folder) or {}
    had = any(mod_layout.has_code(r) for r in mod_layout.classify(tree_names(folder)).roots)
    layout = mod_layout.classify(client.file_list(file.id))
    root = match_root(layout, src.get('variant', ''))
    roots = [root] if root else layout.roots
    brings = [r for r in roots if mod_layout.has_code(r)]
    code = bool(brings) and not had
    check = not checked_ok(file)
    what = '; '.join(mod_layout.what(r) for r in brings) if code else ''
    return UpdateWarning(code, check, what) if code or check else None


def update(ctx, game_dir, name, page, file, progress=None, cancel=None, step=None, hosts=HOSTS):
    step = step or (lambda sid, *a: None)
    suffix = _refuse(page, file)
    folder = mods.mods_dir(game_dir)
    target = folder / name
    src = source_of(target) if target.is_dir() else None
    if not src or src.get('mod') != page.id:
        raise InstallError(f'{name} is not a mod added from GameBanana\'s {page.name}')
    stage = mods._staging(folder)
    try:
        unpacked, layout, done = fetch(ctx, file, stage, suffix, progress, cancel, step, hosts)
        root = match_root(layout, src.get('variant', ''))
        if root is None:
            raise InstallError(f'{file.name} has no variant like the one {name} holds: add it again from GameBanana '
                               'and choose its variant')
        step('finish', 'mod_unpack')
        step('begin', 'mod_install')
        made = stage / 'mod'
        shutil.move(str(unpacked / root.path if root.path else unpacked), str(made))
        (made / SOURCE).write_text(json.dumps(source_record(page, file, root), indent=1) + '\n', encoding='utf-8')
        aside = mods._unique(stage, 'old')
        try:
            os.rename(target, aside)
        except OSError as e:
            raise InstallError(f'{name} could not be replaced: a file of it is in use or read-only ({e})') from None
        try:
            os.rename(made, target)
        except OSError:
            os.rename(aside, target)
            raise
        step('finish', 'mod_install')
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    ctx.log(f'mods: gamebanana: {name} updated from file {src.get("file")} ({src.get("version") or "no version"}) to '
            f'file {file.id} ({file.version or page.version or "no version"}): {file.size:,} bytes, MD5 OK, '
            f'{done.files} files; code: {"yes" if mod_layout.has_code(root) else "no"}')
    return target, mod_layout.has_code(root)
