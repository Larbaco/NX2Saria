#include <stdio.h>
#include <string.h>

#include "vk_lost_mem.h"

static int fails;
#define MIB (1ull << 20)
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    char o[700];
    VkLostHeap gtt = {1, 7937 * MIB, 7900 * MIB, 7500 * MIB};
    size_t k = vk_lost_host_line(o, sizeof o, &gtt, 1, 1, 1, 43, 8210 * (int64_t)MIB);
    printf("  %s\n", o);
    CHECK(k == strlen(o), "returned %zu, the text has %zu", k, strlen(o));
    CHECK(strstr(o, "heap 1 7900 of 7937 MiB, budget 7500 MiB"), "the GTT heap: %s", o);
    CHECK(strstr(o, "every program counted"), "the driver's figures: %s", o);
    CHECK(strstr(o, "spans of its memory 43 live, 8210 MiB"), "the spans: %s", o);
    CHECK(!strstr(o, "video memory when the device was lost"), "the device-local line's words, which "
          "tests/device_lost_check.py counts once: %s", o);

    VkLostHeap two[2] = {{0, 15966 * MIB, 7495 * MIB, 15000 * MIB}, {3, 256 * MIB, 10 * MIB, 200 * MIB}};
    vk_lost_host_line(o, sizeof o, two, 2, 0, 0, 0, 0);
    printf("  %s\n", o);
    CHECK(strstr(o, "heap 0 7495 of 15966 MiB, budget 15000 MiB; heap 3 10 of 256 MiB"), "two heaps: %s", o);
    CHECK(strstr(o, "this game's own allocations only") && strstr(o, "no dma-buf spans"), "no budget, no spans: %s", o);

    vk_lost_host_line(o, sizeof o, NULL, 0, 1, 1, 0, 0);
    CHECK(strstr(o, "no heap without device-local memory"), "an integrated GPU's single heap: %s", o);

    char small[40];
    k = vk_lost_host_line(small, sizeof small, &gtt, 1, 1, 1, 43, 8210 * (int64_t)MIB);
    CHECK(k == sizeof small - 1 && strlen(small) == sizeof small - 1, "a short buffer: %zu, %zu", k, strlen(small));
    CHECK(vk_lost_host_line(small, 0, &gtt, 1, 1, 1, 0, 0) == 0, "no room at all");

    printf("lost_mem_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
