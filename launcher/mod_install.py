import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

from . import mod_layout, mods, net
from .gamebanana import HOSTS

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


def install(ctx, game_dir, page, file, chosen, progress=None, cancel=None, step=None, hosts=HOSTS):
    step = step or (lambda sid, *a: None)
    if page.gone:
        raise InstallError(f'{page.name} is no longer offered on GameBanana')
    if not chosen:
        raise InstallError('no variant was chosen')
    if file.size > MAX_DOWNLOAD:
        raise InstallError(f'{file.name} is {file.size / 1e9:.1f} GB, more than a mod the launcher downloads '
                           f'({MAX_DOWNLOAD / 1e9:.1f} GB)')
    suffix = archive_suffix(file)
    folder = mods.ensure_mods_dir(game_dir)
    stage = mods._staging(folder)
    try:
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
        layout = mod_layout.classify(tree_names(unpacked))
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
