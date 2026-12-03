# The function seeds and the .eh_frame_hdr reader: Copyright (c) 2026 Peiikai (MIT; see THIRD_PARTY_NOTICES.md).
import struct
from collections import OrderedDict

import numpy as np

from lifter import Insn, Lifter, Unsupported, hx
from nso import Nso, R_AARCH64_RELATIVE
from patches import cave_code

LIFT_CACHE = 1 << 16


def _read_encoded(img, off, enc, pc_base):
    fmt, app = enc & 0x0F, enc & 0x70
    if fmt == 0x0B:
        v, size = struct.unpack_from('<i', img, off)[0], 4
    elif fmt == 0x03:
        v, size = struct.unpack_from('<I', img, off)[0], 4
    elif fmt in (0x0C, 0x04):
        v, size = struct.unpack_from('<q' if fmt == 0x0C else '<Q', img, off)[0], 8
    else:
        raise ValueError(f'unsupported pointer encoding {enc:#x}')
    if app == 0x10:
        v += off
    elif app == 0x30:
        v += pc_base
    return v, size


def eh_frame_starts(img, hdr):
    if not hdr or hdr >= len(img):
        return []
    _, ptr_enc, cnt_enc, tbl_enc = img[hdr:hdr + 4]
    off = hdr + 4
    _, sz = _read_encoded(img, off, ptr_enc, hdr)
    off += sz
    count, sz = _read_encoded(img, off, cnt_enc, hdr)
    off += sz
    starts = []
    for _ in range(count):
        loc, sz = _read_encoded(img, off, tbl_enc, hdr)
        off += sz
        _, sz = _read_encoded(img, off, tbl_enc, hdr)
        off += sz
        starts.append(loc)
    return starts


def function_starts(nso, img):
    hdr = nso.eh_start if nso.eh_end > nso.eh_start else 0
    return set(eh_frame_starts(img, hdr)) | {value for _, info, shndx, value, _ in nso.syms if shndx and info & 0xF == 2}


class Module:
    def __init__(self, name, path, base, simd='c', plugin=False):
        self.name = name
        self.nso = Nso(str(path))
        if self.nso.eh_end <= self.nso.eh_start:
            self.nso.eh_start = 0
        self.base = base
        n = self.nso
        self.image = bytes(n.image)
        self.lo = base + n.text[0]
        self.hi = self.lo + n.text[1]
        self.words = np.frombuffer(self.image, dtype='<u4', count=n.text[1] // 4, offset=n.text[0])
        self.lifter = Lifter(base, simd)
        self._cache = OrderedDict()
        self.cave_seeds = ()
        self.cave_spans = ()
        self.cave_computed = 0
        self.plugin = plugin


    def add_caves(self, words, entries):
        n = self.nso
        start, end = n.text[0] + n.text[1], n.rodata[0]
        img = bytearray(self.image)
        runs, starts = set(), None
        for off, w in sorted(words.items()):
            if off % 4 or not n.text[0] <= off < end:
                raise ValueError(f'{self.name}+{off:#x}: a code cave outside .text and the padding after it '
                                 f'({self.name}+{n.text[0]:#x}..{self.name}+{end:#x})')
            if int.from_bytes(img[off:off + 4], 'little'):
                raise ValueError(f'{self.name}+{off:#x}: a code cave over a word that is not zero')
            if off < start and not any(lo <= off < hi for lo, hi in runs):
                lo, hi = self.zero_run(off, start)
                if starts is None:
                    starts = function_starts(n, self.image)
                if hi != start and hi not in starts:
                    raise ValueError(f'{self.name}+{off:#x}: a code cave in zeros inside a function ({self.name}+{lo:#x}..'
                                     f'{self.name}+{hi:#x} ends at no function start)')
                runs.add((lo, hi))
        code = bytearray(img)
        computed = []
        reached = cave_code(words, [e - self.base for e in entries],
                            lambda w, off: self.lifter.lift(w, self.base + off), self.base, computed=computed)
        entries = [*entries, *(self.base + off for off in computed)]
        self.cave_computed = len(computed)
        for off, w in words.items():
            img[off:off + 4] = w.to_bytes(4, 'little')
            if off in reached:
                code[off:off + 4] = w.to_bytes(4, 'little')
        self.image = bytes(img)
        self.hi = self.base + end
        self.words = np.frombuffer(bytes(code), dtype='<u4', count=(end - n.text[0]) // 4, offset=n.text[0])
        self.cave_seeds = (self.base + start, *(self.base + lo for lo, _ in sorted(runs)), *entries)
        self.cave_spans = ((self.base + start, self.base + end),
                           *((self.base + lo, self.base + hi) for lo, hi in sorted(runs)))
        self._cache.clear()
        return len(reached)

    def zero_run(self, off, end):
        lo, hi = off, off
        while lo > self.nso.text[0] and not int.from_bytes(self.image[lo - 4:lo], 'little'):
            lo -= 4
        while hi < end and not int.from_bytes(self.image[hi:hi + 4], 'little'):
            hi += 4
        return lo, hi

    def in_text(self, a):
        return self.lo <= a < self.hi and a % 4 == 0

    def in_image(self, a, n=1):
        return self.base <= a and a + n <= self.base + len(self.image)

    def word(self, a):
        return int(self.words[(a - self.lo) >> 2])

    def read(self, a, n, signed=False):
        o = a - self.base
        return int.from_bytes(self.image[o:o + n], 'little', signed=signed)


    def lift(self, a):
        ins = self._cache.get(a)
        if ins is not None:
            self._cache.move_to_end(a)
            return ins
        try:
            ins = self.lifter.lift(self.word(a), a)
        except Unsupported as e:
            ins = Insn('trap', f'rt_udf(c, {hx(a)}); /* {e} */')
        self._cache[a] = ins
        if len(self._cache) > LIFT_CACHE:
            self._cache.popitem(last=False)
        return ins


    def eh_frame_functions(self):
        return [self.base + loc for loc in eh_frame_starts(self.image, self.nso.eh_start)]

    def seeds(self):
        starts = set(self.eh_frame_functions())
        for _, info, shndx, value, _ in self.nso.syms:
            if shndx and (info & 0xF) == 2:
                starts.add(self.base + value)
        for _, typ, _, add in self.nso.relocs:
            if typ == R_AARCH64_RELATIVE:
                starts.add(self.base + add)
        starts.update(self.cave_seeds)
        if self.plugin and 12 in self.nso.dyn:
            starts.add(self.base + self.nso.dyn[12])
        return sorted(a for a in starts if self.in_text(a))
