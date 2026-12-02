#include <stdio.h>
#include <stdlib.h>

#include "vk_span_budget.h"

static int fails;
#define MIB (1ull << 20)
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const char *const plans[] = {"whole", "cut", "over"};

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
    CHECK(gtt_span_plan(1, 6950 * MIB, b, m, 64 * MIB, 64 * MIB) == GTT_SPAN_OVER,
          "the pool fills its span and it does not fit: over the budget, made anyway");
    CHECK(gtt_span_plan(1, 6987 * MIB, b, m, 64 * MIB, 2 * MIB) == GTT_SPAN_OVER,
          "not even the pool fits: over the budget, made anyway (a pool without a GPU buffer would lose its draws)");
    CHECK(gtt_span_plan(1, 0, 0, m, 64 * MIB, 2 * MIB) == GTT_SPAN_OVER, "never refused, even with no room at all");

    uint64_t limit = 7000 * MIB, eff = gtt_effective(15841 * MIB, limit), margin = gtt_margin(eff);
    uint64_t span = (uint64_t)gtt_span_mb(eff, 0) * MIB;
    for (int round = 0; round < 2; round++) {
        uint64_t used = 352 * MIB, whole = 0, cut = 0, over = 0, placed = 0, first_over = 0, wanted = 0;
        srand(5);
        int pools = round ? 4000 : 300;
        for (int i = 0; i < pools; i++) {
            uint64_t pool = (uint64_t)(1 + rand() % 2048) * 4096, aligned = (pool + span - 1) / span * span;
            wanted += pool;
            int p = gtt_span_plan(1, used, gtt_budget(15000 * MIB, limit), margin, aligned, pool);
            if (p == GTT_SPAN_WHOLE) used += aligned, whole++;
            else if (p == GTT_SPAN_CUT) used += pool, cut++;
            else {
                if (!over) first_over = used;
                used += pool < aligned ? pool : aligned, over++;
            }
            placed++;
        }
        printf("  %d pools under a test ceiling of 7000 MiB: %llu whole spans, %llu cut, %llu over the budget made anyway; "
               "the heap ends at %llu MiB (the ceiling less the margin: %llu)\n", pools, (unsigned long long)whole,
               (unsigned long long)cut, (unsigned long long)over, (unsigned long long)(used / MIB),
               (unsigned long long)((limit - margin) / MIB));
        CHECK(placed == (uint64_t)pools, "every pool gets a span: %llu of %d", (unsigned long long)placed, pools);
        CHECK(!over || first_over + span > limit - margin,
              "nothing goes over the budget while a whole or a cut span still fits (first over at %llu MiB)",
              (unsigned long long)(first_over / MIB));
        if (round) CHECK(whole && cut && over, "every plan met: %s %s %s", plans[0], plans[1], plans[2]);
        else CHECK(!over, "a load under the ceiling never goes over: %llu over", (unsigned long long)over);
        CHECK(wanted <= used, "no pool takes less than its pages");
    }

    printf("gtt_budget_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
