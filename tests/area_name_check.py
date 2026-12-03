# needs: clang
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = ('Build and run tests/area_name_check.c (runtime/hle/area_name.h alone), then check statically that an '
               "area's load names it for a lost device's fatal line in every session, not only with the perf trace.")


def body(text, head):
    i = text.index(head)
    return text[i:text.index('\n}\n', i)]


def main():
    cc = os.environ.get('CC') or shutil.which('clang') or shutil.which('cc')
    if not cc:
        print('area_name_check: no C compiler found', file=sys.stderr)
        return 2
    work = ROOT / 'build' / 'test' / 'area_name'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('area_name_check.exe' if os.name == 'nt' else 'area_name_check')
    subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', str(ROOT / 'tests' / 'area_name_check.c'), '-o',
                    str(exe)], check=True)
    rc = subprocess.run([str(exe)]).returncode
    romfs = (ROOT / 'runtime' / 'hle' / 'romfs.c').read_text(encoding='utf-8')
    perf = (ROOT / 'runtime' / 'diag' / 'perf.c').read_text(encoding='utf-8')
    device = (ROOT / 'runtime' / 'vk' / 'vk_device.c').read_text(encoding='utf-8')
    opened = body(romfs, 'uint32_t romfs_open(')
    note = body(romfs, 'static void scene_note(')
    named = body(perf, 'void perf_scene_name(')
    static = [
        ('romfs_open() notes every area load, whatever the trace',
         '\n    scene_note(p, (rt_trace & RT_TRACE_PERF) || stutter_map_on);' in opened),
        ('scene_note() names the area without the trace', 'perf_scene_name(name)' in note),
        ('scene_note() keeps perf_scene() (its stamp, the stutter map, its line) for the traced sessions',
         'if (traced) perf_scene(name);' in note),
        ('perf_scene_name() sets the name a lost device reads', 'snprintf(scene_now, sizeof scene_now' in named),
        ('perf_scene_name() says once that the naming is on', 'plat_xchg32(&told, 1)' in named),
        ("perf_scene_name() leaves the area's load stamp alone, which the memory freezes' hold reads",
         'area_load_ns' not in named),
        ("a lost device's fatal line reads the name", 'perf_scene_now(scene, sizeof scene)' in device),
    ]
    for what, ok in static:
        print(f'static: {what}: {"ok" if ok else "FAIL"}')
    return rc or int(not all(ok for _, ok in static))


if __name__ == '__main__':
    sys.exit(main())
