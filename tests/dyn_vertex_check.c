#include <stdio.h>
#include <string.h>

#include "vk_dyn_vertex.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define API(major, minor, patch) ((unsigned)(major) << 22 | (unsigned)(minor) << 12 | (unsigned)(patch))

enum { AMD = 0x1002, NV = 0x10de, INTEL = 0x8086 };

static const char *expect(const char *knob, unsigned vendor, unsigned api, int llpc, int rdna12, int want,
                          const char *what) {
    const char *why = NULL;
    int got = dyn_vertex_wanted(knob, vendor, api, llpc, rdna12, &why);
    CHECK(got == want, "%s (vk_dyn_vertex %s, vendor %#x, api %u.%u.%u, AMD LLPC %d, AMD RDNA 1/2 %d): %s, not %s", what,
          knob ? knob : "unset", vendor, api >> 22, api >> 12 & 0x3ff, api & 0xfff, llpc, rdna12, got ? "on" : "off",
          want ? "on" : "off");
    CHECK(got || (why && *why), "%s: off without a reason for the start line", what);
    return why;
}

static void rdna12(void) {
    CHECK(dyn_vertex_rdna12(1, 1, 32, 64), "RX 6000 on AMD's Windows driver (32-64 lanes): not RDNA 1/2");
    CHECK(!dyn_vertex_rdna12(1, 1, 64, 64), "GCN on AMD's Windows driver (64 lanes only): taken for RDNA 1/2");
    CHECK(!dyn_vertex_rdna12(1, 0, 0, 0), "AMD's Windows driver without subgroup size control: taken for RDNA 1/2");
    CHECK(!dyn_vertex_rdna12(0, 1, 32, 64), "RDNA 3/4 on LLPC or RADV (32-64 lanes): taken for RDNA 1/2");
}

int main(void) {
    CHECK(DYN_VERTEX_INTEL_LAST_LEGACY == API(1, 3, 215), "the last legacy Intel API is not 1.3.215");
    rdna12();

    int rx6000 = dyn_vertex_rdna12(1, 1, 32, 64), gcn = dyn_vertex_rdna12(1, 1, 64, 64);
    const char *why = expect(NULL, AMD, API(1, 4, 300), 0, rx6000, 0, "RX 6000 on AMD's Windows driver, the default");
    CHECK(why && strstr(why, "RDNA 1 and 2") && strstr(why, "NX2SARIA_VK_DYN_VERTEX=1"),
          "the RDNA 1 and 2 reason does not name the driver or how to turn it on: %s", why ? why : "(none)");
    expect("", AMD, API(1, 4, 300), 0, rx6000, 0, "RX 6000 on AMD's Windows driver, the setting empty");
    expect("1", AMD, API(1, 4, 300), 0, rx6000, 1, "RX 6000 on AMD's Windows driver, vk_dyn_vertex = 1");
    expect("0", AMD, API(1, 4, 300), 0, rx6000, 0, "RX 6000 on AMD's Windows driver, vk_dyn_vertex = 0");

    expect(NULL, AMD, API(1, 3, 260), 0, gcn, 1, "GCN on AMD's Windows driver, the default (unchanged)");
    expect("0", AMD, API(1, 3, 260), 0, gcn, 0, "GCN on AMD's Windows driver, vk_dyn_vertex = 0");

    why = expect(NULL, AMD, API(1, 4, 300), 1, 0, 0, "RX 7000 and 9000 on AMD's Windows driver (LLPC), the default (unchanged)");
    CHECK(why && !strstr(why, "RDNA 1 and 2"), "the LLPC reason names RDNA 1 and 2: %s", why ? why : "(none)");
    expect("1", AMD, API(1, 4, 300), 1, 0, 1, "AMD LLPC, vk_dyn_vertex = 1");

    expect(NULL, AMD, API(1, 4, 330), 0, 0, 1, "RADV, the default");
    expect(NULL, NV, API(1, 4, 312), 0, 0, 1, "NVIDIA, the default");
    expect("0", NV, API(1, 4, 312), 0, 0, 0, "NVIDIA, vk_dyn_vertex = 0");
    expect(NULL, INTEL, API(1, 3, 215), 0, 0, 0, "Intel's older Windows driver (Vulkan 1.3.215)");
    expect(NULL, INTEL, API(1, 3, 216), 0, 0, 1, "Intel past Vulkan 1.3.215");
    expect("1", INTEL, API(1, 3, 215), 0, 0, 1, "Intel's older Windows driver, vk_dyn_vertex = 1");
    why = expect("0", AMD, API(1, 4, 330), 0, 0, 0, "RADV, vk_dyn_vertex = 0");
    CHECK(why && !strcmp(why, "NX2SARIA_VK_DYN_VERTEX=0"), "the forced-off reason: %s", why ? why : "(none)");

    printf("dyn_vertex_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
