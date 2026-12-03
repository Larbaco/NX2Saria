from pathlib import Path

from lifter import Unsupported

PAGE = 0x1000


class PatchError(ValueError):
    pass


class FlagsDiffer(PatchError):
    pass


def adrp(pc, target, rd):
    imm = (target >> 12) - (pc >> 12)
    if not -(1 << 20) <= imm < (1 << 20):
        raise PatchError(f'{pc:#x}: patch page {target:#x} out of ADRP range')
    imm &= 0x1FFFFF
    return 0x90000000 | (imm & 3) << 29 | (imm >> 2) << 5 | rd


class Table:

    def __init__(self, sets=(), sites=None, page=0, spins=None, caves=None, bases=None):
        self.sets = list(sets)
        self.sites = sites or {}
        self.page = page
        self.spins = spins or {}
        self.caves = caves or {}
        self.bases = bases or {}

    def spins_for(self, name, base):
        return {base + b: base + h for b, h in self.spins.get(name, {}).items()}

    def for_module(self, name, base):
        out = {}
        for off, alts in self.sites.get(name, {}).items():
            a = base + off
            out[a] = [(k, [adrp(a, self.page, w[1]) if isinstance(w, tuple) else w for w in repl])
                      for k, repl, _ in alts]
        return out


def load(path, mods):
    sets, index, sites, spins, caves, owner = [], {}, {}, {}, {}, {}
    bases = {n: (b, s) for n, b, s in mods}
    for no, raw in enumerate(Path(path).read_text().splitlines(), 1):
        f = raw.split('#', 1)[0].split()
        if not f:
            continue
        where = f'{path}:{no}'
        if f[0] == 'set' and len(f) == 4:
            if f[1] in index:
                raise PatchError(f'{where}: set {f[1]} defined twice')
            index[f[1]] = len(sets)
            sets.append((f[1], f[2], int(f[3])))
        elif f[0] == 'site' and len(f) >= 6:
            if f[1] not in index:
                raise PatchError(f'{where}: unknown set {f[1]}')
            if f[2] not in bases:
                raise PatchError(f'{where}: module {f[2]} not in the layout')
            off, orig = int(f[3], 16), int(f[4], 16)
            repl = []
            for w in f[5:]:
                if w.startswith('@page:x'):
                    repl.append(('page', int(w[7:])))
                else:
                    repl.append(int(w, 16))
            alts = sites.setdefault(f[2], {}).setdefault(off, [])
            if any(k == index[f[1]] for k, _, _ in alts):
                raise PatchError(f'{where}: {f[2]}+{off:#x} patched twice by set {f[1]}')
            if alts and alts[0][2] != orig:
                raise PatchError(f'{where}: {f[2]}+{off:#x} expects {orig:08x}, an earlier line {alts[0][2]:08x}')
            alts.append((index[f[1]], repl, orig))
        elif f[0] == 'cave' and len(f) >= 5:
            if f[1] not in index:
                raise PatchError(f'{where}: unknown set {f[1]}')
            if f[2] not in bases:
                raise PatchError(f'{where}: module {f[2]} not in the layout')
            off = int(f[3], 16)
            if off % 4:
                raise PatchError(f'{where}: {f[2]}+{off:#x} is not word aligned')
            words = [int(w, 16) for w in f[4:]]
            taken = owner.setdefault(f[2], {})
            for i, w in enumerate(words):
                a = off + 4 * i
                if a in taken and taken[a][1] != w:
                    raise PatchError(f'{where}: {f[2]}+{a:#x} is written by the code caves of set '
                                     f'{sets[taken[a][0]][0]} and set {f[1]}, with other words')
                taken.setdefault(a, (index[f[1]], w))
            caves.setdefault(f[2], []).append((index[f[1]], off, words))
        elif f[0] == 'spin' and len(f) >= 4:
            if f[1] not in bases:
                raise PatchError(f'{where}: module {f[1]} not in the layout')
            mod, head = spins.setdefault(f[1], {}), int(f[2], 16)
            for b in f[3:]:
                b = int(b, 16)
                if b in mod:
                    raise PatchError(f'{where}: {f[1]}+{b:#x} is a back-edge twice')
                mod[b] = head
        else:
            raise PatchError(f'{where}: cannot parse {raw!r}')
    base, size = bases['main'][0], bases['main'][1]
    page = (base + size + PAGE - 1) & ~(PAGE - 1)
    nxt = min((b for _, b, _ in mods if b > base), default=None)
    if nxt is not None and page + PAGE > nxt:
        raise PatchError(f'no room for the patch page after main ({page:#x})')
    return Table(sets, sites, page, spins, caves, {n: b for n, b, _ in mods})


def check(table, mod, name):
    for off, [(_, _, want), *_] in table.sites.get(name, {}).items():
        a = mod.base + off
        if not mod.in_text(a):
            raise PatchError(f'{name}+{off:#x}: patch site outside .text')
        have = mod.word(a)
        if have != want:
            raise PatchError(f'{name}+{off:#x}: module has {have:08x}, the patch expects {want:08x}')
    for b, head in table.spins.get(name, {}).items():
        a = mod.base + b
        if not mod.in_text(a) or branch_target(mod.word(a), a) != mod.base + head:
            raise PatchError(f'{name}+{b:#x}: not a direct branch to the spin wait head {name}+{head:#x}')


def add_caves(table, mod, name):
    runs = table.caves.get(name)
    if not runs:
        return None
    words = {off + 4 * i: w for _, off, ws in runs for i, w in enumerate(ws)}
    lo, hi = min(words), max(words) + 4
    entries = set()
    for off, alts in table.sites.get(name, {}).items():
        for _, repl, _ in alts:
            last = repl[-1]
            if isinstance(last, tuple):
                continue
            t = branch_target(last & 0x7FFFFFFF if last >> 26 == 0x25 else last, mod.base + off)
            if t is not None and t - mod.base in words:
                entries.add(t)
    code = mod.add_caves(words, sorted(entries))
    sets = len({k for k, _, _ in runs})
    return (f'{name}: code caves of {sets} patch set{"s" if sets > 1 else ""}: {4 * len(words)} bytes in {len(runs)} '
            f'runs at {name}+{lo:#x}..{name}+{hi:#x}; {4 * code} bytes of code reached from {len(entries)} entry '
            f'points of patch sites, the rest data')


def cave_code(words, entries, lift, base, strict=None):
    code, todo = set(), list(entries)
    while todo:
        off = todo.pop()
        while off in words and off not in code:
            code.add(off)
            try:
                ins = lift(words[off], off)
            except Unsupported as e:
                if strict:
                    raise ValueError(f'the code at {strict}+{off:X} holds an instruction the lifter cannot take: '
                                     f'{e}') from None
                break
            if ins.kind in ('b', 'bcond', 'bl'):
                todo.append(ins.target - base)
            if ins.kind in ('b', 'br', 'ret', 'trap'):
                break
            off += 4
    return code


def branch_target(w, a):
    if w >> 26 == 0x05:
        return a + ((((w & 0x3FFFFFF) ^ 0x2000000) - 0x2000000) << 2)
    if w & 0xFF000010 == 0x54000000 or w & 0x7E000000 == 0x34000000:
        return a + ((((w >> 5) & 0x7FFFF) ^ 0x40000) - 0x40000 << 2)
    if w & 0x7E000000 == 0x36000000:
        return a + ((((w >> 5) & 0x3FFF) ^ 0x2000) - 0x2000 << 2)
    return None


def header_text(table, marker, plugins=False):
    lines = [f'// {marker}: code patch sets, generated by recomp/gen.py --patches. Do not edit or commit.',
             '#pragma once', '', f'#define RT_PATCH_COUNT {len(table.sets)}',
             f'#define RT_PATCH_PAGE {table.page:#x}ull',
             '// X(index, name, env switch, default)',
             '#define RT_PATCH_SETS(X) ' + ' '.join(f'X({i}, {n}, "{e}", {d})' for i, (n, e, d) in
                                                    enumerate(table.sets)), '']
    mod_sites = [(k, table.bases[name] + off, repl[0]) for name, offs in sorted(table.sites.items())
                 for off, alts in sorted(offs.items()) for k, repl, _ in alts
                 if table.sets[k][0].startswith('mod_') and len(repl) == 1 and not isinstance(repl[0], tuple)]
    if mod_sites and plugins:
        lines[-1:-1] = ['// X(set index, address, word)',
                        '#define RT_PATCH_MOD_SITES(X) ' + ' '.join(f'X({k}, {a:#x}ull, {w:#x}u)' for k, a, w in mod_sites)]
    runs = [(k, table.bases[name] + off, ws) for name, rs in sorted(table.caves.items()) for k, off, ws in rs]
    if runs:
        first, xs = 0, []
        for k, a, ws in runs:
            xs.append(f'X({k}, {a:#x}ull, {first}, {len(ws)})')
            first += len(ws)
        distinct = {(a + 4 * i) for _, a, ws in runs for i in range(len(ws))}
        lines[-1:-1] = [f'#define RT_PATCH_CAVE_BYTES {4 * len(distinct)}',
                        '#define RT_PATCH_CAVE_WORDS ' + ', '.join(f'{w:#x}u' for _, _, ws in runs for w in ws),
                        '// X(set index, address, first word, words)', '#define RT_PATCH_CAVES(X) ' + ' '.join(xs)]
    return '\n'.join(lines)
