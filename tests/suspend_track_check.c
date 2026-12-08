#include <stdio.h>
#include <string.h>

#include "suspend_track.h"

#define S 1000000000ull
static int failed;
#define CHECK(cond, ...) do { if (!(cond)) { failed++; printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    SuspendTrack t;

    st_start(&t, 100 * S, 5 * S, 1);
    int gaps = 0;
    for (int i = 1; i <= 600; i++) {
        uint64_t now = (100 + (uint64_t)i) * S;
        if (st_due(&t, now) && st_sample(&t, now, 5 * S, 1)) gaps++;
    }
    CHECK(gaps == 0 && t.resumes == 0 && st_total_s(&t, 5 * S, 1) == 0, "an awake session has no gap: %d", gaps);

    st_start(&t, 0, 0, 1);
    CHECK(!st_due(&t, S / 2) && st_due(&t, S), "samples are due once a second");
    CHECK(st_sample(&t, S, 29 * S, 1) == 0 && t.resumes == 0, "29 s asleep is under the gap");
    CHECK(st_total_s(&t, 29 * S, 1) == 29, "but it counts in the total: %lld", (long long)st_total_s(&t, 29 * S, 1));
    uint64_t g = st_sample(&t, 2 * S, 29 * S + 3600 * S, 1);
    CHECK(g == 3600 * S && t.resumes == 1 && st_line_due(&t), "a 3600 s gap: %llu", (unsigned long long)g);
    CHECK(st_total_s(&t, 29 * S + 3600 * S, 1) == 3629, "total after it: %lld",
          (long long)st_total_s(&t, 29 * S + 3600 * S, 1));

    st_start(&t, 0, 7 * S, 1);
    uint64_t asleep = 7 * S;
    int lines = 0;
    for (int i = 1; i <= 8; i++) {
        asleep += 100 * S;
        CHECK(st_sample(&t, (uint64_t)i * 10 * S, asleep, 1) == 100 * S, "gap %d", i);
        lines += st_line_due(&t);
    }
    CHECK(t.resumes == 8 && lines == SUSPEND_LINES, "8 resumes, %d lines", lines);
    CHECK(st_total_s(&t, asleep, 1) == 800, "total of 8 gaps: %lld", (long long)st_total_s(&t, asleep, 1));

    st_start(&t, 0, 500 * S, 1);
    CHECK(st_sample(&t, S, 400 * S, 1) == 0 && t.resumes == 0, "a clock that goes backwards is no gap");
    CHECK(st_sample(&t, 2 * S, 400 * S + 60 * S, 1) == 60 * S, "the next growth counts from the lower reading");
    CHECK(st_total_s(&t, 460 * S, 1) == 60, "total from the lower base: %lld", (long long)st_total_s(&t, 460 * S, 1));
    CHECK(st_total_s(&t, 300 * S, 1) == 0 || st_total_s(&t, 300 * S, 1) == -1, "an end reading below the base");

    st_start(&t, 0, 10 * S, 1);
    CHECK(st_sample(&t, S, 0, 0) == 0 && t.resumes == 0, "a failed reading is skipped");
    CHECK(st_sample(&t, 2 * S, 10 * S + 90 * S, 1) == 90 * S, "the gap shows at the next good reading");
    CHECK(st_total_s(&t, 0, 0) == -1, "a failed end reading gives no total");

    st_start(&t, 0, 0, 0);
    CHECK(!t.on && !st_due(&t, 100 * S) && st_sample(&t, 100 * S, 900 * S, 1) == 0 && st_total_s(&t, 0, 1) == -1,
          "an off counter never samples and reports null");

    printf("suspend_track_check: %s\n", failed ? "FAILED" : "ok");
    return failed ? 1 : 0;
}
