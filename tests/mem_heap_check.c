#include <stdint.h>
#include <stdio.h>

#include "vk_mem_heap.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define REPORT_NS (60ull * 1000000000ull)

static int session(int census, int reports, int play_at, double ms, int *before) {
    int slow = 0, in_play_n = 0;
    uint64_t last = 0;
    *before = 0;
    for (int r = 1; r <= reports; r++) {
        int in_play = r * 3600 >= play_at;
        uint64_t now = (uint64_t)r * REPORT_NS;
        if (!mem_heap_summary_due(census, in_play, slow, last ? now - last : UINT64_MAX)) continue;
        if (in_play) in_play_n++, last = now;
        else ++*before;
        if (ms > 2.0 && !census) slow = 1;
    }
    return in_play_n;
}

int main(void) {
    CHECK(mem_heap_summary_due(0, 0, 0, UINT64_MAX), "before play the summary is not asked for");
    CHECK(!mem_heap_summary_due(0, 1, 0, UINT64_MAX), "the summary is asked for in play");
    CHECK(!mem_heap_summary_due(0, 0, 1, UINT64_MAX) && !mem_heap_summary_due(0, 1, 1, UINT64_MAX),
          "a slow summary is asked for again");
    CHECK(mem_heap_summary_due(1, 1, 0, UINT64_MAX) && mem_heap_summary_due(1, 1, 1, UINT64_MAX) &&
              mem_heap_summary_due(1, 0, 1, 0),
          "the census switch does not ask in play the first time, or before play");
    CHECK(!mem_heap_summary_due(1, 1, 0, CENSUS_HEAP_EVERY_NS - 1) && mem_heap_summary_due(1, 1, 0, CENSUS_HEAP_EVERY_NS),
          "the census switch asks in play more often than every %llu s",
          (unsigned long long)(CENSUS_HEAP_EVERY_NS / 1000000000ull));

    int before;
    CHECK(session(0, 6, 2400, 70.0, &before) == 0 && before == 0, "a session that plays before its first report asks");
    CHECK(session(0, 10, 9000, 0.4, &before) == 0 && before == 2, "a title screen of two reports: %d before play", before);
    CHECK(session(0, 10, 20000, 30.0, &before) == 0 && before == 1, "a slow summary before play: %d taken", before);
    int n = session(1, 6, 2400, 70.0, &before);
    CHECK(n == 1 && before == 0, "the census switch, six reports a minute apart in play: %d summaries", n);
    n = session(1, 61, 2400, 70.0, &before);
    CHECK(n == 7 && before == 0, "the census switch, an hour of play: %d summaries, not one every ten minutes", n);
    n = session(1, 6, 9000, 70.0, &before);
    CHECK(n == 1 && before == 2, "the census switch across a title screen: %d in play, %d before", n, before);

    if (fails) printf("%d checks failed\n", fails);
    else printf("mem_heap_check: ok\n");
    return fails != 0;
}
