#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../runtime/fatal_text.h"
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
    char reason[320], line[1024], note[256];
    snprintf(reason, sizeof reason, "Win32 %u (%s): %s", 1450u, "ERROR_NO_SYSTEM_RESOURCES",
             plat_commit_win_memory_advice(1450));
    snprintf(line, sizeof line, MEM_COMMIT_FATAL, "heap pages on first use", 0xffffffffffffffffull,
             0xffffffffffffffffull, 18446744073709551615ull, 999999.0, 999999.0, 999999.0, reason);
    within("commit", line, "commit 999999 of 999999 MB in use");
    within("commit", line, "this process 999999 MB");
    within("commit", line, "Win32 1450 (ERROR_NO_SYSTEM_RESOURCES)");
    snprintf(reason, sizeof reason, "Win32 %u (%s): %s", 1455u, "ERROR_COMMITMENT_LIMIT", plat_commit_win_memory_advice(1455));
    snprintf(line, sizeof line, MEM_COMMIT_FATAL, "heap pages on first use", 0xffffffffffffffffull,
             0xffffffffffffffffull, 18446744073709551615ull, 999999.0, 999999.0, 999999.0, reason);
    printf("COMMIT %s\n", line);
    within("commit", line, "Win32 1455 (ERROR_COMMITMENT_LIMIT)");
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
    snprintf(line, sizeof line, VK_LOST_FATAL, where, scene,
             "in a pass, fs ffffffffffffffff vs eeeeeeeeeeeeeeee");
    printf("LOST %s\n", line);
    char kept_scene[48];
    memset(kept_scene, 's', 40), kept_scene[40] = 0;
    within("device lost", line, kept_scene);
    within("device lost", line, "fs ffffffffffffffff vs eeeeeeeeeeeeeeee");
    const char *a = strstr(line, kept_scene), *h = strstr(line, "fs ffffffffffffffff");
    if (!a || !h || a > h || strstr(line, "sssssssssssssssssssssssssssssssssssssssss")) {
        printf("FAIL: device lost: the area is not before the hashes, or not cut to 40 characters\n");
        fails++;
    } else {
        printf("ok: device lost: the area (cut to 40) comes before the hashes\n");
    }
    snprintf(line, sizeof line, VK_LOST_FATAL, "the completion thread's read of the submissions' timeline",
             "ZoraFountain_Adult", "in a pass, fs 721041244d29b7f7 vs 0123456789abcdef");
    printf("LOST %s\n", line);
    within("device lost, as a player's", line, "in ZoraFountain_Adult, in a pass, fs 721041244d29b7f7 vs 0123456789abcdef");
    return fails != 0;
}
