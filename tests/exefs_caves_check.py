# needs: clang, py:capstone, py:unicorn, py:numpy
import os
import random
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np
from unicorn import arm64_const as A

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests' / 'diff'))
sys.path.insert(0, str(ROOT / 'recomp'))
sys.path.insert(0, str(ROOT / 'tools'))
from common import BUF, BUF_SIZE, MSYS_BIN, Emu, compiler, run_harness  # noqa: E402
import cheats  # noqa: E402
import exefs_patches  # noqa: E402
import gen  # noqa: E402
import module  # noqa: E402
import patches  # noqa: E402
from layout import FIRST_BASE  # noqa: E402

BASE = FIRST_BASE
TEXT_END, RODATA, SIZE = 0xB8, 0x1000, 0x3000
SENTINEL = 0x7210000000
BID = '0123456789abcdef' + '0' * 48
F_A, F_B, F_C, F_D, F_E = 0x0, 0x20, 0x40, 0x60, 0x88
CAVE1, CAVE2, TABLE, CAVE3, CAVE4, CAVE6, CAVE5 = 0x100, 0x120, 0x140, 0x160, 0x180, 0x190, 0x1A0


def add(rd, rn, imm):
    return 0x91000000 | imm << 10 | rn << 5 | rd


def add_reg(rd, rn, rm):
    return 0x8B000000 | rm << 16 | rn << 5 | rd


def movz(rd, imm):
    return 0xD2800000 | imm << 5 | rd


def ldrb_reg(rt, rn, rm):
    return 0x38606800 | rm << 16 | rn << 5 | rt


def ldrb(rt, rn, imm):
    return 0x39400000 | imm << 10 | rn << 5 | rt


def strb(rt, rn):
    return 0x39000000 | rn << 5 | rt


def cmp_imm(rn, imm):
    return 0xF100001F | imm << 10 | rn << 5


def cmp_w_imm(rn, imm):
    return 0x7100001F | imm << 10 | rn << 5


def b_eq(at, target):
    return 0x54000000 | (((target - at) >> 2) & 0x7FFFF) << 5


def cmp_w(rn, rm):
    return 0x6B00001F | rm << 16 | rn << 5


def adr(rd, at, target):
    d = target - at
    return 0x10000000 | (d & 3) << 29 | ((d >> 2) & 0x7FFFF) << 5 | rd


def b(at, target, link=False):
    return (0x94000000 if link else 0x14000000) | ((target - at) >> 2) & 0x3FFFFFF


def b_ne(at, target):
    return 0x54000001 | (((target - at) >> 2) & 0x7FFFF) << 5


def cbz_w(rt, at, target):
    return 0x34000000 | (((target - at) >> 2) & 0x7FFFF) << 5 | rt


def cbnz_x(rt, at, target):
    return 0xB5000000 | (((target - at) >> 2) & 0x7FFFF) << 5 | rt


RET, STP, MOV_FP, LDP = 0xD65F03C0, 0xA9BF7BFD, 0x910003FD, 0xA8C17BFD
CSET_W3_NE = 0x1A9F07E3
FADD_H0 = 0x1EE22820

GAME = {
    F_A: [add(0, 0, 1), add(0, 0, 2), add(0, 0, 4), add(0, 0, 8), strb(0, 1), RET],
    F_B: [STP, MOV_FP, add(0, 0, 16), add(0, 0, 32), LDP, RET],
    F_C: [STP, MOV_FP, b(F_C + 8, F_A, True), b(F_C + 12, F_B, True), b(F_C + 16, F_D, True),
          b(F_C + 20, F_E, True), LDP, RET],
    F_D: [STP, MOV_FP, cmp_w(0, 2), b_ne(F_D + 12, F_D + 24), cbz_w(0, F_D + 16, F_D + 28), add(0, 0, 1),
          CSET_W3_NE, add_reg(0, 0, 3), LDP, RET],
    F_E: [STP, MOV_FP, cmp_w(0, 2), add(3, 3, 1), b_ne(F_E + 16, F_E + 24), add(0, 0, 2), add(19, 0, 1), add(0, 19, 0),
          b_eq(F_E + 32, F_E + 40), add(0, 0, 4), LDP, RET],
}
SITE1, SITE2, SITE3, SITE4, SITE5, SITE6 = F_A + 4, F_B + 8, F_B + 12, F_E + 12, F_E + 24, F_D + 20
GAP, GAP2 = 0x18, 0x38
JUMPS, BR_X17 = 0x200, 0xD61F0220
REORDER = {F_D + 8: [cbz_w(2, F_D + 8, F_D + 28)], F_D + 12: [cmp_w(0, 2)], F_D + 16: [b_ne(F_D + 16, F_D + 24)]}
CAVES = {
    CAVE1: [adr(10, CAVE1, TABLE), movz(11, 0), ldrb_reg(12, 10, 11), add_reg(0, 0, 12), add(11, 11, 1),
            cmp_imm(11, 4), b_ne(CAVE1 + 24, CAVE1 + 8), b(CAVE1 + 28, F_A + 12)],
    CAVE2: [add_reg(0, 0, 0), adr(9, CAVE2 + 4, TABLE + 4), ldrb(9, 9, 0), add_reg(0, 0, 9), RET],
    TABLE: [0x04030201, 0x00000005, b(TABLE + 8, F_C + 4)],
    CAVE3: [add(0, 0, 64), b(CAVE3 + 4, F_B + 16)],
    CAVE4: [STP, b(CAVE4 + 4, CAVE6, True), LDP, RET],
    CAVE6: [add(3, 3, 7), RET],
    CAVE5: [adr(9, CAVE5, TABLE), ldrb(9, 9, 0), add_reg(19, 0, 9), cmp_w_imm(19, 5), RET],
    GAP: [adr(9, GAP, GAP), RET],
}
SITES = {SITE1: b(SITE1, CAVE1), SITE2: b(SITE2, CAVE2, True), SITE3: cbnz_x(0, SITE3, CAVE3),
         SITE4: b(SITE4, CAVE4, True), SITE5: b(SITE5, CAVE5, True), SITE6: b(SITE6, GAP, True),
         **{a: ws[0] for a, ws in REORDER.items()}}


class FakeNso:
    def __init__(self):
        img = bytearray(SIZE)
        for at, ws in GAME.items():
            for i, w in enumerate(ws):
                img[at + 4 * i:at + 4 * i + 4] = w.to_bytes(4, 'little')
        self.image = bytes(img)
        self.text, self.rodata, self.data = (0, TEXT_END), (RODATA, 0x100), (0x2000, 0x100)
        self.syms = [(f'f{at:x}', 0x12, 1, at, 4 * len(ws)) for at, ws in GAME.items()]
        self.relocs = []
        self.eh_start = self.eh_end = 0


def pchtxt(writes):
    lines = [f'@nsobid-{BID[:16]}', '@flag offset_shift 0x100', '@enabled']
    for at, ws in sorted(writes.items()):
        lines.append(f'{at:08X} ' + b''.join(w.to_bytes(4, 'little') for w in ws).hex().upper())
    return '\n'.join(lines + ['@stop', ''])


def image_with(nso, words):
    img = bytearray(nso.image)
    for at, w in words.items():
        img[at:at + 4] = w.to_bytes(4, 'little')
    return bytes(img)


BUF0 = bytes(BUF_SIZE)


def emulate(image, entry, x, sp):
    e = Emu([(BASE, image)])
    mu = e.mu
    mu.mem_map(SENTINEL, 0x1000)
    mu.mem_write(BUF, BUF0)
    mu.reg_write_batch(list(zip(e.xregs, x)) + [(A.UC_ARM64_REG_SP, sp), (A.UC_ARM64_REG_NZCV, 0)])
    mu.emu_start(BASE + entry, SENTINEL, count=10000)
    if mu.reg_read(A.UC_ARM64_REG_PC) != SENTINEL:
        raise SystemExit(f'exefs_caves_check: Unicorn did not return from {BASE + entry:#x}')
    return (list(mu.reg_read_batch(e.xregs)), mu.reg_read(A.UC_ARM64_REG_SP),
            mu.reg_read(A.UC_ARM64_REG_NZCV) & 0xF0000000, zlib.crc32(bytes(mu.mem_read(BUF, BUF_SIZE))))


def compile_harness(work, chunk, entries, nsets):
    cc = compiler()
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    table = work / 'table.c'
    tests = [(e, on) for e in entries for on in (0, 1)]
    table.write_text('#include "cpu.h"\n' + f'uint8_t rt_patch_on[{nsets}];\n'
                     + ''.join(f'void {gen.fname(BASE + e)}(Cpu *c);\n' for e in entries)
                     + ''.join(f'static void t{k}(Cpu *c) {{ rt_patch_on[0] = {on}; {gen.fname(BASE + e)}(c); }}\n'
                               for k, (e, on) in enumerate(tests))
                     + 'GuestFn tests[] = {' + ','.join(f't{k}' for k in range(len(tests))) + '};\n'
                     + f'int ntests = {len(tests)};\n')
    (work / 'main_0000.c').write_text(chunk)
    objs = []
    for s in (work / 'main_0000.c', table, ROOT / 'tests' / 'diff' / 'harness.c', ROOT / 'runtime' / 'fma.c'):
        o = work / (s.stem + '.o')
        subprocess.check_call([cc, '-O1', '-fno-strict-aliasing', '-w', '-I', str(ROOT / 'runtime'), '-c', str(s),
                               '-o', str(o)], env=env)
        objs.append(str(o))
    exe = work / ('caves.exe' if os.name == 'nt' else 'caves')
    subprocess.check_call([cc, '-o', str(exe)] + objs, env=env)
    return exe, tests


def expect(cond, what):
    if not cond:
        raise SystemExit(f'exefs_caves_check: {what}')


def refused(tmp, mods, text, bad, why):
    bfile = tmp / 'bad.txt'
    bfile.write_text(text.replace('set mod_', 'set mod_x NX2SARIA_X 0\nset mod_', 1) + bad + '\n')
    try:
        t = patches.load(bfile, mods)
        patches.add_caves(t, module.Module('main', tmp / 'main', BASE, 'c'), 'main')
    except ValueError as e:
        expect(why in str(e), f'{bad!r} was refused for another reason: {e}')
        return
    raise SystemExit(f'exefs_caves_check: {bad!r} was not refused')


def main():
    nso = FakeNso()
    cheats.Nso = module.Nso = lambda path: nso
    mods = [('main', BASE, SIZE)]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        m = cheats.Main(tmp / 'main')
        one = {**{a: [w] for a, w in SITES.items()}, **CAVES}
        two = {F_C + 4: [b(F_C + 4, CAVE2 + 8)], CAVE2 + 8: [adr(0, CAVE2 + 8, 0), RET]}
        fp16 = {F_C + 24: [b(F_C + 24, 0x200, True)], 0x200: [FADD_H0, RET]}
        spill = {F_E + 20: [b(F_E + 20, GAP2, True)], GAP2: [adr(9, GAP2, GAP2), add(0, 0, 1), RET]}
        hook = {F_A + 16: [b(F_A + 16, GAP2 + 4)], GAP2 + 4: [b(GAP2 + 4, F_D)]}
        files = []
        for name, writes in (('one', one), ('same', one), ('two', two), ('fp16', fp16), ('spill', spill),
                             ('hook', hook)):
            f = tmp / name / 'exefs' / 'caves.pchtxt'
            f.parent.mkdir(parents=True)
            f.write_text(pchtxt(writes))
            files.append((name, 'exefs/caves.pchtxt', f))
        text, status = exefs_patches.build(m, BID, '', files)
        kinds = [s.split('\t')[2] for s in status]
        expect(kinds == ['code', 'code', 'unsupported', 'unsupported', 'unsupported', 'code'], f'the files are {kinds}')
        expect('runs on into the next one' in status[4], f'the cave that runs into a game function: {status[4]}')
        expect('overlaps the one of one/exefs/caves.pchtxt with other code' in status[2],
               f'the third file\'s note: {status[2]}')
        expect(all('124 bytes of code caves lifted' in s for s in status[:2]), f'the notes: {status[:2]}')
        expect('lifter cannot take' in status[3], f'the FP16 cave\'s note: {status[3]}')
        entry_hook = {F_E + 20: b(F_E + 20, GAP2, True), GAP2: adr(9, GAP2, GAP2), GAP2 + 4: RET, F_C: add(0, 0, 0)}
        expect(sorted(cheats.convert_lifting_caves(m, entry_hook)[1]) == [GAP2, GAP2 + 4],
               'a cave filling the zeros before a function with a hook at its entry was not taken')
        for writes, why in (({F_E + 20: b(F_E + 20, GAP2, True), F_B + 20: add(0, 0, 1), GAP2: adr(9, GAP2, GAP2),
                              GAP2 + 4: RET}, 'runs from the end of a game function'),
                            ({F_E + 20: b(F_E + 20, GAP2, True), GAP2: adr(9, GAP2, GAP2), GAP2 + 4: RET},
                             'ends at no function start')):
            image = m.image
            if why == 'ends at no function start':
                m.starts.discard(F_C)
            else:
                m.image = image[:F_B + 20] + b(F_B + 20, F_A).to_bytes(4, 'little') + image[F_B + 24:]
            try:
                cheats.convert_lifting_caves(m, writes)
            except ValueError as e:
                expect(why in str(e), f'a cave was refused for another reason: {e}')
            else:
                raise SystemExit(f'exefs_caves_check: a cave that {why} was taken')
            m.image = image
        m.starts.add(F_C)
        stub = {F_E + 20: b(F_E + 20, JUMPS, True), JUMPS: adr(17, JUMPS, JUMPS), JUMPS + 4: add(17, 17, 12),
                JUMPS + 8: BR_X17, JUMPS + 12: RET}
        lifted = cheats.convert_lifting_caves(m, stub)[1]
        computed = []
        patches.cave_code(lifted, [JUMPS], m.lift, cheats.BASE, computed=computed)
        expect(computed == [JUMPS + 12], f'the cave\'s jump to its own address plus 12 gave {computed}')
        hands = {F_E + 20: b(F_E + 20, JUMPS, True), JUMPS: adr(1, JUMPS, JUMPS + 16),
                 JUMPS + 4: adr(2, JUMPS + 4, JUMPS + 24), JUMPS + 8: b(JUMPS + 8, F_A, True), JUMPS + 12: RET, JUMPS + 16: STP, JUMPS + 20: RET,
                 JUMPS + 24: 0x6C6C6548, JUMPS + 28: 0x6F}
        lifted = cheats.convert_lifting_caves(m, hands)[1]
        computed = []
        patches.cave_code(lifted, [JUMPS], m.lift, cheats.BASE, computed=computed)
        expect(computed == [JUMPS + 16], f'the cave that hands its function and a string to a call gave {computed}, not '
                                         f'its function alone')
        try:
            cheats.convert_lifting_caves(m, {**stub, JUMPS + 4: add_reg(17, 17, 1)})
        except ValueError as e:
            expect('by an address it computes' in str(e), f'a computed jump into a cave was refused for another reason: {e}')
        else:
            raise SystemExit('exefs_caves_check: a cave that jumps into itself by an address it computes was taken')
        try:
            cheats.convert(m, {a: ws[0] for a, ws in REORDER.items()})
        except ValueError as e:
            expect('flags differently' in str(e), f'a cheat with the reordered block was refused for another reason: {e}')
        else:
            raise SystemExit('exefs_caves_check: a cheat whose sites change the flags was taken')
        pfile = tmp / 'patches.txt'
        pfile.write_text(text)

        table = patches.load(pfile, mods)
        mod = module.Module('main', tmp / 'main', BASE, 'c')
        patches.check(table, mod, 'main')
        summary = patches.add_caves(table, mod, 'main')
        print(summary)
        expect('128 bytes in 13 runs' in summary and '116 bytes of code reached from 7 entry points' in summary,
               'the caves are not what the two files wrote')
        starts = set((mod.lo + gen.discover(mod)[0] * 4).tolist())
        want = {BASE + a for a in (F_A, F_B, F_C, F_D, F_E, F_A + 12, F_B + 16, TEXT_END, CAVE1, CAVE2, CAVE3, CAVE4,
                                   CAVE5, CAVE6, GAP, GAP2, GAP2 + 4)}
        expect(want <= starts, f'discovery misses {sorted(hex(a) for a in want - starts)}')
        expect(BASE + CAVE1 + 8 not in starts, 'the cave\'s loop head became a function')
        expect(BASE + F_C + 4 not in starts, 'a data word of the caves split a game function')
        header = patches.header_text(table, 'marker')
        expect('#define RT_PATCH_CAVE_BYTES 128\n' in header and
               'RT_PATCH_CAVES(X) X(0, 0x7000000018ull, 0, 2) X(0, 0x7000000100ull, 2, 13) X(0, 0x7000000140ull, 15, 3) '
               'X(0, 0x7000000160ull, 18, 2) X(0, 0x7000000180ull, 20, 6) X(0, 0x70000001a0ull, 26, 5) '
               'X(1, 0x7000000018ull, 31, 2) ' in header,
               f'patches.h: {header}')

        plain = module.Module('main', tmp / 'main', BASE, 'c')
        expect(plain.hi == BASE + TEXT_END and not plain.cave_seeds, 'a module without caves changed')
        expect('RT_PATCH_CAVE' not in patches.header_text(patches.Table(table.sets), 'marker'),
               'patches.h without caves names them')
        refused(tmp, mods, text, f'cave mod_x main {CAVE1 + 4:x} 1', 'with other words')
        refused(tmp, mods, text, f'cave mod_x main {F_C:x} 1', 'over a word that is not zero')
        refused(tmp, mods, text, f'cave mod_x main {RODATA:x} 1', 'outside .text and the padding')

        fns = sorted(starts)
        gen._worker_init({'main': (str(tmp / 'main'), BASE, False)}, {'main': np.array(fns)}, table, {}, 1)
        e = gen._emitter('main')
        expect(e.mod.hi == BASE + RODATA and e.mod.cave_seeds, 'the worker\'s module has no caves')
        chunk = gen.chunk_text('main', 0, e, list(zip(fns, fns[1:] + [e.mod.hi])))
        nzcv = e.stats["flags_in_nzcv"]
        expect(nzcv == 17, f'{nzcv} functions keep their flags in c->nzcv, not the 5 game functions that enter caves (one '
               'of them the reordered block\'s) and the 12 that start in caves')
        work = ROOT / 'build' / 'test' / 'exefs_caves'
        work.mkdir(parents=True, exist_ok=True)
        exe, tests = compile_harness(work, chunk, [F_A, F_B, F_D, F_E, F_C], len(table.sets))
        caves_only = {a + 4 * i: w for a, ws in CAVES.items() for i, w in enumerate(ws)}
        loaded = image_with(nso, caves_only)
        img = work / 'main.bin'
        img.write_bytes(loaded)
        patched = image_with(nso, {**caves_only, **SITES})
        r = random.Random(7)
        cases, want = [], []
        for n in range(24):
            x = [r.getrandbits(64) for _ in range(31)]
            x[0] = (0, 4, r.randrange(1, 1 << 32), r.randrange(1, 1 << 32))[n % 4]
            x[1] = BUF + 0x8000 + r.randrange(0, 0x1000)
            x[2] = (x[0], 0, r.getrandbits(64))[n % 3]
            x[30] = SENTINEL
            sp = BUF + 0x3F000 - r.randrange(0, 0x100, 16)
            for k, (entry, on) in enumerate(tests):
                cases.append((k, 0, x, sp, 0, [0] * 32, True))
                want.append(emulate(patched if on else loaded, entry, x, sp))
        got, err = run_harness(exe, work, BUF0, cases, [(BASE, img)])
        expect(err is None and len(got) == len(cases), f'the lifted code did not run every case: {err}')
        bad = 0
        for (k, _, x, _, _, _, _), g, w in zip(cases, got, want):
            gx, gsp, gnz, _, gmem, _ = g
            wx, wsp, wnz, wmem = w
            if list(gx) != wx[:31] or gsp != wsp or gnz != wnz or gmem != wmem:
                bad += 1
                if bad <= 5:
                    entry, on = tests[k]
                    d = [f'x{j} {gx[j]:x}/{wx[j]:x}' for j in range(31) if gx[j] != wx[j]]
                    print(f'{gen.fname(BASE + entry)} set {"on" if on else "off"}: lifted/Unicorn {", ".join(d)} '
                          f'sp {gsp:x}/{wsp:x} nzcv {gnz:x}/{wnz:x} memory {gmem:x}/{wmem:x}')
        x0 = cases[len(tests)][2][0]
        off_a, on_a = want[len(tests)][0][0], want[len(tests) + 1][0][0]
        expect(off_a == x0 + 15 and on_a == x0 + 19, f'f_a gives {off_a - x0} more without the mod and {on_a - x0} '
               'with it, not 15 and 19')
        expect(not bad, f'{bad} of {len(cases)} cases differ between the lifted code and Unicorn')
        print(f'exefs_caves_check: ok ({len(cases)} cases, {len(fns)} functions, set off and on)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
