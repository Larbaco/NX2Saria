#include <stdio.h>
#include <string.h>

#include "motion_read_cache.h"

static int fails, calls;
static uint64_t bad_lo, bad_hi, last_a, last_n;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int check(uint64_t a, uint64_t n) {
    calls++, last_a = a, last_n = n;
    return !(a < bad_hi && a + n > bad_lo);
}

int main(void) {
    MotionReadCache c;
    mrc_reset(&c);
    const uint64_t P = MRC_PAGE, base = 0x80000000ull;
    bad_lo = base + 8 * P, bad_hi = base + 9 * P;

    CHECK(mrc_readable(&c, base + 0x10, 8, check) && calls == 1 && last_a == base && last_n == P,
          "the first read of a page checks the whole page: %d calls, %#llx+%#llx", calls,
          (unsigned long long)last_a, (unsigned long long)last_n);
    CHECK(mrc_readable(&c, base + 0x800, 64, check) && calls == 1 && c.hits == 1, "a second read of the page checked again");
    CHECK(mrc_readable(&c, base + P - 8, 8, check) && calls == 1, "the page's last 8 bytes checked again");
    CHECK(mrc_readable(&c, base + P - 4, 8, check) && calls == 2 && last_a == base && last_n == 2 * P,
          "a read across two pages: %#llx+%#llx", (unsigned long long)last_a, (unsigned long long)last_n);
    CHECK(mrc_readable(&c, base + P - 4, 8, check) && calls == 3, "a read across two pages was taken from the cache");

    CHECK(!mrc_readable(&c, base + 8 * P + 16, 8, check) && calls == 4, "an unreadable page read");
    CHECK(!mrc_readable(&c, base + 8 * P + 16, 8, check) && calls == 5, "an unreadable page cached as readable");
    CHECK(!mrc_readable(&c, base + 8 * P - 4, 8, check), "a read running into an unreadable page read");

    CHECK(!mrc_readable(&c, 0, 8, check) && !mrc_readable(&c, base, 0, check) &&
          !mrc_readable(&c, UINT64_MAX - 3, 8, check), "address 0, an empty read or a wrapping read read");

    uint64_t other = base + MRC_SLOTS * P;
    int before = calls;
    CHECK(mrc_readable(&c, other + 8, 8, check) && calls == before + 1, "a page sharing the slot of another not checked");
    CHECK(mrc_readable(&c, base + 8, 8, check) && calls == before + 2, "a page whose slot was taken read without a check");

    MotionReadCache d;
    mrc_reset(&d);
    calls = 0, bad_lo = bad_hi = 0;
    for (int i = 0; i < 600; i++) mrc_readable(&d, base + (uint64_t)(i % 40) * P + (uint64_t)(i * 24 % 4000), 8, check);
    CHECK(calls == 40 && d.checks == 40 && d.hits == 560, "600 reads over 40 pages: %d checks, %llu hits", calls,
          (unsigned long long)d.hits);
    mrc_reset(&d);
    CHECK(!mrc_known(&d, base) && d.checks == 0, "a reset kept a page");

    printf("motion_read_cache_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
