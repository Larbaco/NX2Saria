# needs: clang
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from c_build import ROOT, compiler, environment, program
import runtime_include

DESCRIPTION = ("Build and run tests/quit_menu_check.c: Quit Game in the game's own menus (runtime/ui/quit_menu_core.h, "
               'runtime/ui/quit_menu_text.c).')
DICTIONARIES = 'Pack/ZsDic.pack.zs'


def game_args(folder):
    files = {f['path']: f for f in json.loads((folder / 'index.json').read_text(encoding='utf-8'))['files']}
    if DICTIONARIES not in files:
        raise SystemExit(f'{folder / "index.json"} has no {DICTIONARIES}')
    archives = sorted(p for p in files if p.startswith('Mals/') and p.endswith('.sarc.zs'))
    if not archives:
        raise SystemExit(f'{folder / "index.json"} has no message archive (Mals/*.sarc.zs)')
    out = [str(folder / 'romfs.bin'), str(files[DICTIONARIES]['offset']), str(files[DICTIONARIES]['size'])]
    for rel in archives:
        out += [rel, str(files[rel]['offset']), str(files[rel]['size'])]
    return out


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--romfs', type=Path,
                    help="a folder with romfs.bin and index.json: also edit every message archive of the game")
    args = ap.parse_args()
    work = ROOT / 'build' / 'test' / 'quit_menu'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program('quit_menu_check')
    env = environment()
    sanitize = ['-fsanitize=undefined', '-fsanitize-trap=all', '-ftrivial-auto-var-init=pattern']
    if os.name != 'nt':
        sanitize.append('-fsanitize=address')
    rt = ROOT / 'runtime'
    subprocess.check_call([compiler(), '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-Wbitwise-instead-of-logical', *sanitize,
                           *runtime_include.flags(rt), str(ROOT / 'tests' / 'quit_menu_check.c'),
                           str(rt / 'ui' / 'quit_menu_text.c'), str(rt / 'hle' / 'sarc.c'), '-o', str(exe), '-lzstd'],
                          env=env)
    run = [str(exe)] + (game_args(args.romfs) if args.romfs else [])
    return subprocess.run(run, env=env, timeout=600).returncode


if __name__ == '__main__':
    sys.exit(main())
