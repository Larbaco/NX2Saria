import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = """Check that the upscaler waits for the replay workers before it reads what the draws collected.

With NX2SARIA_REPLAY_PIPE the submitting thread goes on past a group of draws while the workers still record it, and a
dispatch does not wait for them (runtime/vk/vk_exec.c pipe_op). The upscaler is entered from a dispatch, so
runtime/vk/vk_dlaa.c vk_dlaa_upscaler must call vk_exec_upscaler_wait before it reads the state the draws fill (the
upscaler's inputs in D, the per-object motion list read by mv_pass), and the wait must be counted among the waits the
perf lines name."""


def body(src, head):
    at = src.find(head)
    if at < 0:
        return None
    k = src.find('{', at)
    depth = 0
    for e in range(k, len(src)):
        depth += {'{': 1, '}': -1}.get(src[e], 0)
        if not depth:
            return src[k + 1:e]
    return None


def main():
    if '--help' in sys.argv:
        print(DESCRIPTION)
        return 0
    fails = []
    dlaa = (ROOT / 'runtime' / 'vk' / 'vk_dlaa.c').read_text(encoding='utf-8')
    up = body(dlaa, 'void vk_dlaa_upscaler(VkExec *ex')
    if up is None:
        fails.append('vk_dlaa_upscaler not found in runtime/vk/vk_dlaa.c')
    else:
        wait = up.find('vk_exec_upscaler_wait();')
        first_d = re.search(r'\bD\.', up)
        if wait < 0:
            fails.append('vk_dlaa_upscaler does not call vk_exec_upscaler_wait()')
        elif first_d and first_d.start() < wait:
            fails.append('vk_dlaa_upscaler reads D. before it waits for the replay workers')
        for later in ('prebloom_upscaler(', 'mv_pass(', 'evaluate('):
            at = up.find(later)
            if at >= 0 and wait >= 0 and at < wait:
                fails.append('vk_dlaa_upscaler calls %s before it waits for the replay workers' % later)

    exe = (ROOT / 'runtime' / 'vk' / 'vk_exec.c').read_text(encoding='utf-8')
    m = re.search(r'enum \{ (PW_[A-Z_, ]+) \};', exe)
    names = re.search(r'static const char \*const pw_name\[PW_N\] = \{([^}]*)\};', exe)
    if not m or not names:
        fails.append('the PW_ kinds or pw_name not found in runtime/vk/vk_exec.c')
    else:
        kinds = [k.strip() for k in m.group(1).split(',')]
        labels = re.findall(r'"([^"]*)"', names.group(1))
        if kinds[-1] != 'PW_N' or len(labels) != len(kinds) - 1:
            fails.append('%d PW_ kinds but %d names' % (len(kinds) - 1, len(labels)))
        elif 'PW_UPSCALER' not in kinds or labels[kinds.index('PW_UPSCALER')] != 'upscaler':
            fails.append('the upscaler wait has no PW_UPSCALER kind named "upscaler"')
        w = body(exe, 'void vk_exec_upscaler_wait(void)')
        if w is None or 'vk_exec_behind()' not in w or 'group_wait(PW_UPSCALER, 1)' not in w:
            fails.append('vk_exec_upscaler_wait does not wait for the groups (group_wait(PW_UPSCALER, 1)) when behind')
    pipe = body(exe, 'static int pipe_op(uint32_t op)')
    if pipe is None or 'OP_DISPATCH' not in pipe:
        fails.append('pipe_op no longer lets a dispatch go past the workers: see whether the upscaler wait is still needed')

    for f in fails:
        print('FAIL', f)
    print('upscaler_wait_check: %s' % ('FAILED' if fails else 'passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
