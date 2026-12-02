#include <stdio.h>
#include <string.h>

#include "vk_span_cap.h"

static int fails;
#define MIB (1ull << 20)
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    CHECK(vk_span_cap(2147483647ull * MIB) == 1024 * MIB, "an unlimited udmabuf: cap %llu MiB",
          (unsigned long long)(vk_span_cap(2147483647ull * MIB) / MIB));
    CHECK(vk_span_cap(1024 * MIB) == 1024 * MIB, "udmabuf at 1024 MiB: cap %llu MiB",
          (unsigned long long)(vk_span_cap(1024 * MIB) / MIB));
    CHECK(vk_span_cap(4096 * MIB) == 1024 * MIB, "udmabuf at 4096 MiB: cap %llu MiB",
          (unsigned long long)(vk_span_cap(4096 * MIB) / MIB));
    CHECK(vk_span_cap(512 * MIB) == 512 * MIB, "udmabuf at 512 MiB keeps its own: cap %llu MiB",
          (unsigned long long)(vk_span_cap(512 * MIB) / MIB));

    char why[200];
    uint64_t pool = 0x98000000ull, cap = vk_span_cap(2147483647ull * MIB);
    vk_unbacked_why(why, sizeof why, 1, 0, pool, cap, 2147483647ull * MIB);
    CHECK(strstr(why, "larger than the 1024 MiB") && strstr(why, "udmabuf's 2147483647 MiB"),
          "the 2432 MiB pool on an unlimited udmabuf: \"%s\"", why);
    vk_unbacked_why(why, sizeof why, 1, 0, pool, vk_span_cap(1024 * MIB), 1024 * MIB);
    CHECK(strstr(why, "larger than the 1024 MiB") && strstr(why, "udmabuf's 1024 MiB"),
          "the 2432 MiB pool on a 1024 MiB udmabuf: \"%s\"", why);
    vk_unbacked_why(why, sizeof why, 1, 0, 64 * MIB, cap, 2147483647ull * MIB);
    CHECK(!strcmp(why, "the import failed"), "a pool under the cap: \"%s\"", why);
    vk_unbacked_why(why, sizeof why, 0, 0, pool, cap, 0);
    CHECK(!strcmp(why, "the import failed"), "dma-bufs off: \"%s\"", why);
    vk_unbacked_why(why, 8, 1, 0, pool, cap, 2147483647ull * MIB);
    CHECK(strlen(why) == 7, "a short buffer is cut and ended: %zu bytes", strlen(why));

    vk_unbacked_why(why, sizeof why, 1, 1, 64 * MIB, cap, 1024 * MIB);
    CHECK(strstr(why, "no room for its span in the GTT budget") != NULL, "a pool the GTT budget refused: \"%s\"", why);
    vk_unbacked_why(why, sizeof why, 1, 1, pool, vk_span_cap(1024 * MIB), 1024 * MIB);
    CHECK(strstr(why, "larger than the 1024 MiB") != NULL, "a pool over the cap says so even when the budget refused too: "
          "\"%s\"", why);

    printf("span_cap_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
