#include <stdio.h>

#include "vk_uma_gtt.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define MB(x) ((uint64_t)(x) << 20)

int main(void) {
    CHECK(uma_gtt_knob(NULL) == UMA_GTT_AUTO && uma_gtt_knob("auto") == UMA_GTT_AUTO && uma_gtt_knob("") == UMA_GTT_AUTO,
          "unset, empty and auto");
    CHECK(uma_gtt_knob("0") == 0 && uma_gtt_knob("1") == 1 && uma_gtt_knob("2") == UMA_GTT_AUTO, "0, 1, else auto");
    CHECK(uma_gtt_on(UMA_GTT_AUTO, 0, 1, 1), "auto: an AMD integrated GPU on RADV on Linux");
    CHECK(!uma_gtt_on(UMA_GTT_AUTO, 1, 1, 1), "auto: a discrete GPU stays as it was");
    CHECK(!uma_gtt_on(UMA_GTT_AUTO, 0, 0, 1), "auto: an integrated GPU that is not AMD on RADV stays as it was");
    CHECK(!uma_gtt_on(UMA_GTT_AUTO, 0, 1, 0) && !uma_gtt_on(1, 0, 1, 0), "Windows stays as it was, even with 1");
    CHECK(!uma_gtt_on(0, 0, 1, 1), "0 turns it off");
    CHECK(uma_gtt_on(1, 1, 0, 1), "1 forces it on a discrete GPU on Linux, a test");

    uint64_t ram = MB(11644);
    uint64_t total = uma_gtt_total(0, ram);
    CHECK(total == MB(5822), "no sysfs figure: half of the 11644 MiB of RAM, %llu MiB", (unsigned long long)(total >> 20));
    CHECK(uma_gtt_total(MB(6000), ram) == MB(6000), "the kernel's mem_info_gtt_total wins over the RAM");
    CHECK(gtt_margin(total) == MB(512), "the margin: 512 MiB (1/16 of 5822 is less)");
    uint64_t cap = uma_gtt_cap(total, 0);
    CHECK(cap == MB(5310), "the cap: 5822 less 512, %llu MiB", (unsigned long long)(cap >> 20));
    CHECK(uma_gtt_cap(total, MB(3300)) == MB(2788), "the bench's test ceiling of 3300: 3300 less 512");
    CHECK(gtt_budget(MB(3306), 0) - gtt_margin(MB(6612)) == MB(2794),
          "the driver's budget for heap 0 (3306 of 6612 MiB) would stop spans at 2794 MiB, not 5310: why the cap reads "
          "the GTT");

    CHECK(uma_gtt_used(1, MB(5900), MB(5813)) == MB(5900), "the kernel's GTT use, every program's, when it reads");
    CHECK(uma_gtt_used(0, 0, MB(5813)) == MB(5813), "else the driver's use of the heap");

    CHECK(gtt_span_mb(total, 0) == 16 && gtt_span_mb(0, 0) == 64,
          "spans of 16 MiB under the cap (the logs had 64 with the budget off)");
    uint64_t m = gtt_margin(total);
    CHECK(gtt_span_plan(1, MB(3000), total, m, MB(16), MB(2)) == GTT_SPAN_WHOLE, "3000 MiB in use: a whole span");
    CHECK(gtt_span_plan(1, MB(5300), total, m, MB(16), MB(2)) == GTT_SPAN_CUT,
          "5300 MiB in use: the span cut to its pool's 2 MiB");
    CHECK(gtt_span_plan(1, MB(5652), total, m, MB(16), MB(2)) == GTT_SPAN_OVER,
          "the 5652 MiB of spans the lost sessions held: over the cap, made with its line");
    CHECK(gtt_span_plan(1, MB(3000), total, m, MB(2432), MB(2432)) == GTT_SPAN_OVER,
          "the 2432 MiB pool after 3000 MiB: over the cap");
    CHECK(gtt_span_plan(1, MB(2000), total, m, MB(2432), MB(2432)) == GTT_SPAN_WHOLE,
          "the 2432 MiB pool after 2000 MiB: within the cap");
    CHECK(gtt_span_plan(0, MB(5652), total, m, MB(64), MB(2)) == GTT_SPAN_WHOLE, "the cap off: whole spans, as before");

    if (fails) printf("uma_gtt_check: %d checks failed\n", fails);
    else printf("uma_gtt_check: all checks passed\n");
    return fails != 0;
}
