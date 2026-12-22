# needs: clang
import subprocess
import sys

from c_build import ROOT, build, environment, run

sys.path[:0] = [str(ROOT), str(ROOT / 'recomp')]
from lifter import Lifter  # noqa: E402
from patches import load  # noqa: E402
from tools.check_content import GENERATED_MARKER  # noqa: E402

MAIN = 0x7000000000
SKIP_SITE, SPEED_SITE = 0x774b74, 0xafe1d8


def site_words(table, site, original):
    alternatives = table.sites['main'][site]
    assert len(alternatives) == 1, hex(site)
    key, words, have = alternatives[0]
    assert table.sets[key] == ('text_speed', 'NX2SARIA_TEXT_SPEED_PATCH', 1), table.sets[key]
    assert have == original, (hex(site), hex(have))
    return words


def lifted(name, site, words, page_reg, last_branch):
    body = []
    for j, word in enumerate(words):
        if isinstance(word, tuple):
            assert word == ('page', page_reg) and j == (1 if site == SPEED_SITE else 0), (hex(site), word)
            continue
        insn = Lifter(0, simd='c').lift(word, MAIN + site)
        if j == len(words) - 1 and last_branch:
            assert insn.kind != 'op' and word == 0x36000069, hex(word)
            continue
        assert insn.kind == 'op', (hex(site), hex(word), insn.kind)
        body.append('    ' + insn.code)
    return f'void {name}(Cpu *c) {{\n' + '\n'.join(body) + '\n}\n'


def main():
    table = load(ROOT / 'recomp/patches-v111.txt', [('main', MAIN, 0x4ea0000)])
    skip = site_words(table, SKIP_SITE, 0x36000074)
    speed = site_words(table, SPEED_SITE, 0xbd404e61)
    work = ROOT / 'build' / 'test' / 'text_speed'
    work.mkdir(parents=True, exist_ok=True)
    sites = work / 'sites.c'
    sites.write_text(f'// {GENERATED_MARKER}: the patch set text_speed lifted by tests/text_speed_check.py.\n'
                     '#include "cpu.h"\n#include "simd.h"\n\n'
                     + lifted('site_skip', SKIP_SITE, skip, 9, True) + '\n'
                     + lifted('site_speed', SPEED_SITE, speed, 22, False))
    env = environment()
    exe = build('text_speed_check', '-O1', '-Wall', '-Wno-unused-function', '-Wno-unused-variable',
                '-fno-strict-aliasing', sources=[sites], libs=['-lm'])
    rc = run(exe)
    return subprocess.run([str(exe), 'kept-off'], env=env).returncode or rc


if __name__ == '__main__':
    sys.exit(main())
