import collections
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OURS = re.compile(r'^(runtime|launcher|recomp|tools|tests)/')
OTHERS = ('runtime/third_party/', 'runtime/shaders/', 'runtime/nvn/nvn.h', 'tools/vendor/', 'tools/xlate/')
LIFTED = ('runtime/cpu.h', 'runtime/simd.h', 'runtime/simd_fp.h')
C, PY = ('.c', '.h', '.cpp', '.inc'), ('.py', '.pyw')
READ = C + PY + ('.cs', '.sh', '.ps1', '.yml', '.toml', '.txt', '.json', '.example', '.patch', '.comp', '.frag', '.vert',
                 '.glsl', '.mesh', '.task', '.rc')
WORD = re.compile(r'[A-Za-z_]\w*')
FUNCTION = re.compile(r'^(?:extern "C" )?(?!(?:return|else|typedef|goto|case)\b)[A-Za-z_][\w \t*]*?[ \t*]([A-Za-z_]\w*)\(')
MACRO = re.compile(r'^\s*#\s*define\s+([A-Za-z_]\w*)')
DEF = re.compile(r'^(?:async )?def\s+(\w+)')

KEPT = {
    'wWinMain': 'the entry point Windows calls',
    'COBJMACROS': 'read by the Windows headers',
    'ZSTD_STATIC_LINKING_ONLY': 'read by zstd.h',
    'VMA_IMPLEMENTATION': 'read by vk_mem_alloc.h',
    'VMA_STATIC_VULKAN_FUNCTIONS': 'read by vk_mem_alloc.h',
    'VMA_DYNAMIC_VULKAN_FUNCTIONS': 'read by vk_mem_alloc.h',
    'VMA_LEAK_LOG_FORMAT': 'read by vk_mem_alloc.h',
    'VMA_ASSERT_LEAK': 'read by vk_mem_alloc.h',
    '__asan_default_options': 'called by the address sanitizer',
    'is_fp_simd_dp': 'recomp/ is the key of every lifted build and of the execution profile: goes with its next change',
    'emit_asm_batch': 'recomp/ is the key of every lifted build and of the execution profile: goes with its next change',
}
DEFINE = re.compile(r'^\s*#\s*define\s+\w+\(([^)]*)\)((?:[^\n]*\\\n)*[^\n]*)', re.M)
BEFORE, AFTER = re.compile(r'(\w+)\s*##'), re.compile(r'##\s*(\w+)')


def pasted(text):
    starts, ends = set(), set()
    for params, body in DEFINE.findall(text):
        names = {p.strip() for p in params.split(',')}
        starts.update(set(BEFORE.findall(body)) - names)
        ends.update(set(AFTER.findall(body)) - names)
    return starts, ends


def definitions(path, lines):
    for i, line in enumerate(lines):
        if path.endswith(PY):
            m = DEF.match(line)
            if m:
                yield 'definition', m[1], i + 1
            continue
        m = MACRO.match(line)
        if m:
            yield 'definition', m[1], i + 1
            continue
        m = FUNCTION.match(line)
        end = m and re.search(r'[;{]', '\n'.join(lines[i:i + 12]))
        if end:
            yield 'definition' if end[0] == '{' else 'declaration', m[1], i + 1


def main():
    listed = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard'], cwd=ROOT, capture_output=True, text=True,
                            check=True).stdout.split('\n')
    seen, named, where = collections.Counter(), collections.Counter(), {}
    starts, ends = set(), set()
    for path in listed:
        if not path.endswith(READ) or path.startswith('docs/') or not (ROOT / path).is_file():
            continue
        text = (ROOT / path).read_text(encoding='utf-8', errors='replace')
        seen.update(WORD.findall(text))
        if path.endswith(C) and '##' in text:
            for found, one in zip((starts, ends), pasted(text)):
                found.update(one)
        if OURS.match(path) and path.endswith(C + PY) and not path.startswith(OTHERS + LIFTED):
            for kind, name, line in definitions(path, text.split('\n')):
                named[name] += 1
                if kind == 'definition':
                    where.setdefault(name, f'{path}:{line}')
    unused = sorted((at, name) for name, at in where.items() if seen[name] <= named[name] and name not in KEPT
                    and not name.startswith(tuple(starts)) and not name.endswith(tuple(ends)))
    for at, name in unused:
        print(f'FAIL {at}: {name} is defined and nothing uses it: delete it, or give KEPT its reason')
    for name in KEPT.keys() - where.keys():
        print(f'FAIL KEPT: {name} is not defined any more: take its line out')
    bad = len(unused) + len(KEPT.keys() - where.keys())
    print(f'unused_code_check: {len(where)} functions and macros, {len(KEPT)} kept with a reason, {bad} problems')
    return bad != 0


if __name__ == '__main__':
    sys.exit(main())
