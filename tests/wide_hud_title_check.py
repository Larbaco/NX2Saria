# needs: clang
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from c_build import ROOT, compiler, environment, program
import runtime_include

DESCRIPTION = "Build and run tests/wide_hud_title_check.c: runtime/patches/wide_hud.c's second archive, the title screen's layouts"

ARCHIVE = 'UI/Layout2Archive/Title.Product.100.Nin_Ounce_NVN2.blarc.zs'
DICTIONARIES = 'Pack/ZsDic.pack.zs'


def game_args(folder):
    files = {f['path']: f for f in json.loads((folder / 'index.json').read_text(encoding='utf-8'))['files']}
    for rel in (ARCHIVE, DICTIONARIES):
        if rel not in files:
            raise SystemExit(f'{folder / "index.json"} has no {rel}')
    return [str(folder / 'romfs.bin')] + [str(files[rel][k]) for rel in (ARCHIVE, DICTIONARIES)
                                          for k in ('offset', 'size')]


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument('--romfs', type=Path, help='a folder with romfs.bin and index.json: also check the game\'s archive')
    args = ap.parse_args()
    work = ROOT / 'build' / 'test' / 'wide_hud'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / program('wide_hud_title_check')
    env = environment()
    sanitize = ['-fsanitize=undefined', '-fsanitize-trap=all', '-ftrivial-auto-var-init=pattern']
    if os.name != 'nt':
        sanitize.append('-fsanitize=address')
    rt = ROOT / 'runtime'
    subprocess.check_call([compiler(), '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                           '-Wno-bitwise-instead-of-logical', *sanitize, *runtime_include.flags(rt),
                           str(ROOT / 'tests' / 'wide_hud_title_check.c'), str(rt / 'patches' / 'wide_hud.c'), str(rt / 'hle' / 'sarc.c'),
                           '-o', str(exe), '-lzstd', '-lm'], env=env)
    run = [str(exe)] + (game_args(args.romfs) if args.romfs else [])
    return subprocess.run(run, env=env, timeout=300).returncode


if __name__ == '__main__':
    sys.exit(main())
