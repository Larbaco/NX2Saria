# needs: clang, py:capstone, py:unicorn, py:numpy, py:lz4
import os
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from unicorn import arm64_const as A

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests' / 'diff'))
sys.path.insert(0, str(ROOT / 'recomp'))
sys.path.insert(0, str(ROOT / 'tools'))
from common import MSYS_BIN, Emu, compiler  # noqa: E402
import cheats  # noqa: E402
import exefs_patches  # noqa: E402
import gen  # noqa: E402
import mod_files  # noqa: E402
import mod_plugins  # noqa: E402
import patches  # noqa: E402
from layout import FIRST_BASE, layout  # noqa: E402
from module import Module  # noqa: E402

BID = '0123456789abcdef' + '0' * 48
RODATA = 0x1000
DATA = 0x2000
SLOT = DATA
F_A, F_T, TEXT_END, CAVE, COMMON = 0x20, 0x40, 0x48, 0x100, 0x120
INIT, HOOK, STRING = 0x20, 0x40, 0x60
STACK, SENTINEL = 0x7300000000, 0x7210000000
DT_NEEDED, DT_HASH, DT_STRTAB, DT_SYMTAB, DT_INIT, DT_STRSZ, DT_SYMENT = 1, 4, 5, 6, 12, 10, 11


def le(*ws):
    return b''.join(w.to_bytes(4, 'little') for w in ws)


def add(rd, rn, imm):
    return 0x91000000 | imm << 10 | rn << 5 | rd


def movz(rd, imm):
    return 0xD2800000 | imm << 5 | rd


def adr(rd, at, target):
    d = target - at
    return 0x10000000 | (d & 3) << 29 | ((d >> 2) & 0x7FFFF) << 5 | rd


def b(at, target, link=False):
    return (0x94000000 if link else 0x14000000) | ((target - at) >> 2) & 0x3FFFFFF


def cbz_x(rt, at, target):
    return 0xB4000000 | (((target - at) >> 2) & 0x7FFFF) << 5 | rt


def svc(imm):
    return 0xD4000001 | imm << 5


RET, STP, MOV_FP, LDP, BR_X16, LDAR_X16 = 0xD65F03C0, 0xA9BF7BFD, 0x910003FD, 0xA8C17BFD, 0xD61F0200, 0xC8DFFE10
BR_X17 = 0xD61F0220
STLR_X9_X10 = 0xC89FFD49
DATA_WORD = 0x77617264


def nso(path, code, data=b'', init=True, needed=None, imports=(), funcs=(), weak=()):
    text = bytearray(code.ljust(8, b'\0'))
    text[4:8] = RODATA.to_bytes(4, 'little')
    ro = bytearray(0x800)
    names = list(imports) + list(weak)
    strtab = b'\0' + b''.join(n.encode() + b'\0' for n in names) + ((needed.encode() + b'\0') if needed else b'')
    syms = ([(0, 0, 0, 0)] + [(1, 0x12, 0, 0)] * len(imports) + [(1 + len(imports[0]) + 1 if imports else 1, 0x22, 0, 0)]
            * len(weak) + [(0, 0x12, 1, f) for f in funcs])
    dyn = [(DT_HASH, RODATA + 0x100), (DT_STRTAB, RODATA + 0x400), (DT_SYMTAB, RODATA + 0x200),
           (DT_STRSZ, len(strtab)), (DT_SYMENT, 24)]
    if init:
        dyn.append((DT_INIT, INIT))
    if needed:
        dyn.append((DT_NEEDED, len(strtab) - len(needed) - 1))
    struct.pack_into('<4s6i', ro, 0, b'MOD0', 0x40, DATA - RODATA, DATA - RODATA, 0x20, 0x20, 0)
    for i, (t, v) in enumerate(dyn + [(0, 0)]):
        struct.pack_into('<QQ', ro, 0x40 + 16 * i, t, v)
    struct.pack_into('<II', ro, 0x100, 1, len(syms))
    for i, (name, info, shndx, value) in enumerate(syms):
        struct.pack_into('<IBBHQQ', ro, 0x200 + 24 * i, name, info, 0, shndx, value, 4)
    ro[0x400:0x400 + len(strtab)] = strtab
    data = bytes(data.ljust(0x100, b'\0'))
    segs = [(bytes(text), 0), (bytes(ro), RODATA), (data, DATA)]
    head = bytearray(0x100)
    head[0:4] = b'NSO0'
    at = 0x100
    for i, (d, mem) in enumerate(segs):
        struct.pack_into('<III', head, 0x10 + 0x10 * i, at, mem, len(d))
        struct.pack_into('<I', head, 0x60 + 4 * i, len(d))
        at += len(d)
    head[0x40:0x60] = bytes.fromhex(BID)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(head) + b''.join(d for d, _ in segs))


GAME = {F_A: [STP, MOV_FP, add(0, 0, 1), b(F_A + 12, F_T, True), add(0, 0, 2), LDP, RET], F_T: [add(0, 0, 10), RET]}
SITE = F_A + 12


def game_code():
    code = bytearray(TEXT_END)
    code[0:4] = le(b(0, F_A))
    for at, ws in GAME.items():
        code[at:at + 4 * len(ws)] = le(*ws)
    return bytes(code)


def cave():
    stub = [adr(17, CAVE, CAVE), b(CAVE + 4, COMMON), b(CAVE + 8, F_T, True), b(CAVE + 12, SITE + 4)]
    common = [adrp(COMMON, SLOT, 16), add(16, 16, SLOT & 0xFFF), LDAR_X16, cbz_x(16, COMMON + 12, COMMON + 20), BR_X16,
              add(17, 17, 8), BR_X17]
    return {CAVE: stub, COMMON: common}


def adrp(pc, target, rd):
    imm = (target >> 12) - (pc >> 12)
    return 0x90000000 | (imm & 3) << 29 | ((imm >> 2) & 0x7FFFF) << 5 | rd


def plugin_code(hook=(add(0, 0, 100), RET), extra=(), page=False):
    code = bytearray(0x80)
    code[0:4] = le(b(0, INIT))
    take = [adrp(INIT, HOOK, 9), add(9, 9, HOOK & 0xFFF)] if page else [adr(9, INIT, HOOK)]
    init = [*take, movz(10, 0), STLR_X9_X10, adr(0, INIT + 4 * len(take) + 8, STRING), *extra, RET]
    code[INIT:INIT + 4 * len(init)] = le(*init)
    code[HOOK:HOOK + 4 * len(hook)] = le(*hook)
    code[STRING:STRING + 4] = le(DATA_WORD)
    return bytes(code)


def pchtxt(writes):
    lines = [f'@nsobid-{BID[:16]}', '@flag offset_shift 0x100', '@enabled']
    for at, ws in sorted(writes.items()):
        lines.append(f'{at:08X} ' + le(*ws).hex().upper())
    return '\n'.join(lines + ['@stop', ''])


DRIVER = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <sys/mman.h>
#endif
#include "cpu.h"
typedef struct { uint64_t a; GuestFn f; } Fn;
extern const Fn fns[];
extern const int nfns;
extern uint8_t rt_patch_on[];
void rt_dispatch(Cpu *c) {
    for (int i = 0; i < nfns; i++)
        if (fns[i].a == c->pc) { fns[i].f(c); return; }
    fprintf(stderr, "no function at %llx\n", (unsigned long long)c->pc);
    exit(3);
}
void rt_stub_call(Cpu *c, uint64_t target) { (void)c; (void)target; abort(); }
void rt_spin_gate(Cpu *c, uint64_t head) { (void)c; (void)head; }
void rt_svc(Cpu *c, uint32_t imm, uint64_t pc) { (void)c; (void)imm; (void)pc; }
void rt_brk(Cpu *c, uint32_t imm, uint64_t pc) { (void)c; (void)imm; (void)pc; abort(); }
void rt_udf(Cpu *c, uint64_t pc) { (void)c; fprintf(stderr, "udf at %llx\n", (unsigned long long)pc); exit(4); }
uint64_t rt_ticks(void) { return 0; }
volatile int g_fnprof;
void fnprof_hit(uint64_t addr, uint64_t lr, uint64_t x0) { (void)addr; (void)lr; (void)x0; }
static void *map_at(uint64_t addr, size_t len) {
    len = (len + 0xffff) & ~(size_t)0xffff;
#ifdef _WIN32
    void *p = VirtualAlloc((void *)addr, len, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
#else
    void *p = mmap((void *)addr, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0);
#endif
    if (p != (void *)addr) { fprintf(stderr, "map %llx failed\n", (unsigned long long)addr); exit(1); }
    return p;
}
static void load_at(const char *path, uint64_t addr) {
    FILE *f = fopen(path, "rb");
    if (!f) { perror(path); exit(1); }
    fseek(f, 0, SEEK_END);
    size_t n = (size_t)ftell(f);
    fseek(f, 0, SEEK_SET);
    void *p = map_at(addr, n);
    if (fread(p, 1, n, f) != n) exit(1);
    fclose(f);
}
int main(int argc, char **argv) {
    if (argc != 6) return 2;
    load_at(argv[1], strtoull(argv[2], 0, 16));
    load_at(argv[3], strtoull(argv[4], 0, 16));
    rt_patch_on[0] = (uint8_t)atoi(argv[5]);
    map_at(0x7300000000ull, 0x10000);
    static Cpu c;
    unsigned long long x0, entry;
    while (scanf("%llx %llx", &entry, &x0) == 2) {
        memset(&c, 0, sizeof c);
        c.x[0] = x0;
        c.x[30] = 0x7210000000ull;
        c.sp = 0x7300008000ull;
        c.excl_addr = ~0ull;
        rt_fpcr_sync(&c);
        c.pc = entry;
        rt_dispatch(&c);
        printf("%llx %llx %llx\n", (unsigned long long)c.x[0], (unsigned long long)c.x[30], (unsigned long long)c.sp);
    }
    return 0;
}
'''


def expect(cond, what):
    if not cond:
        raise SystemExit(f'exefs_plugins_check: {what}')


def emulate(images, entry, x0):
    e = Emu(images)
    mu = e.mu
    mu.mem_map(SENTINEL, 0x1000)
    mu.mem_map(STACK, 0x10000)
    mu.reg_write_batch([(A.UC_ARM64_REG_X0, x0), (A.UC_ARM64_REG_X30, SENTINEL), (A.UC_ARM64_REG_SP, STACK + 0x8000)])
    mu.emu_start(entry, SENTINEL, count=10000)
    expect(mu.reg_read(A.UC_ARM64_REG_PC) == SENTINEL, f'Unicorn did not return from {entry:#x}')
    return mu.reg_read(A.UC_ARM64_REG_X0), mu.reg_read(A.UC_ARM64_REG_X30), mu.reg_read(A.UC_ARM64_REG_SP)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        exefs, mods, plugins = tmp / 'exefs', tmp / 'mods', tmp / 'plugins'
        nso(exefs / 'main', game_code(), funcs=sorted(GAME))
        nso(exefs / 'sdk', le(RET, 0))
        lich = mods / mod_files.TITLE
        good = plugin_code()
        nso(lich / 'Armory' / 'exefs' / 'subsdk4', good)
        (lich / 'Armory' / 'exefs' / f'{BID[:40].upper()}.pchtxt').write_text(
            pchtxt({SITE: [b(SITE, CAVE)], **cave()}))
        nso(lich / 'Clash' / 'exefs' / 'subsdk4', good)
        nso(mods / 'Svc' / 'exefs' / 'subsdk5', plugin_code(extra=[svc(0x74)]))
        nso(mods / 'Needed' / 'exefs' / 'subsdk6', good, needed='libnx.so')
        nso(mods / 'NoInit' / 'exefs' / 'subsdk7', good, init=False)
        nso(mods / 'Import' / 'exefs' / 'subsdk8', good, imports=['nnMain'])
        nso(mods / 'Bad' / 'exefs' / 'subsdk9', plugin_code(hook=(DATA_WORD, RET)))
        nso(mods / 'Adrp' / 'exefs' / 'subsdk3', plugin_code(hook=(DATA_WORD, RET), page=True))
        nso(mods / 'Jit' / 'exefs' / 'subsdk2', plugin_code(extra=[svc(0x4B)]))
        nso(mods / 'Weak' / 'exefs' / 'SubSdk1', good, weak=['__cxa_finalize'])
        (lich / 'Twin' / 'romfs').mkdir(parents=True)
        (mods / 'Twin' / 'romfs').mkdir(parents=True)
        twins = [d for d in mod_files.mod_folders(mods) if d.name == 'Twin']
        expect(len(twins) == 1 and twins[0].parent == mods, f'a mod in the title id\'s folder and one of the same name at '
               f'the top: {twins}')
        files = mod_files.plugin_files(mods)
        expect([m for m, _, _ in files] == ['Adrp', 'Armory', 'Bad', 'Clash', 'Import', 'Jit', 'Needed', 'NoInit', 'Svc',
                                            'Weak'],
               f'the plugins found: {[m for m, _, _ in files]} (the Lichii folder holds Armory and Clash)')
        lines = mod_plugins.build(exefs, files, plugins)
        status = {line.split('\t')[3]: line.split('\t') for line in lines if 'has the name of' not in line}
        why = {'subsdk9': 'the lifter cannot take', 'subsdk5': 'svc 0x74', 'subsdk6': 'needs other modules',
               'subsdk7': 'no DT_INIT', 'subsdk8': 'imports 1 symbol ', 'subsdk3': 'the lifter cannot take',
               'subsdk2': 'svc 0x4b'}
        for name, text in why.items():
            expect(status[name][2] == 'unsupported' and text in status[name][4], f'{name}: {status[name][2:]}')
        refused = [line for line in lines if 'has the name of' in line]
        expect(len(refused) == 1 and 'Armory/exefs/subsdk4' in refused[0], f'the second subsdk4: {refused}')
        expect(status['subsdk1'][2] == 'lifted', f'a weak import refused the plugin: {status["subsdk1"][2:]}')
        expect(sorted(p.name for p in plugins.iterdir()) == ['subsdk1', 'subsdk4'],
               'the plugins folder holds other than subsdk1 and subsdk4')
        expect('2 entry points' in status['subsdk4'][4], f'subsdk4: {status["subsdk4"][4]}')

        plain, with_plugins = layout(exefs), layout(exefs, plugins)
        expect(layout(exefs, tmp / 'none') == plain, 'a layout without plugins changed')
        expect(with_plugins[:len(plain)] == plain and with_plugins[-1][0] == 'subsdk4' and
               with_plugins[-1][1] > plain[-1][1], f'the plugin is not after the sdk: {with_plugins}')
        pbase = with_plugins[-1][1]

        m = cheats.Main(exefs / 'main')
        text, _ = exefs_patches.build(m, BID, '', mod_files.patch_files(mods))
        pfile = tmp / 'patches.txt'
        pfile.write_text(text)
        table = patches.load(pfile, with_plugins)
        site_line = f'X(0, {FIRST_BASE + SITE:#x}ull, {b(SITE, CAVE):#x}u)'
        expect(site_line in patches.header_text(table, 'm', plugins=True) and
               'RT_PATCH_MOD_SITES' not in patches.header_text(table, 'm'),
               'the site words for the plugin go into patches.h with plugins only')
        main_mod = Module('main', exefs / 'main', FIRST_BASE, 'c')
        patches.check(table, main_mod, 'main')
        expect(patches.add_caves(table, main_mod, 'main'), 'no caves in main')
        plug = Module('subsdk4', plugins / 'subsdk4', pbase, 'c', plugin=True)
        mods_ = []
        for mod, patched in ((main_mod, table.for_module('main', FIRST_BASE)), (plug, {})):
            starts = set((mod.lo + gen.discover(mod)[0] * 4).tolist())
            mods_.append((mod, starts, gen.Emitter(mod, starts, patched)))
        expect(FIRST_BASE + CAVE + 8 in mods_[0][1], 'the stub\'s replayed instruction, which the cave reaches with '
               'adr x17 and add x17, x17, #8, is no function')
        pstarts = mods_[1][1]
        expect({pbase + INIT, pbase + HOOK} <= pstarts, f'the plugin\'s DT_INIT or hook is no function: {sorted(hex(a - pbase) for a in pstarts)}')
        work = ROOT / 'build' / 'test' / 'exefs_plugins'
        work.mkdir(parents=True, exist_ok=True)
        cc = compiler()
        env = dict(os.environ)
        if os.name == 'nt' and MSYS_BIN.exists():
            env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
        srcs, fnlist = [], []
        for mod, starts, e in mods_:
            fns = sorted(starts)
            path = work / f'{mod.name}.c'
            path.write_text(gen.chunk_text(mod.name, 0, e, list(zip(fns, fns[1:] + [mod.hi]))))
            srcs.append(path)
            fnlist += fns
        (work / 'table.c').write_text('#include "cpu.h"\nuint8_t rt_patch_on[1];\n'
                                      + ''.join(f'void {gen.fname(a)}(Cpu *c);\n' for a in fnlist)
                                      + 'typedef struct { uint64_t a; GuestFn f; } Fn;\nconst Fn fns[] = {'
                                      + ', '.join(f'{{{a:#x}ull, {gen.fname(a)}}}' for a in fnlist) + '};\n'
                                      + f'const int nfns = {len(fnlist)};\n')
        (work / 'driver.c').write_text(DRIVER)
        objs = []
        for s in srcs + [work / 'table.c', work / 'driver.c', ROOT / 'runtime' / 'fma.c']:
            o = work / (s.stem + '.o')
            subprocess.check_call([cc, '-O1', '-fno-strict-aliasing', '-w', '-I', str(ROOT / 'runtime'), '-c', str(s),
                                   '-o', str(o)], env=env)
            objs.append(str(o))
        exe = work / ('plugins.exe' if os.name == 'nt' else 'plugins')
        subprocess.check_call([cc, '-o', str(exe)] + objs, env=env)

        cave_words = {at + 4 * i: w for at, ws in cave().items() for i, w in enumerate(ws)}
        main_img, plug_img = bytearray(main_mod.image), bytes(plug.image)
        r = random.Random(3)
        xs = [r.getrandbits(32) for _ in range(8)]
        results = {}
        for slot in (0, pbase + HOOK):
            main_img[SLOT:SLOT + 8] = slot.to_bytes(8, 'little')
            (work / 'main.bin').write_bytes(main_img)
            (work / 'plugin.bin').write_bytes(plug_img)
            for on in (0, 1):
                emu_main = bytearray(main_img)
                if on:
                    emu_main[SITE:SITE + 4] = le(b(SITE, CAVE))
                for a, w in cave_words.items():
                    emu_main[a:a + 4] = le(w)
                p = subprocess.run([str(exe), str(work / 'main.bin'), f'{FIRST_BASE:x}', str(work / 'plugin.bin'),
                                    f'{pbase:x}', str(on)], input=''.join(f'{FIRST_BASE + F_A:x} {x:x}\n' for x in xs),
                                   capture_output=True, text=True)
                expect(p.returncode == 0, f'slot {slot:#x}, set {on}: the lifted code failed: {p.stderr.strip()}')
                got = [tuple(int(v, 16) for v in line.split()) for line in p.stdout.split('\n') if line]
                want = [emulate([(FIRST_BASE, bytes(emu_main)), (pbase, plug_img)], FIRST_BASE + F_A, x) for x in xs]
                expect(got == want, f'slot {slot:#x}, set {on}: lifted {got[:2]} against Unicorn {want[:2]}')
                results[(slot != 0, on)] = got[0][0] - xs[0]
        expect(results == {(False, 0): 13, (False, 1): 13, (True, 0): 13, (True, 1): 101},
               f'what f_a adds: {results} (13 the game, 101 the plugin\'s hook)')
        print(f'exefs_plugins_check: ok (8 refusals, the plugin after the sdk at {pbase:#x}, {len(xs)} cases for each '
              'of the slot empty or set and the set off or on)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
