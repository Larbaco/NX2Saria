import errno
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import gameini, net

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import mod_files  # noqa: E402

ARCHIVES = ('.zip', '.7z', '.rar')
LOOSE_PARTS = ('romfs', 'romfslite', 'exefs', 'cheats')
MOD_TOP = {'romfs', 'romfslite', 'exefs', 'cheats', 'atmosphere', 'contents', mod_files.TITLE.lower()}
UNWRAP_DEPTH = 4
TITLE_DEPTH = 4
DEEP_DEPTH = 6
UNPACKED = '.unpacked'
UNNAMED = 'Unnamed mod'
STAND_INS = 'Damaged file stand-ins'
TITLE_ID = re.compile(r'^[0-9A-Fa-f]{16}$')


class ModError(Exception):
    pass


def mods_dir(game_dir):
    try:
        d = gameini.get(game_dir, 'MODS_DIR')
    except OSError:
        d = ''
    p = Path(d) if d else Path('mods')
    return p if p.is_absolute() or (len(d) > 1 and d[1] == ':') else Path(game_dir) / p


def ensure_mods_dir(game_dir):
    d = mods_dir(game_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _names(game_dir, key):
    try:
        v = gameini.get(game_dir, key)
    except OSError:
        v = ''
    return [n for n in v.split('|') if n] if v else []


def _quoted(v):
    if v and (v[0] in ' \t' or v[-1] in ' \t' or (len(v) >= 2 and v[0] == v[-1] == '"')):
        return f'"{v}"'
    return v


def order(names, wanted):
    pos = {n: i for i, n in reversed(list(enumerate(wanted)))}
    return sorted(names, key=lambda n: (0, pos[n], b'') if n in pos else (1, 0, n.encode('utf-8', 'surrogateescape')))


def set_enabled(game_dir, name, on):
    off = [n for n in _names(game_dir, 'MODS_DISABLED') if n != name]
    if not on:
        off.append(name)
    gameini.put(game_dir, 'mods', 'mods_disabled', _quoted('|'.join(off)))


def move(game_dir, name, d):
    names = [m.name for m in scan(game_dir, details=False)]
    if name not in names:
        return
    i = names.index(name)
    j = max(0, min(len(names) - 1, i + d))
    names.insert(j, names.pop(i))
    gameini.put(game_dir, 'mods', 'mods_order', _quoted('|'.join(names)))


class Mod:
    def __init__(self, path):
        self.path, self.name = path, path.name
        self.enabled = True
        self.romfs = mod_files.part(path, 'romfs') or mod_files.part(path, 'romfslite')
        self.exefs = mod_files.part(path, 'exefs')
        self.cheats = mod_files.part(path, 'cheats')
        self.files = []
        self.patches = 0
        self.other_version = 0
        self.cheat_file = None
        self.code_module = False
        self.plugins = 0
        self.plugin_refused = ''
        self.other_game = ''
        self.several = []
        self.deep = ''
        self.unsupported = ''
        self.waiting = False

    @property
    def usable(self):
        return not self.problem

    @property
    def problem(self):
        if '|' in self.name:
            return 'Its folder name holds "|", which the load order list uses: rename the folder.'
        if self.code_module:
            return ('It holds exefs/main, which would replace the game\'s own code: NX2Saria cannot run it, and the '
                    'game leaves the whole mod off.')
        if self.plugin_refused:
            return (f'Its code module cannot run with NX2Saria ({self.plugin_refused}): the game leaves the whole mod '
                    'off.')
        if self.unsupported:
            return (f'An ExeFS patch file of it cannot be applied ({self.unsupported}): the game leaves the whole mod '
                    'off.')
        if not (self.files or self.romfs or self.patches or self.cheat_file or self.plugins):
            if self.other_game:
                return f'It is made for another game (title {self.other_game}), not Ocarina of Time.'
            if self.several:
                return (f'It holds {len(self.several)} folders with mod files ({", ".join(self.several[:3])}'
                        f'{", ..." if len(self.several) > 3 else ""}), a download with options to pick from: move '
                        'the one you want into the mods folder.')
            if self.other_version:
                return 'Its code patches are for another version of the game, not 1.1.1.'
            if self.deep:
                return (f'Its files are in {self.deep}, deeper than the game looks: move that folder\'s parent into '
                        'the mods folder, or press Play, which moves the files of a title id folder up.')
            atmosphere = ('\\' if os.name == 'nt' else '/').join(('atmosphere', 'contents', mod_files.TITLE, 'romfs'))
            return ('It holds nothing the game reads: a mod\'s files go into a romfs, exefs or cheats folder (or '
                    f'{atmosphere}).')
        return ''


def _main_id(game_dir):
    try:
        with open(Path(game_dir) / 'exefs' / 'main', 'rb') as f:
            head = f.read(0x60)
    except OSError:
        return ''
    return head[0x40:0x60].hex() if head[:4] == b'NSO0' and len(head) == 0x60 else ''


def _same_build(hex_id, main_id):
    if not main_id:
        return True
    h = hex_id.lower()
    return 0 < len(h) <= 64 and all(c in '0123456789abcdef' for c in h) and main_id.startswith(h.rstrip('0')) \
        and set(main_id[len(h):]) <= {'0'}


def _pchtxt_build(data):
    found = ''
    for line in data.decode('utf-8-sig', errors='replace').splitlines():
        s = line.strip()
        if s.startswith('@stop'):
            break
        if s.startswith('@nsobid-'):
            found = re.match(r'@nsobid-([0-9A-Fa-f]*)', s).group(1)
    return found


def _fnv(text):
    h = 0x811C9DC5
    for b in text.encode('utf-8'):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return f'{h:08X}'


def _status(game_dir, name):
    out = {}
    try:
        text = (Path(game_dir) / 'build-cache' / name).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return out
    for line in text.splitlines():
        f = line.split('\t')
        if len(f) >= 5:
            out[f[0]] = (f[2], f[4])
    return out


def _details(m, main_id, exefs_status, plugins_status=None):
    if m.romfs:
        top = len(m.romfs.parts)
        m.files = sorted('/'.join(Path(root, f).parts[top:]).lower()
                         for root, _dirs, files in os.walk(m.romfs) for f in files)
    if m.exefs:
        for f in m.exefs.iterdir():
            n = f.name.lower()
            if not f.is_file():
                continue
            if n == 'main':
                m.code_module = True
            elif mod_files.PLUGIN.fullmatch(f.name):
                m.plugins += 1
                kind, note = (plugins_status or {}).get(_fnv(f'{m.name}/{f.relative_to(m.path).as_posix()}'), ('', ''))
                if kind and kind != 'lifted' and not m.plugin_refused:
                    m.plugin_refused = f'{f.name}: {note}' if note else f.name
    for mod, rel, f in mod_files.patch_files(m.path.parent):
        if mod != m.name:
            continue
        try:
            bid = f.stem if f.suffix.lower() == '.ips' else _pchtxt_build(f.read_bytes())
        except OSError:
            bid = ''
        ok = bool(bid) and _same_build(bid, main_id)
        if not ok:
            m.other_version += 1
            continue
        m.patches += 1
        kind, note = exefs_status.get(_fnv(f'{mod}/{rel}'), ('', ''))
        if kind == 'unsupported' and not m.unsupported:
            m.unsupported = f'{f.name}: {note}' if note else f.name
    contents = m.path / 'atmosphere' / 'contents'
    for where in (contents, m.path / 'contents'):
        if where.is_dir():
            others = [d.name for d in where.iterdir() if d.is_dir() and TITLE_ID.match(d.name)
                      and d.name.upper() != mod_files.TITLE]
            if others and not m.romfs and not m.exefs and not m.cheats:
                m.other_game = others[0].upper()
    if not (m.romfs or m.exefs or m.cheats or _is_mod_top(m.path)):
        m.several = [d.name for d in _mod_folders_below(m.path)]
    if not (m.romfs or m.exefs or m.cheats) and not m.several:
        m.deep = deep_part(m.path)


def _mod_folders_below(folder, depth=2):
    out = []
    try:
        subs = sorted((d for d in folder.iterdir() if d.is_dir()), key=lambda d: d.name.lower())
    except OSError:
        return out
    for d in subs:
        if _is_mod_top(d):
            out.append(d)
        elif depth > 1:
            out += _mod_folders_below(d, depth - 1)
    return out


def deep_part(folder, depth=DEEP_DEPTH):
    try:
        subs = sorted((d for d in folder.iterdir() if d.is_dir()), key=lambda d: d.name.lower())
    except OSError:
        return ''
    for d in subs:
        if d.name.lower() in LOOSE_PARTS:
            return d.name
    for d in subs if depth > 1 else ():
        below = deep_part(d, depth - 1)
        if below:
            return f'{d.name}/{below}'
    return ''


def _holds_parts(folder):
    return any(mod_files.part(folder, n) for n in mod_files.PARTS)


def title_mods(folder, depth=TITLE_DEPTH):
    out = []
    try:
        subs = sorted((d for d in folder.iterdir() if d.is_dir()), key=lambda d: d.name.lower())
    except OSError:
        return out
    for d in subs:
        if d.name.lower() in LOOSE_PARTS:
            continue
        if d.name.upper() == mod_files.TITLE and not any((d / n).is_dir() for n in mod_files.PARTS):
            inner = sorted((m for m in d.iterdir() if m.is_dir() and _holds_parts(m)), key=lambda m: m.name.lower())
            if inner:
                out.append((d, inner))
        elif depth > 1:
            out += title_mods(d, depth - 1)
    return out


def _prune(folder, stop):
    for d in [folder, *folder.parents]:
        if d == stop.parent or not d.is_dir():
            break
        try:
            d.rmdir()
        except OSError:
            break


def lift_title_mods(folder, mod):
    moved = []
    for t, inner in title_mods(mod):
        where = t.relative_to(mod.parent).as_posix()
        for m in inner:
            target = _unique(folder, m.name)
            shutil.move(str(m), str(target))
            moved.append((target.name, where))
        _prune(t, mod)
    return moved


def _moved_note(name, moved):
    places = sorted({w for _n, w in moved})
    names = ', '.join(n for n, _w in moved)
    return (f'{name}: {names} moved out of {", ".join(places)} (a title id folder, as an emulator lays mods out) into '
            f'mod folder{"s" if len(moved) > 1 else ""} of {"their" if len(moved) > 1 else "its"} own.')


def _unpacked(folder):
    try:
        lines = (folder / UNPACKED).read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError):
        return set()
    return {ln for ln in lines if ln and not ln.startswith('#')}


def _archive_key(a):
    st = a.stat()
    return f'{a.name}\t{st.st_size}\t{st.st_mtime_ns}'


def _note_unpacked(folder, a):
    p = folder / UNPACKED
    try:
        new = not p.exists()
        with open(p, 'a', encoding='utf-8') as f:
            if new:
                f.write('# Archives Play unpacked whose folder it moved or emptied: they are not unpacked again\n')
            f.write(_archive_key(a) + '\n')
    except OSError:
        pass


def _is_mod_top(folder):
    try:
        return any(d.is_dir() and d.name.lower() in MOD_TOP for d in folder.iterdir())
    except OSError:
        return False


def scan(game_dir, details=True):
    folder = mods_dir(game_dir)
    mods = [Mod(p) for p in mod_files.mod_folders(folder)]
    off = set(_names(game_dir, 'MODS_DISABLED'))
    ranked = order([m.name for m in mods], _names(game_dir, 'MODS_ORDER'))
    mods.sort(key=lambda m: ranked.index(m.name))
    main_id = _main_id(game_dir) if details else ''
    exefs_status = _status(game_dir, 'exefs.status') if details else {}
    plugins_status = _status(game_dir, 'plugins.status') if details else {}
    waiting = set(code_waiting(game_dir)) if details else set()
    for m in mods:
        m.enabled = m.name not in off
        if details:
            _details(m, main_id, exefs_status, plugins_status)
            m.cheat_file = next((f for mod, f in mod_files.cheat_files(folder, main_id[:16].upper()) if mod == m.name),
                                None) if main_id else None
            m.waiting = m.name in waiting
    return mods


def overlaps(mods):
    on = [m for m in mods if m.enabled and m.files]
    out = {m.name: [] for m in on}
    sets = {m.name: set(m.files) for m in on}
    for i, a in enumerate(on):
        for j, b in enumerate(on):
            if a is not b:
                n = len(sets[a.name] & sets[b.name])
                if n:
                    out[a.name].append((b.name, n, i < j))
    return out


def built_code(game_dir):
    try:
        return json.loads((Path(game_dir) / 'build-cache' / 'mod-code.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def code_waiting(game_dir):
    folder = Path(game_dir) / 'mods'
    if mods_dir(game_dir) != folder or not folder.is_dir():
        return []
    bid = mod_files.main_build_id(Path(game_dir) / 'exefs' / 'main')
    if not bid:
        return []
    off = set(_names(game_dir, 'MODS_DISABLED'))
    built = built_code(game_dir)
    out = []
    for key, sha in mod_files.code_record(folder, bid).items():
        mod = key.split('/', 1)[0]
        if mod not in off and built.get(key) != sha and mod not in out:
            out.append(mod)
    return out


def _unique(folder, name, file=False):
    p, k = folder / name, 2
    stem, suffix = (Path(name).stem, Path(name).suffix) if file else (name, '')
    while p.exists():
        p = folder / (f'{stem} ({k}){suffix}' if file else f'{name} {k}')
        k += 1
    return p


def _merge_into(src, dst):
    dst.mkdir(parents=True, exist_ok=True)
    for e in list(src.iterdir()):
        t = dst / e.name
        if t.is_dir() and e.is_dir():
            _merge_into(e, t)
        else:
            shutil.move(str(e), str(_unique(dst, e.name, file=True) if t.exists() else t))
    src.rmdir()


def unwrap(folder):
    inner = folder
    for _ in range(UNWRAP_DEPTH):
        if _is_mod_top(inner):
            break
        subs = [d for d in inner.iterdir() if d.is_dir()]
        if len(subs) != 1:
            return False
        inner = subs[0]
    else:
        if not _is_mod_top(inner):
            return False
    if inner == folder:
        return False
    top = next(p for p in [inner, *inner.parents] if p.parent == folder)
    aside = _unique(folder, '.unwrapping')
    top.rename(aside)
    inner = aside / inner.relative_to(top)
    _merge_into(inner, folder)
    if aside.exists():
        _merge_into(aside, folder)
    return True


WINDOWS_DEVICES = frozenset(('CON', 'PRN', 'AUX', 'NUL', *(f'{d}{n}' for d in ('COM', 'LPT') for n in '123456789¹²³')))


def windows_name_problem(name):
    if name.split('.')[0].rstrip(' ').upper() in WINDOWS_DEVICES:
        return 'Windows keeps that name for a device'
    if name != name.rstrip('. '):
        return 'Windows drops a dot or a space at the end of a name'
    bad = sorted({c for c in name if c in '<>:"|?*' or ord(c) < 32})
    if bad:
        return 'Windows allows no ' + ' '.join(c if ord(c) >= 32 else f'control character {ord(c)}' for c in bad) + ' in a name'
    return ''


def _safe_members(names, windows=None):
    if windows is None:
        windows = os.name == 'nt'
    for n in names:
        p = n.replace('\\', '/')
        if p.startswith('/') or re.match(r'^[A-Za-z]:', p) or '..' in p.split('/'):
            raise ModError(f'it holds a file outside its own folder ({n})')
        for part in p.split('/') if windows else ():
            why = windows_name_problem(part)
            if why:
                raise ModError(f'it holds a file Windows cannot keep under its name ({n}): {why}')


def _tar():
    if os.name == 'nt':
        t = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'tar.exe'
        return str(t) if t.is_file() else None
    return shutil.which('bsdtar')


def unpack(archive, dest):
    dest.mkdir(parents=True)
    try:
        if archive.suffix.lower() == '.zip':
            try:
                with zipfile.ZipFile(archive) as z:
                    _safe_members(z.namelist())
                    full = net.space_problem(dest, sum(i.file_size for i in z.infolist()), 'its files')
                    if full:
                        raise ModError(full)
                    z.extractall(dest)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as e:
                raise ModError(f'it is not a zip file the launcher can read ({e})')
        else:
            tar = _tar()
            if not tar:
                raise ModError(f'this PC has no tool for {archive.suffix} files: unpack it yourself into a folder of '
                               'the mods folder')
            flags = {'creationflags': 0x08000000} if os.name == 'nt' else {}
            r = subprocess.run([tar, '-tf', str(archive)], capture_output=True, text=True, errors='replace', **flags)
            if r.returncode:
                raise ModError(f'it could not be read ({r.stderr.strip()[:200] or "tar " + str(r.returncode)}): '
                               'unpack it yourself into a folder of the mods folder')
            _safe_members(r.stdout.splitlines())
            r = subprocess.run([tar, '-xf', str(archive), '-C', str(dest)], capture_output=True, text=True,
                               errors='replace', **flags)
            if r.returncode:
                raise ModError(f'it could not be unpacked ({r.stderr.strip()[:200] or "tar " + str(r.returncode)}): '
                               'unpack it yourself into a folder of the mods folder')
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise


def prepare(game_dir, log=None):
    folder = mods_dir(game_dir)
    done = []
    if not folder.is_dir():
        return done

    def note(text):
        done.append(text)
        if log:
            log(f'mods: {text}')

    seen = _unpacked(folder)
    for a in sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ARCHIVES):
        name = a.stem.strip().rstrip('.')
        target = folder / name
        try:
            if _archive_key(a) in seen:
                continue
        except OSError:
            continue
        why = windows_name_problem(name) if os.name == 'nt' and name else ''
        if why:
            note(f'{a.name} was not unpacked: no folder can be called {name} ({why}); rename the archive')
            continue
        if not name or target.exists():
            continue
        try:
            unpack(a, target)
        except (ModError, OSError) as e:
            note(f'{a.name} was not unpacked: {e}')
            continue
        try:
            moved = lift_title_mods(folder, target)
        except OSError as e:
            moved = []
            note(f'{target.name}: its files could not be moved out of their title id folder ({e}).')
        if moved:
            _note_unpacked(folder, a)
            note(f'{a.name} unpacked. ' + _moved_note(target.name, moved))
            continue
        unwrap(target)
        note(f'{a.name} unpacked into {target.name}.')
    loose = [p for p in folder.iterdir() if p.is_dir() and p.name.lower() in LOOSE_PARTS]
    if loose:
        target = _unique(folder, UNNAMED)
        target.mkdir()
        for p in loose:
            shutil.move(str(p), str(target / p.name.lower()))
        note(f'{", ".join(p.name for p in loose)} moved into a mod folder of its own, {target.name}: rename it as you '
             'like.')
    for d in mod_files.mod_folders(folder):
        if d.name.lower() in MOD_TOP or d.parent != folder or d.is_symlink() or getattr(d, 'is_junction', lambda: False)():
            continue
        try:
            moved = lift_title_mods(folder, d)
        except OSError as e:
            note(f'{d.name}: its files could not be moved out of their title id folder ({e}).')
            continue
        if moved:
            if not d.exists():
                for z in folder.iterdir():
                    if z.is_file() and z.suffix.lower() in ARCHIVES and z.stem.strip().rstrip('.') == d.name:
                        _note_unpacked(folder, z)
            note(_moved_note(d.name, moved))
            continue
        try:
            if unwrap(d):
                note(f'{d.name}: its files moved up to where the game looks for them.')
        except OSError as e:
            note(f'{d.name}: its files could not be moved up ({e}).')
    return done


STAGING = '.adding-mod'
STAGING_STALE = 24 * 3600


def _staging(folder):
    try:
        for old in folder.parent.glob(STAGING + '*'):
            if old.is_dir() and time.time() - old.stat().st_mtime > STAGING_STALE:
                shutil.rmtree(old, ignore_errors=True)
        stage = _unique(folder.parent, STAGING)
        stage.mkdir()
    except OSError:
        stage = _unique(folder, STAGING)
        stage.mkdir()
    return stage


def _move_in(made, folder, name):
    for attempt in range(3):
        target = _unique(folder, name)
        try:
            os.rename(made, target)
            return target
        except OSError as e:
            if e.errno == errno.EXDEV:
                shutil.move(str(made), str(target))
                return target
            if attempt == 2:
                raise
            time.sleep(0.3)


def add(game_dir, src, log=None):
    src = Path(src)
    folder = ensure_mods_dir(game_dir)
    if src.is_dir():
        try:
            src.resolve().relative_to(folder.resolve())
            raise ModError('it is in the mods folder already')
        except ValueError:
            pass
        name = src.name if src.name.lower() not in MOD_TOP else UNNAMED
    elif src.suffix.lower() in ARCHIVES:
        name = src.stem.strip().rstrip('.') or UNNAMED
    else:
        raise ModError('it is no archive (.zip, .7z or .rar) and no folder')
    why = windows_name_problem(name) if os.name == 'nt' else ''
    if why:
        raise ModError(f'no mod folder can be called {name} ({why}): rename it first')
    stage = _staging(folder)
    try:
        made = stage / 'mod'
        if not src.is_dir():
            unpack(src, made)
        elif src.name.lower() in MOD_TOP:
            made.mkdir()
            shutil.copytree(src, made / src.name.lower() if src.name.lower() in LOOSE_PARTS else made / src.name)
        else:
            shutil.copytree(src, made)
        inner = [m for _t, ms in title_mods(made) for m in ms]
        if inner:
            targets = [_move_in(m, folder, m.name) for m in inner]
        else:
            unwrap(made)
            targets = [_move_in(made, folder, name)]
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    if log:
        log(f'mods: added {src} as {", ".join(t.name for t in targets)}')
    return targets[0]

