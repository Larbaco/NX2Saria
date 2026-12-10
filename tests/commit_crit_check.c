#include <stdio.h>
#include <string.h>

#include "vk_commit_crit.h"

#define S 1000000000ull
static int failed;
#define CHECK(cond, ...) do { if (!(cond)) { failed++; printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int last_note_before_end(uint64_t critical_s, int *notes_out) {
    int notes = 0;
    uint64_t noted = 0, last = 0;
    for (uint64_t t = 1; t <= critical_s; t++)
        if (cc_note_due(notes, (t - noted) * S)) noted = last = t, notes++;
    *notes_out = notes;
    return (int)(critical_s - last);
}

int main(void) {
    double floor = cc_floor_mb(-1, 32705);
    CHECK(floor == 4096, "a 32705 MB limit has the 4096 MB floor: %.1f", floor);
    CHECK(cc_low(32705 - 31673, floor) && cc_critical(32705 - 31673, floor),
          "1032 MB free of 32705 MB is low and critical");
    CHECK(cc_critical(32705 - 31657, floor), "1048 MB free of 32705 MB is critical");
    CHECK(!cc_critical(2048, floor) && cc_critical(2047, floor) && cc_low(4095, floor) && !cc_low(4096, floor),
          "critical under 2048 MB free, low under 4096 MB");
    CHECK(!cc_low(25468 - 11278, cc_floor_mb(-1, 25468)), "14190 MB free of 25468 MB is not low");
    CHECK(cc_floor_mb(-1, 65536) > 6553 && cc_floor_mb(-1, 65536) < 6554, "a 64 GiB limit: a tenth of it");
    CHECK(cc_floor_mb(3000, 65536) == 3000, "NX2SARIA_TEX_COMMIT_FREE_MB sets the floor");

    int notes, gap = last_note_before_end(67 * 60, &notes);
    CHECK(notes == CC_NOTE_LINES + 3 && gap <= 600, "critical for 67 min: %d notes, the last %d s before the end", notes,
          gap);
    gap = last_note_before_end(25 * 60, &notes);
    CHECK(notes == 25 && gap < 60, "critical for 25 min: one note a minute (%d, last %d s before)", notes, gap);
    last_note_before_end(24 * 3600, &notes);
    CHECK(notes == CC_NOTE_LINES + CC_LATE_LINES, "a day critical stays limited: %d notes", notes);

    char o[320];
    cc_fatal_note(o, sizeof o, 1, 1, 1032, 32705, 4096, 1, 2412.4, 3);
    CHECK(!strcmp(o, "fatal: system commit critical for 2412 s: 1032 MB free of 32705 MB, the floor 4096 MB; critical "
                     "3 times this session"), "%s", o);
    cc_fatal_note(o, sizeof o, 1, 1, 3000, 32705, 4096, 0, 0, 2);
    CHECK(!strcmp(o, "fatal: system commit low: 3000 MB free of 32705 MB, the floor 4096 MB; critical 2 times this "
                     "session"), "%s", o);
    cc_fatal_note(o, sizeof o, 1, 0, 1032, 32705, 4096, 0, 0, 0);
    CHECK(!strcmp(o, "fatal: system commit critical: 1032 MB free of 32705 MB, the floor 4096 MB; textures are not "
                     "retired for it (NX2SARIA_TEX_COMMIT_RETIRE=0)"), "%s", o);
    cc_fatal_note(o, sizeof o, 1, 1, 9000, 32705, 4096, 0, 0, 0);
    CHECK(strstr(o, "fatal: system commit not low: 9000 MB free") == o, "%s", o);
    cc_fatal_note(o, sizeof o, 1, 1, -1, -1, 0, 0, 0, 0);
    CHECK(!strcmp(o, "fatal: system commit: not read yet"), "%s", o);
    cc_fatal_note(o, sizeof o, 0, 1, -1, -1, 0, 0, 0, 0);
    CHECK(strstr(o, "not watched") != NULL, "%s", o);

    printf("commit_crit_check: %s\n", failed ? "FAILED" : "passed");
    return failed != 0;
}
