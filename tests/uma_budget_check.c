#include <stdio.h>

#include "vk_uma_budget.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define S 1000000000ull
#define MB(x) ((uint64_t)(x) << 20)

static uint64_t run(UmaHyst *h, uint64_t target, uint64_t from_ns, uint64_t to_ns, int *moved) {
    *moved = 0;
    for (uint64_t t = from_ns; t <= to_ns; t += UMA_SAMPLE_NS) *moved += uma_step(h, target, t);
    return h->cap_mb;
}

int main(void) {
    CHECK(uma_knob(NULL) == UMA_AUTO && uma_knob("") == UMA_AUTO && uma_knob("auto") == UMA_AUTO, "unset, empty, auto");
    CHECK(uma_knob("0") == 0 && uma_knob("1") == 1 && uma_knob("2") == UMA_AUTO, "0, 1, and anything else is auto");
    CHECK(uma_on(UMA_AUTO, 0) && !uma_on(UMA_AUTO, 1), "auto: on for a GPU that is not discrete only");
    CHECK(!uma_on(0, 0) && uma_on(1, 1), "0 and 1 win over the class");

    CHECK(uma_ram_mb(15565, 15565) == 15565, "Linux, no cgroup: the RAM");
    CHECK(uma_ram_mb(31000, 12288) == 12288, "Linux in a cgroup of 12 GiB: the cgroup's limit");
    CHECK(uma_ram_mb(15565, 0) == 15565, "Windows (the commit limit not passed): the RAM");
    CHECK(uma_reserve_mb(15565) == 1556, "15.2 GiB of RAM: a tenth, %llu", (unsigned long long)uma_reserve_mb(15565));
    CHECK(uma_reserve_mb(7680) == 1536, "an 8 GB APU: the 1536 MiB floor of the reserve");
    CHECK(uma_reserve_mb(65536) == 6553, "64 GiB: a tenth");

    uint64_t r535 = uma_reserve_mb(15565);
    uint64_t boot = uma_target_mb(90, 3500, 15565, r535);
    UmaHyst h = {0};
    CHECK(uma_step(&h, boot, 0) && h.cap_mb == boot, "the first reading sets the budget at once");
    CHECK(uma_budget(MB(10473), &h) == MB(10473), "535 at the boot: 12 GB free, the driver's 10473 MiB stays (%llu)",
          (unsigned long long)(uma_budget(MB(10473), &h) >> 20));
    uint64_t late = uma_target_mb(3758, 13565, 15565, r535);
    CHECK(late == 3758 + 2000 - r535, "535 late: device-local 3758 MiB + 2000 free - the reserve (%llu)", (unsigned long long)late);
    UmaHyst l = {0};
    uma_step(&l, late, 0);
    uint64_t b = uma_budget(MB(8236), &l);
    CHECK(b == MB(late) && MB(3758) > b / 100 * 80, "535 late: the budget %llu MiB, under the driver's 8236, with 3758 in use "
          "past the 80%% pressure line", (unsigned long long)(b >> 20));

    uint64_t r8 = uma_reserve_mb(7680);
    CHECK(uma_target_mb(1500, 7000, 7680, r8) == 1500, "8 GB APU, 680 MiB free under the reserve: the budget is what is in use");
    CHECK(uma_target_mb(600, 7380, 7680, r8) == UMA_FLOOR_MB, "8 GB APU, 600 MiB in use and nothing over the reserve: the "
          "floor of %llu MiB", UMA_FLOOR_MB);
    CHECK(uma_target_mb(400, 3000, 7680, r8) == 400 + 7680 - 3000 - 1536, "8 GB APU at the boot: in use plus free less "
          "the reserve");
    CHECK(uma_target_mb(400, -1, -1, r8) == 0 && uma_target_mb(400, 3000, 0, r8) == 0, "no system numbers: no budget");

    int moved;
    UmaHyst d = {0};
    uma_step(&d, 8000, 0);
    run(&d, 8000 - UMA_BAND_MB, 1 * S, 20 * S, &moved);
    CHECK(!moved && d.cap_mb == 8000, "within the band of %llu MiB: no move", UMA_BAND_MB);
    run(&d, 6000, 30 * S, 30 * S + UMA_DOWN_NS - UMA_SAMPLE_NS, &moved);
    CHECK(!moved && d.cap_mb == 8000, "below for less than 2 s: no move");
    run(&d, 6000, 30 * S + UMA_DOWN_NS, 30 * S + UMA_DOWN_NS, &moved);
    CHECK(moved == 1 && d.cap_mb == 6000, "below for 2 s: down to it (%llu)", (unsigned long long)d.cap_mb);

    UmaHyst e = {0};
    uma_step(&e, 8000, 0);
    uint64_t t = S;
    uint64_t steps[] = {5000, 5600, 5200, 5400, 5100, 5300, 5500, 5000, 5200};
    moved = 0;
    for (int i = 0; i < 9; i++, t += UMA_SAMPLE_NS) moved += uma_step(&e, steps[i], t);
    CHECK(moved == 1 && e.cap_mb == 5600, "down to the highest reading of the 2 s run, not the lowest (%llu)",
          (unsigned long long)e.cap_mb);

    UmaHyst u = {0};
    uma_step(&u, 4000, 0);
    run(&u, 7000, S, S + UMA_UP_NS - UMA_SAMPLE_NS, &moved);
    CHECK(!moved && u.cap_mb == 4000, "above for less than 5 s: no move");
    run(&u, 7000, S + UMA_UP_NS, S + UMA_UP_NS, &moved);
    CHECK(moved == 1 && u.cap_mb == 7000, "above for 5 s: up to it");

    UmaHyst c = {0};
    uma_step(&c, 6000, 0);
    moved = 0;
    for (uint64_t k = 1; k <= 240; k++) moved += uma_step(&c, k & 1 ? 6000 + 600 : 6000 - 600, k * UMA_SAMPLE_NS);
    CHECK(!moved && c.cap_mb == 6000, "the page cache swinging 600 MiB each way at every reading for 60 s: no move");
    moved = 0;
    for (uint64_t k = 241; k <= 480; k++) moved += uma_step(&c, k % 7 ? 5000 : 6000, k * UMA_SAMPLE_NS);
    CHECK(moved == 0, "below, back inside the band every 7th reading (1.75 s): the clock starts again, no move");

    UmaHyst z = {0};
    uma_step(&z, 6000, 0);
    run(&z, 5000, S, S + S, &moved);
    CHECK(!uma_step(&z, 0, S + S + UMA_SAMPLE_NS) && z.cap_mb == 6000, "an unknown reading changes nothing");
    run(&z, 5000, S + S + 2 * UMA_SAMPLE_NS, 3 * S, &moved);
    CHECK(moved == 1 && z.cap_mb == 5000, "the run goes on across an unknown reading");

    UmaHyst g = {0};
    uma_step(&g, 6000, 0);
    run(&g, 5000, S, S + S / 2, &moved);
    run(&g, 5000, 10 * S, 10 * S + UMA_DOWN_NS - UMA_SAMPLE_NS, &moved);
    CHECK(!moved && g.cap_mb == 6000, "readings more than 3 s apart start the run again");

    UmaHyst m = {0};
    uma_step(&m, 6000, 0);
    moved = 0;
    for (uint64_t k = 1; k <= 3; k++) moved += uma_step(&m, 5000, k * 2 * S);
    CHECK(moved == 1 && m.cap_mb == 5000, "readings every 2 s, the memory budget thread's alone, still move it");

    UmaHyst none = {0};
    CHECK(uma_budget(MB(9000), &none) == MB(9000), "no reading yet: the driver's budget");

    if (fails) printf("uma_budget_check: %d checks failed\n", fails);
    else printf("uma_budget_check: all checks passed\n");
    return fails != 0;
}
