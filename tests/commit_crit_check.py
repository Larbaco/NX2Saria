# needs: clang
import re
import sys

from c_build import RT, build, run

DESCRIPTION = """Check when the system's commit counts as low and critical for the textures (runtime/vk/vk_commit_crit.h),
how often a long critical stretch is logged, and the line a crash writes about it (vk_texture_commit_fatal_note(),
called by runtime/vk/vk_device.c fatal_note())."""


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    exe = build('commit_crit_check', '-O1', '-Wall', '-Wextra', '-Werror', include=['-I', str(RT / 'vk')])
    bad = run(exe) != 0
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
