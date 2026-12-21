import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = """Check that the groups of draws the replay workers record get a mark at their start and at their end.

A lost device names the last pass marks the GPU started and finished (runtime/vk/vk_crumbs.c). The passes the replay
workers record have no marks of their own, so a hang inside one of their groups was reported only as "groups of draws
the replay workers recorded" between two other marks. Each group now gets one mark (runtime/vk/vk_exec.c
group_start(), vk_crumbs.c vk_group_mark_new()) whose start the first chunk writes as its first command and whose end
the last chunk writes as its last (chunk_record()): two marker writes a group, with VK_AMD_buffer_marker only, no
timestamp and no NVIDIA checkpoint. The mark is made on the submitting thread before the group is handed to the
workers, and the report describes it (describe_mark(), vk_pass_marks_hung()). Whether there are group marks at all is
runtime/vk/group_marks_pick.h gmp_pick() (NX2SARIA_GROUP_MARKS; tests/group_marks_pick_check.py)."""


def body(src, head):
    m = re.search(re.escape(head) + r'\s*\{', src)
    if not m:
        return None
    k = m.end() - 1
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
    crumbs = (ROOT / 'runtime' / 'vk' / 'vk_crumbs.c').read_text(encoding='utf-8')
    exe = (ROOT / 'runtime' / 'vk' / 'vk_exec.c').read_text(encoding='utf-8')
    vkh = (ROOT / 'runtime' / 'vk' / 'vk.h').read_text(encoding='utf-8')

    if not re.search(r'enum \{ VK_MARK_PASS = 1, VK_MARK_DISPATCH, VK_MARK_GROUP \};', vkh):
        fails.append('vk.h has no VK_MARK_GROUP kind')
    init = body(crumbs, 'static void pass_marks_init(VkCtx *c)') or ''
    if 'gmp_pick(cfg_get("NX2SARIA_GROUP_MARKS"), pm_amd, off, windows,' not in init or \
            'vk_caps.driver_id == VK_DRIVER_ID_AMD_PROPRIETARY' not in init or 'gm_on = gmp_on(pick);' not in init:
        fails.append('group marks are not decided by gmp_pick() from NX2SARIA_GROUP_MARKS, VK_AMD_buffer_marker '
                     '(pm_amd), the pass marks switch, the system and AMD\'s driver (pass_marks_init)')
    if 'gmp_reason(pick)' not in init:
        fails.append('the group marks start line does not give gmp_reason()')
    if 'group marks on' not in init or 'group marks off' not in init:
        fails.append('pass_marks_init does not log whether group marks are on')

    new = body(crumbs, 'VkPassMark *vk_group_mark_new(uint64_t fence)') or ''
    if not new.lstrip().startswith('if (!gm_on) return NULL;'):
        fails.append('vk_group_mark_new makes a mark while group marks are off')
    if 'VK_MARK_GROUP' not in new or '~(1u << VK_GAP_GROUP)' not in new:
        fails.append('vk_group_mark_new does not make a group record that leaves its own group out of the gap')
    if 'pt_timed[' not in new or '= 2' not in new:
        fails.append('vk_group_mark_new does not keep the pass timer off the group\'s slot')

    cmd = body(crumbs, 'void vk_pass_mark_cmd(VkCommandBuffer cb, uint32_t id, int end)') or ''
    first = body(cmd, 'if (end >= 3)')
    if first is None or 'write_marker' not in first or 'vkCmdWriteTimestamp' in first or 'set_checkpoint' in first \
            or 'return;' not in first:
        fails.append('a group mark (end 3 or 4) must write the marker alone and return before the timestamps')
    gcmd = body(crumbs, 'void vk_group_mark_cmd(VkCommandBuffer cb, uint32_t id, int end)') or ''
    if 'rec_pass_mark(cb, id, end ? 4 : 3)' not in gcmd:
        fails.append('vk_group_mark_cmd does not send ends 3 and 4 through rec_pass_mark')

    start = body(exe, 'static const op_hdr *group_start(VkExec *ex, const op_hdr *h, int depth)') or ''
    made = start.find('vk_group_mark_new(ex->fence)')
    put = start.find('__atomic_store_n(&Q.put')
    if made < 0 or put < 0 or made > put:
        fails.append('group_start must make the group\'s mark before it hands the group to the workers (Q.put)')
    if 'g->mark = gm ? gm->id : 0;' not in start:
        fails.append('group_start does not keep the mark\'s id in the group')
    if 'mesh += o->op == OP_DRAW_MESH' not in start:
        fails.append('group_start does not count the group\'s mesh draws')

    rec = body(exe, 'static void chunk_record(Chunk *c, int pool)') or ''
    begin = rec.find('ex->cb = vk_sync_worker_begin(pool);')
    m0 = rec.find('if (!c->idx) vk_group_mark_cmd(ex->cb, g->mark, 0);')
    loop = rec.find('for (uint32_t k = 0; k < c->nops;)')
    if begin < 0 or m0 < 0 or loop < 0 or not begin < m0 < loop:
        fails.append('the first chunk must write the group\'s start mark right after its command buffer begins')
    m1 = rec.find('if (c->idx == g->n - 1) vk_group_mark_cmd(ex->cb, g->mark, 1);')
    end = rec.find('vk_sync_worker_end(ex->cb);')
    bar = rec.rfind('vk_exec_barrier(ex);', 0, end if end >= 0 else len(rec))
    if m1 < 0 or end < 0 or not bar < m1 < end:
        fails.append('the last chunk must write the group\'s end mark after its last barrier, before its command buffer '
                     'ends')
    if rec.count('vk_group_mark_cmd(') != 2:
        fails.append('chunk_record must write exactly two group marks (%d)' % rec.count('vk_group_mark_cmd('))

    desc = body(crumbs, 'static void describe_mark(uint32_t id, char *o, size_t size)') or ''
    if 'm->kind == VK_MARK_GROUP' not in desc or 'replay workers recorded' not in desc:
        fails.append('describe_mark does not describe a group mark')
    hung = body(crumbs, 'void vk_pass_marks_hung(char *o, size_t size)') or ''
    if 'VK_MARK_GROUP' not in hung:
        fails.append('vk_pass_marks_hung does not name a group')

    for f in fails:
        print('FAIL', f)
    print('group_marks_check: %s' % ('FAILED' if fails else 'passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
