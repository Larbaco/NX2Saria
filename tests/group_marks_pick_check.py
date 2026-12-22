# needs: clang
import sys

from c_build import RT, build, run

DESCRIPTION = """Check whether the replay workers' groups of draws get GPU marks (runtime/vk/group_marks_pick.h gmp_pick()).

NX2SARIA_GROUP_MARKS auto, unset or empty: on, except on Windows with AMD's proprietary driver, where they are off while
a crash rate is checked; 1: on; 0: off. Without VK_AMD_buffer_marker, or with NX2SARIA_PASS_CRUMBS=0, they are off
whatever the setting, and the reason the log line gives says which."""


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    exe = build('group_marks_pick_check', '-O1', '-Wall', '-Wextra', '-Werror', include=['-I', str(RT / 'vk')])
    return 1 if run(exe) != 0 else 0


if __name__ == '__main__':
    sys.exit(main())
