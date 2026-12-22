# needs: clang
import re
import subprocess
import sys

from c_build import ROOT, build, environment

sys.path[:0] = [str(ROOT), str(ROOT / 'recomp')]
from lifter import Lifter  # noqa: E402
from patches import load  # noqa: E402
import runtime_include

MAIN, PAGE = 0x7000000000, 0x4ea0000
SITE, ORIGINAL, HOST = 0x774068, 0xf9400268, 0xef0

LAYOUT = '''// A stand-in for the generated layout.h (tests/wide_bars_check.py): main's image is a buffer of the test.
#pragma once
#include <stdint.h>
extern uint64_t test_main_base;
#define MOD_MAIN_BASE test_main_base
'''


def check_site():
    table = load(ROOT / 'recomp/patches-v111.txt', [('main', MAIN, PAGE)])
    names = [s[0] for s in table.sets]
    assert names.count('wide_bars') == 1, names
    key = names.index('wide_bars')
    assert table.sets[key] == ('wide_bars', 'NX2SARIA_PATCH_WIDE_BARS', 0), table.sets[key]
    mine = [(off, alts) for off, alts in table.sites['main'].items() if any(k == key for k, _, _ in alts)]
    assert [off for off, _ in mine] == [SITE], [hex(off) for off, _ in mine]
    alts = table.sites['main'][SITE]
    observer = names.index('fov_menu')
    assert [index for index, _, _ in alts] == [key, observer], alts
    _, words, original = alts[0]
    assert alts[1][1:] == (words, original), alts
    assert original == ORIGINAL, hex(original)
    assert len(words) == 2 and not isinstance(words[0], tuple) and not isinstance(words[1], tuple), words
    lifter = Lifter(0, simd='c')
    first, call = lifter.lift(words[0], MAIN + SITE), lifter.lift(words[1], MAIN + SITE)
    assert words[0] == ORIGINAL and first.kind == 'op' and 'c->x[8]' in first.code and 'c->x[19]' in first.code, first.code
    assert call.kind == 'bl' and call.target == MAIN + PAGE + HOST, (call.kind, call.target and hex(call.target))
    for off, alts in table.sites['main'].items():
        for k, repl, _ in alts:
            for w in repl:
                if isinstance(w, tuple) or (k in (key, observer) and off == SITE):
                    continue
                insn = lifter.lift(w, MAIN + off)
                assert not (insn.kind == 'bl' and insn.target == MAIN + PAGE + HOST), \
                    f'set {table.sets[k][0]} at {off:#x} calls the page\'s +{HOST:#x} too'
    users = sorted(p.name for p in (ROOT / 'runtime').rglob('*.c')
                   if re.search(r'RT_PATCH_PAGE\s*\+\s*0x%x\b' % HOST, p.read_text(encoding='utf-8', errors='replace')))
    assert users == ['patches.c'], users
    print(f'wide_bars_check: the site at main+{SITE:#x} keeps ldr x8, [x19] and calls the page\'s +{HOST:#x}; '
          'the FOV observer shares the call at the same site', flush=True)


def main():
    check_site()
    work = ROOT / 'build' / 'test' / 'wide_bars'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'layout.h').write_text(LAYOUT)
    env = environment()
    exe = build('wide_bars_check', '-O1', '-Wall', '-Wno-unused-function', '-fno-strict-aliasing',
                include=['-I', str(work), *runtime_include.flags()])
    subprocess.check_call([str(exe)], env=env)
    subprocess.check_call([str(exe), 'no-set'], env=env)
    return 0


if __name__ == '__main__':
    sys.exit(main())
