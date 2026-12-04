import re
from collections import namedtuple

from .mod_archive import is_program

PARTS = ('romfs', 'romfslite', 'exefs', 'cheats')
TITLE = '0400486024dec000'
PLUGIN = re.compile(r'^subsdk\d$', re.I)

Root = namedtuple('Root', 'path name files patches plugins cheats main')
Layout = namedtuple('Layout', 'roots programs other')


def _root_of(segs):
    low = [s.lower() for s in segs]
    if 'exefs_patches' in low[:-1]:
        k = low.index('exefs_patches')
        if k >= 1 and low[k - 1] == 'atmosphere':
            return k - 1, 'exefs_patches', k
    for i in range(len(segs) - 1):
        if low[i] in PARTS:
            if i >= 3 and low[i - 3:i] == ['atmosphere', 'contents', TITLE]:
                return i - 3, low[i], i
            if i >= 2 and low[i - 2:i] == ['contents', TITLE]:
                return i - 2, low[i], i
            if i >= 1 and low[i - 1] == TITLE:
                return i - 1, low[i], i
            return i, low[i], i
    return None


def classify(names):
    roots, programs, other = {}, [], 0
    for n in names:
        p = n.replace('\\', '/')
        if not p or p.endswith('/'):
            continue
        segs = [s for s in p.split('/') if s and s != '.']
        if not segs:
            continue
        if is_program(p):
            programs.append(p)
            continue
        found = _root_of(segs)
        if not found:
            other += 1
            continue
        end, part, at = found
        key = '/'.join(segs[:end])
        r = roots.setdefault(key, {'files': 0, 'patches': 0, 'plugins': 0, 'cheats': 0, 'main': 0})
        leaf = segs[-1]
        low = leaf.lower()
        if part in ('romfs', 'romfslite'):
            r['files'] += 1
        elif part == 'cheats':
            r['cheats'] += low.endswith('.txt')
        elif low.endswith(('.ips', '.pchtxt')):
            r['patches'] += 1
        elif part == 'exefs' and len(segs) == at + 2 and PLUGIN.match(leaf):
            r['plugins'] += 1
        elif part == 'exefs' and len(segs) == at + 2 and low == 'main':
            r['main'] += 1
    out = [Root(k, k.rsplit('/', 1)[-1] if k else '', v['files'], v['patches'], v['plugins'], v['cheats'], v['main'])
           for k, v in sorted(roots.items())]
    return Layout(out, programs, other)


def has_code(root):
    return bool(root.patches or root.plugins or root.cheats)


def what(root):
    bits = []
    if root.files:
        bits.append(f'{root.files:,} game file{"s" if root.files > 1 else ""}')
    if root.patches:
        bits.append(f'{root.patches} code patch{"es" if root.patches > 1 else ""}')
    if root.plugins:
        bits.append(f'{root.plugins} code module{"s" if root.plugins > 1 else ""}')
    if root.cheats:
        bits.append(f'{root.cheats} cheat file{"s" if root.cheats > 1 else ""}')
    return ', '.join(bits) or 'nothing the game reads'
