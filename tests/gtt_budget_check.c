#include <stdio.h>
#include <stdlib.h>

#include "vk_span_budget.h"

static int fails;
#define MIB (1ull << 20)
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const char *const plans[] = {"whole", "cut", "none"};

int main(void) {
    CHECK(gtt_margin(7937 * MIB) == 512 * MIB, "16 GB of RAM: margin %llu MiB", (unsigned long long)(gtt_margin(7937 * MIB) / MIB));
    CHECK(gtt_margin(15841 * MIB) == 15841 * MIB / 16, "32 GB: 1/16 of the heap, %llu MiB", (unsigned long long)(gtt_margin(15841 * MIB) / MIB));
    CHECK(gtt_margin(4096 * MIB) == 512 * MIB, "a small heap keeps 512 MiB");

    CHECK(gtt_effective(15841 * MIB, 7000 * MIB) == 7000 * MIB, "the test ceiling below the heap");
    CHECK(gtt_effective(7937 * MIB, 9000 * MIB) == 7937 * MIB, "a test ceiling above the heap does nothing");
    CHECK(gtt_effective(7937 * MIB, 0) == 7937 * MIB, "no ceiling");
    CHECK(gtt_budget(15000 * MIB, 7000 * MIB) == 7000 * MIB, "the driver's budget capped by the test ceiling");
    CHECK(gtt_budget(6000 * MIB, 7000 * MIB) == 6000 * MIB, "a driver budget under the ceiling stays");
    CHECK(gtt_budget(0, 7000 * MIB) == 7000 * MIB, "no driver budget: the ceiling");
    CHECK(gtt_budget(7500 * MIB, 0) == 7500 * MIB, "no ceiling: the driver's budget");

    CHECK(gtt_span_mb(7937 * MIB, 0) == 16, "16 GB of RAM: spans of 16 MiB");
    CHECK(gtt_span_mb(15841 * MIB, 0) == 64, "32 GB of RAM: spans of 64 MiB, as before");
    CHECK(gtt_span_mb(7000 * MIB, 0) == 16, "the test ceiling of 7000 MiB: 16");
    CHECK(gtt_span_mb(7937 * MIB, 64) == 64, "NX2SARIA_DMABUF_MB wins");
    CHECK(gtt_span_mb(0, 0) == 64, "no heap known: 64");

    uint64_t b = 7500 * MIB, m = 512 * MIB;
    CHECK(gtt_fits(6900 * MIB, b, m, 64 * MIB) == 1, "6900 + 64 MiB under 7500 less 512");
    CHECK(gtt_fits(6900 * MIB, b, m, 88 * MIB) == 1, "6900 + 88 = 6988 = 7500 - 512: the last byte that fits");
    CHECK(gtt_fits(6900 * MIB, b, m, 88 * MIB + 1) == 0, "one byte more does not");
    CHECK(gtt_fits(0, 400 * MIB, m, 1) == 0, "a budget under the margin takes nothing");

    CHECK(gtt_span_plan(0, 9000 * MIB, b, m, 64 * MIB, 4096) == GTT_SPAN_WHOLE, "off: as before");
    CHECK(gtt_span_plan(1, 6000 * MIB, b, m, 64 * MIB, 4096) == GTT_SPAN_WHOLE, "room for the whole span");
    CHECK(gtt_span_plan(1, 6950 * MIB, b, m, 64 * MIB, 1 * MIB) == GTT_SPAN_CUT, "room for the pool's pages only");
    CHECK(gtt_span_plan(1, 6950 * MIB, b, m, 64 * MIB, 64 * MIB) == GTT_SPAN_NONE, "the pool fills its span: nothing to cut");
    CHECK(gtt_span_plan(1, 6987 * MIB, b, m, 64 * MIB, 2 * MIB) == GTT_SPAN_NONE, "not even the pool");

    uint64_t limit = 7000 * MIB, eff = gtt_effective(15841 * MIB, limit), margin = gtt_margin(eff);
    uint64_t used = 352 * MIB, span = (uint64_t)gtt_span_mb(eff, 0) * MIB, whole = 0, cut = 0, none = 0, worst = 0;
    srand(5);
    for (int i = 0; i < 4000; i++) {
        uint64_t pool = (uint64_t)(1 + rand() % 2048) * 4096, aligned = (pool + span - 1) / span * span;
        int p = gtt_span_plan(1, used, gtt_budget(15000 * MIB, limit), margin, aligned, pool);
        if (p == GTT_SPAN_WHOLE) used += aligned, whole++;
        else if (p == GTT_SPAN_CUT) used += pool, cut++;
        else none++;
        if (used > worst) worst = used;
    }
    printf("  4000 pools under a test ceiling of 7000 MiB: %llu whole spans, %llu cut, %llu refused; the heap at most %llu "
           "MiB (the ceiling less the margin: %llu)\n", (unsigned long long)whole, (unsigned long long)cut,
           (unsigned long long)none, (unsigned long long)(worst / MIB), (unsigned long long)((limit - margin) / MIB));
    CHECK(worst <= limit - margin, "the heap stays under the ceiling less the margin: %llu MiB", (unsigned long long)(worst / MIB));
    CHECK(whole && cut && none, "every plan met: %s %s %s", plans[0], plans[1], plans[2]);

    printf("gtt_budget_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
