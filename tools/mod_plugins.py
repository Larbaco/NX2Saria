import argparse
import shutil
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recomp'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout import FIRST_BASE  # noqa: E402
from lifter import Lifter, Unsupported  # noqa: E402
from nso import Nso  # noqa: E402
from patches import cave_code  # noqa: E402
from cheats import fnv  # noqa: E402
from mod_files import plugin_files  # noqa: E402

DESCRIPTION = ('Code modules of the mods folder (exefs/subsdkN) to plugins the game is lifted with: each is checked, '
               'and the ones the lifted game can run are copied for recomp/gen.py.')
DT_INIT = 12
CODE_SVCS = {0x4B: 'CreateCodeMemory', 0x4C: 'ControlCodeMemory', 0x73: 'SetProcessMemoryPermission',
             0x74: 'MapProcessMemory', 0x77: 'MapProcessCodeMemory'}
R_AARCH64_RELATIVE = 1027
STB_WEAK = 2


def stores(w, rd):
    if w & 0xFFC00000 == 0xF9000000 or w & 0xFFE00C00 in (0xF8000000, 0xF8200800) or w & 0xFFE00400 == 0xF8000400 \
            or w & 0xFFFFFC00 == 0xC89FFC00:
        return w & 31 == rd and (w >> 5) & 31 != 31
    if w & 0xFFC00000 in (0xA9000000, 0xA9800000, 0xA8800000):
        return rd in (w & 31, (w >> 10) & 31) and (w >> 5) & 31 != 31
    return False


def imm21(w):
    d = ((w >> 29) & 3) | (((w >> 5) & 0x7FFFF) << 2)
    return d - (1 << 21) if d & (1 << 20) else d


def materialised(words):
    for o, w in words.items():
        if w & 0x9F000000 == 0x10000000:
            yield o, w & 31, o + imm21(w)
        elif w & 0x9F000000 == 0x90000000:
            rd, page = w & 31, (o & ~0xFFF) + (imm21(w) << 12)
            for k in range(1, 9):
                a = words.get(o + 4 * k, 0)
                if a & 0xFFC00000 == 0x91000000 and (a >> 5) & 31 == rd:
                    yield o + 4 * k, a & 31, page + ((a >> 10) & 0xFFF)
                    break


def entries(n, words):
    out = {n.dyn[DT_INIT]}
    for o, rd, t in materialised(words):
        if t in words and any(stores(words.get(o + 4 * k, 0), rd) for k in range(1, 13)):
            out.add(t)
    out.update(add for _, typ, _, add in n.relocs if typ == R_AARCH64_RELATIVE and add in words)
    return sorted(out)


def check(path):
    try:
        n = Nso(str(path))
    except Exception as e:
        raise ValueError(f'it is not a module the port can read ({type(e).__name__}: {e})') from None
    if n.needed:
        raise ValueError(f'it needs other modules ({", ".join(n.needed)})')
    imports = [s for s in n.imports() if s[1] >> 4 != STB_WEAK]
    if imports:
        raise ValueError(f'it imports {len(imports)} symbol{"s" if len(imports) > 1 else ""} (the first: '
                         f'{imports[0][0]}), which a plugin of the lifted game cannot reach')
    if DT_INIT not in n.dyn:
        raise ValueError('it has no DT_INIT, so nothing would start it')
    t0, tl = n.text
    words = {o: struct.unpack_from('<I', n.image, o)[0] for o in range(t0, t0 + tl, 4)}
    for o, w in words.items():
        if w & 0xFFE0001F == 0xD4000001 and (w >> 5) & 0xFFFF in CODE_SVCS:
            imm = (w >> 5) & 0xFFFF
            raise ValueError(f'it calls svc {imm:#x} ({CODE_SVCS[imm]}) at +{o:X}: it changes code memory, which the '
                             f'lifted game cannot follow')
    lifter = Lifter(FIRST_BASE, 'c')
    found = entries(n, words)
    code = cave_code(words, found, lambda w, o: lifter.lift(w, FIRST_BASE + o), FIRST_BASE, strict=path.name)
    return len(found), len(code), n.size


def build(exefs, files, out):
    taken = {p.name.lower(): 'the game' for p in Path(exefs).iterdir() if p.is_file()}
    if out.exists():
        shutil.rmtree(out)
    status, kinds = [], {}
    for mod, rel, f in files:
        data = f.read_bytes()
        key, content, name = fnv(f'{mod}/{rel}'.encode()), fnv(data), f.name.lower()
        kind, note = 'lifted', ''
        try:
            if name in taken:
                raise ValueError(f'its module {name} has the name of one of {taken[name]}')
            entries_n, words, size = check(f)
            out.mkdir(parents=True, exist_ok=True)
            (out / name).write_bytes(data)
            taken[name] = f'{mod}/{rel}'
            note = f'{size // 1024} KB, {entries_n} entry points, {4 * words} bytes of code reached from them'
        except (ValueError, Unsupported) as e:
            kind, note = 'unsupported', str(e)
        kinds[kind] = kinds.get(kind, 0) + 1
        status.append(f'{key}\t{content}\t{kind}\t{name}\t{note.replace(chr(9), " ")}')
        print(f'plugins: {kind:11} {mod}/{rel} ({note})')
    print(f'plugins: {len(files)} code modules: ' + ', '.join(f'{n} {k}' for k, n in sorted(kinds.items())))
    return status


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--exefs', type=Path, required=True)
    ap.add_argument('--mods', type=Path, required=True, help='the mods folder next to nx2saria.exe')
    ap.add_argument('--out', type=Path, required=True, help='the folder the plugins the game is lifted with go to')
    ap.add_argument('--status', type=Path, required=True)
    args = ap.parse_args()
    sys.stdout.reconfigure(errors='replace')
    status = build(args.exefs, plugin_files(args.mods), args.out)
    args.status.parent.mkdir(parents=True, exist_ok=True)
    args.status.write_text('\n'.join(status) + ('\n' if status else ''), encoding='utf-8')


if __name__ == '__main__':
    main()
