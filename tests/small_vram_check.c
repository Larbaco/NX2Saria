#include <stdio.h>
#include <string.h>

#include "vk_small_vram.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    const uint64_t M = 1 << 20;
    CHECK(svr_knob(NULL) == SVR_AUTO && svr_knob("") == SVR_AUTO && svr_knob("auto") == SVR_AUTO, "an unset switch is not auto");
    CHECK(svr_knob("0") == 0 && svr_knob("1") == 1 && svr_knob("2") == 1, "0, 1 and 2 read %d %d %d", svr_knob("0"),
          svr_knob("1"), svr_knob("2"));

    CHECK(svr_on(SVR_AUTO, 3248) && svr_on(SVR_AUTO, 4096), "auto is off at 3248 or 4096 MiB");
    CHECK(!svr_on(SVR_AUTO, 4097) && !svr_on(SVR_AUTO, 11900), "auto is on above 4096 MiB");
    CHECK(!svr_on(SVR_AUTO, 0), "auto is on without a budget");
    CHECK(svr_on(1, 11900) && !svr_on(0, 3248), "a forced switch did not win over the budget");

    uint64_t budget = 3248 * M;
    CHECK(svr_mirror_over_ok(0, 700 * M, 64 * M, budget, 2), "off: a mirror under half the budget is not admitted over it");
    CHECK(!svr_mirror_over_ok(0, 1600 * M, 64 * M, budget, 2), "off: a mirror past half the budget admitted over it");
    CHECK(!svr_mirror_over_ok(1, 0, 64 * M, budget, 2), "on: a mirror admitted over the budget");
    CHECK(!svr_mirror_over_ok(0, 0, 1, budget, 0), "a share of 0 admitted a mirror");
    CHECK(svr_mirror_over_ok(0, 1624 * M - 1, 1, budget, 2) && !svr_mirror_over_ok(0, 1624 * M, 1, budget, 2),
          "half of 3248 MiB is not the edge");

    CHECK(!strcmp(svr_knob_name(SVR_AUTO), "auto") && !strcmp(svr_knob_name(0), "0") && !strcmp(svr_knob_name(1), "1"),
          "the switch names");

    printf("small_vram_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
