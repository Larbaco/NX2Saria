#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../runtime/fatal_text.h"
#include "../runtime/commit_parts.h"
#include "../runtime/platform/commit_error.h"

static int fails;

static void within(const char *what, const char *line, const char *last) {
    const char *at = strstr(line, last);
    size_t end = at ? (size_t)(at - line) + strlen(last) : 0;
    if (!at || end > FATAL_KEPT_CHARS) {
        printf("FAIL: %s: \"%s\" ends at %zu of %zu characters, past the %d the telemetry keeps\n", what, last, end,
               strlen(line), FATAL_KEPT_CHARS);
        fails++;
    } else {
        printf("ok: %s: \"%s\" ends at character %zu (line %zu)\n", what, last, end, strlen(line));
    }
}

int main(void) {
    char reason[320], line[1024], note[256], parts[200];
    const CommitPart widest[7] = {{"pipe cache", 999999}, {"host VMA", 999998}, {"C heap", 999997},
                                  {"GPU", 1}, {"heap", 2}, {"maps", 3}, {"other", 4}};
    commit_parts_text(parts, sizeof parts, 2592000, widest, 7, 2592000);
    snprintf(reason, sizeof reason, "Win32 %u (%s): %s", 1450u, "ERROR_NO_SYSTEM_RESOURCES",
             plat_commit_win_memory_advice(1450));
    snprintf(line, sizeof line, MEM_COMMIT_FATAL, "heap pages on first use", 0xffffffffffffffffull,
             0xffffffffffffffffull, 18446744073709551615ull, 999999.0, 999999.0, 999999.0, parts, reason);
    within("commit", line, "commit 999999 of 999999 MB in use");
    within("commit", line, "this process 999999 MB");
    within("commit", line, ", 2592000 s in");
    within("commit", line, "C heap 999997 MB at 2592000 s");
    within("commit", line, "Win32 1450 (ERROR_NO_SYSTEM_RESOURCES)");
    snprintf(reason, sizeof reason, "Win32 %u (%s): %s", 1455u, "ERROR_COMMITMENT_LIMIT", plat_commit_win_memory_advice(1455));
    snprintf(line, sizeof line, MEM_COMMIT_FATAL, "heap pages on first use", 0xffffffffffffffffull,
             0xffffffffffffffffull, 18446744073709551615ull, 999999.0, 999999.0, 999999.0, parts, reason);
    printf("COMMIT %s\n", line);
    within("commit", line, "Win32 1455 (ERROR_COMMITMENT_LIMIT)");
    const CommitPart player[7] = {{"GPU", 6918}, {"heap", 6910}, {"maps", 2675}, {"host VMA", 408},
                                  {"C heap", 90}, {"pipe cache", 622}, {"other", 4126}};
    commit_parts_text(parts, sizeof parts, 828, player, 7, 820);
    snprintf(line, sizeof line, MEM_COMMIT_FATAL, "physical memory", 0x734490000ull, 0x50000ull, 327680ull, 32842.0,
             32990.0, 19662.0, parts, reason);
    printf("COMMIT %s\n", line);
    within("commit, as a player's", line, ", 828 s in: GPU 6918, heap 6910, other 4126 MB at 820 s");
    within("commit, as a player's", line, "Win32 1455 (ERROR_COMMITMENT_LIMIT)");
    commit_parts_text(parts, sizeof parts, 14, player, 0, 0);
    if (strcmp(parts, ", 14 s in")) printf("FAIL: commit before the first memory report: \"%s\"\n", parts), fails++;
    else printf("ok: commit before the first memory report: the time alone\n");
    CommitPart boot[COMMIT_PARTS_MAX];
    int nb = commit_parts_now(boot, 13845, 1203, 6910, 2672);
    commit_parts_text(parts, sizeof parts, 75, boot, nb, 75);
    snprintf(line, sizeof line, MEM_COMMIT_FATAL, "physical memory", 0x542600000ull, 0x14f9000ull, 21991424ull, 23219.0,
             23232.0, 13845.0, parts, reason);
    printf("COMMIT %s\n", line);
    within("commit in the boot, before the first memory report", line, ", 75 s in: heap 6910, other 3060, maps 2672 MB at 75 s");
    within("commit in the boot, before the first memory report", line, "Win32 1455 (ERROR_COMMITMENT_LIMIT)");
    nb = commit_parts_now(boot, 9000, -1, 6910, 2672);
    if (nb != 4 || boot[0].mb != 0 || boot[3].mb != 0)
        printf("FAIL: no GPU figure counts 0, and the rest is never negative\n"), fails++;
    else printf("ok: no GPU figure counts 0, and the rest is never negative\n");
    if (commit_parts_now(boot, -1, 0, 6910, 2672)) printf("FAIL: no process figure gives no parts\n"), fails++;
    else printf("ok: no process figure gives no parts\n");
    char all[400];
    commit_parts_all(all, sizeof all, player, 7, 1, 1174, 227);
    if (strcmp(all, "GPU 6918, heap 6910, maps 2675, host VMA 408, C heap 90, pipe cache 622, other 4126 MB; pipelines 1174 "
                    "graphics, 227 compute"))
        printf("FAIL: the parts at a commit fatal, all of them: \"%s\"\n", all), fails++;
    else printf("ok: the parts at a commit fatal, all of them, and the pipelines\n");
    commit_parts_all(all, sizeof all, player, 0, 0, 0, 0);
    if (all[0]) printf("FAIL: no report yet gives an empty detail: \"%s\"\n", all), fails++;
    else printf("ok: no report yet gives an empty detail\n");
    char small[24];
    commit_parts_text(small, sizeof small, 828, player, 7, 820);
    if (strncmp(small, ", 828 s in", 10)) printf("FAIL: a short buffer keeps the time first: \"%s\"\n", small), fails++;
    else printf("ok: a short buffer keeps the time first: \"%s\"\n", small);
    int n = snprintf(note, sizeof note, VK_OOM_NOTE, 15, "device-local", 999999.0, 999999.0, 999999.0, 999999.0);
    n += snprintf(note + n, sizeof note - (size_t)n, VK_OOM_VRAM, 14, 999999.0, 999999.0, 999999.0, 999999.0);
    snprintf(note + n, sizeof note - (size_t)n, VK_OOM_MIRRORS, 999999.0);
    snprintf(line, sizeof line, VK_UPLOAD_FATAL, -1000011001, note);
    within("upload submit", line, "VRAM heap 14 (999999 MiB): use 999999 of 999999 MiB, VMA 999999 MiB");
    within("upload submit", line, "VRAM mirrors 999999 MiB");
    snprintf(line, sizeof line, VK_HELD_FATAL, 2147483647, 18446744073709551615ull, -1000011001, note);
    within("replay submit", line, "VRAM heap 14 (999999 MiB): use 999999 of 999999 MiB, VMA 999999 MiB");
    within("replay submit", line, "VRAM mirrors 999999 MiB");
    snprintf(line, sizeof line, VK_TRANSIENT_FATAL, 18446744073709551615ull, -1000011001, note);
    within("transient buffer", line, "VRAM heap 14 (999999 MiB): use 999999 of 999999 MiB, VMA 999999 MiB");
    within("transient buffer", line, "VRAM mirrors 999999 MiB");

    char where[160], scene[96];
    memset(where, 'w', 150), where[150] = 0;
    memset(scene, 's', 70), scene[70] = 0;
    char gtt[96];
    snprintf(gtt, sizeof gtt, VK_LOST_GTT_NOTE, 999999.0, 999999.0, 9999, 999999.0);
    snprintf(line, sizeof line, VK_LOST_FATAL, where, scene,
             "after a pass, fs ffffffffffffffff vs eeeeeeeeeeeeeeee", gtt);
    printf("LOST %s\n", line);
    char kept_scene[48];
    memset(kept_scene, 's', 40), kept_scene[40] = 0;
    within("device lost", line, kept_scene);
    within("device lost", line, "fs ffffffffffffffff vs eeeeeeeeeeeeeeee");
    within("device lost, with the GTT note", line, "; ENOMEM: GTT 999999/999999 MiB, 9999 spans 999999 MiB");
    const char *a = strstr(line, kept_scene), *h = strstr(line, "fs ffffffffffffffff");
    if (!a || !h || a > h || strstr(line, "sssssssssssssssssssssssssssssssssssssssss")) {
        printf("FAIL: device lost: the area is not before the hashes, or not cut to 40 characters\n");
        fails++;
    } else {
        printf("ok: device lost: the area (cut to 40) comes before the hashes\n");
    }
    snprintf(line, sizeof line, VK_LOST_FATAL, "the completion thread's read of the submissions' timeline",
             "ZoraFountain_Adult", "in a pass, fs 721041244d29b7f7 vs 0123456789abcdef", "");
    printf("LOST %s\n", line);
    within("device lost, as a player's", line, "in ZoraFountain_Adult, in a pass, fs 721041244d29b7f7 vs 0123456789abcdef");
    snprintf(gtt, sizeof gtt, VK_LOST_GTT_NOTE, 5813.0, 3306.0, 71, 5652.0);
    snprintf(line, sizeof line, VK_LOST_FATAL, "the completion thread's wait for a submission", "KokiriForest_Child",
             "after a pass, fs 4980266cc762b1ce vs f48200e46d841094", gtt);
    printf("LOST %s\n", line);
    within("device lost after the driver's ENOMEM, as a player's", line,
           "after a pass, fs 4980266cc762b1ce vs f48200e46d841094; ENOMEM: GTT 5813/3306 MiB, 71 spans 5652 MiB");
    char area[48];
    memset(area, 'a', 40), area[40] = 0;
    snprintf(gtt, sizeof gtt, VK_LOST_GTT_NOTE, 99999.0, 99999.0, 9999, 99999.0);
    snprintf(line, sizeof line, VK_LOST_FATAL, "the submit or the wait that brings GPU writes down to guest memory", area,
             "after a group of 99999 draws the replay workers recorded, 99999 of them mesh draws", gtt);
    printf("LOST %s\n", line);
    within("device lost, the longest place, a 40-character area, a group of draws and the GTT note", line,
           "; ENOMEM: GTT 99999/99999 MiB, 9999 spans 99999 MiB");
    return fails != 0;
}
