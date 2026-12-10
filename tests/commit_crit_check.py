# needs: clang
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'runtime'
MSYS_BIN = Path(r'C:\msys64\ucrt64\bin')
DESCRIPTION = """Check when the system's commit counts as low and critical for the textures (runtime/vk/vk_commit_crit.h),
how often a long critical stretch is logged, and the line a crash writes about it (vk_texture_commit_fatal_note(),
called by runtime/vk/vk_device.c fatal_note())."""


def compiler():
    if os.environ.get('CC'):
        return os.environ['CC']
    if os.name == 'nt' and (MSYS_BIN / 'clang.exe').exists():
        return str(MSYS_BIN / 'clang.exe')
    return shutil.which('clang') or 'clang'


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    work = ROOT / 'build' / 'test' / 'commit_crit'
    work.mkdir(parents=True, exist_ok=True)
    exe = work / ('commit_crit_check.exe' if os.name == 'nt' else 'commit_crit_check')
    env = dict(os.environ)
    if os.name == 'nt' and MSYS_BIN.exists():
        env['PATH'] = str(MSYS_BIN) + os.pathsep + env.get('PATH', '')
    subprocess.check_call([compiler(), '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(RT / 'vk'),
                           str(ROOT / 'tests' / 'commit_crit_check.c'), '-o', str(exe)], env=env)
    bad = subprocess.run([str(exe)], env=env).returncode != 0
    tex = (RT / 'vk' / 'vk_texture.c').read_text(encoding='utf-8')
    dev = (RT / 'vk' / 'vk_device.c').read_text(encoding='utf-8')
    checks = [
        ('vk_texture.c commit_is_low decides with cc_floor_mb, cc_low and cc_critical',
         all(f in tex for f in ('cc_floor_mb(commit_free_mb, limit)', 'cc_low(limit - used, want)',
                                'commit_critical = cc_critical(limit - used, want)'))),
        ('vk_texture.c crit_track paces its notes with cc_note_due', 'cc_note_due(CR.notes, t - CR.noted)' in tex),
        ('vk_texture.c keeps no floor of its own', not re.search(r'limit / 10 > 4096', tex)),
        ('vk_device.c fatal_note logs the commit state', 'vk_texture_commit_fatal_note(commit, sizeof commit)' in dev),
    ]
    for what, ok in checks:
        print(f'static: {what}: {"ok" if ok else "FAIL"}')
        bad = bad or not ok
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
