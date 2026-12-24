# needs: clang
import re
import sys

from c_build import ROOT, build, run


def main():
    exe = build('play_gate_check', '-O1', '-Wall', '-Werror')
    return run(exe) | log_lines()


LOG_LINES = ['"vk: background builds paused in play: %llu frames, %llu builds deferred', '"vk: background builds rest in play: while the frame shown has %d draws or more', '"vk: background builds rest in play: off \\(']


def log_lines():
    src = ''.join((ROOT / 'runtime' / f).read_text(encoding='utf-8', errors='replace') for f in ['vk/vk_pipeline.c'])
    src = re.sub(r'"\s*\n\s*"', '', src)
    missing = [p for p in LOG_LINES if not re.search(p, src)]
    for p in missing:
        print('play_gate_check: FAIL: no log line matching %s in %s' % (p, ', '.join(['vk/vk_pipeline.c'])))
    return 1 if missing else 0


if __name__ == '__main__':
    sys.exit(main())
