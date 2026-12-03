#include <stdio.h>
#include <string.h>

#include "vk_sg_pin.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

enum { VS = 0x1, FS = 0x10, CS = 0x20, TS = 0x40, MS = 0x80, ALL = 0xff, CS_TS_MS = CS | TS | MS };

static uint32_t expect(const char *knob, int control, uint32_t min, uint32_t max, uint32_t required, int amd_sc,
                       uint32_t want, const char *what) {
    const char *why = NULL;
    uint32_t got = sg_pin_stages(sg_pin_mode(knob), control, min, max, 32, required, amd_sc, &why);
    CHECK(got == want, "%s (vk_subgroup_pin %s, %u-%u lanes, required %#x, AMD RDNA 1/2 driver %d): stages %#x, not %#x",
          what, knob ? knob : "unset", min, max, required, amd_sc, got, want);
    CHECK(why && *why, "%s: no reason for the start line", what);
    return got;
}

static void modes(void) {
    CHECK(sg_pin_mode(NULL) == SG_PIN_AUTO, "unset is not auto");
    CHECK(sg_pin_mode("") == SG_PIN_AUTO, "empty is not auto");
    CHECK(sg_pin_mode("auto") == SG_PIN_AUTO, "auto is not auto");
    CHECK(sg_pin_mode("0") == SG_PIN_OFF, "0 is not off");
    CHECK(sg_pin_mode("1") == SG_PIN_ON, "1 is not on");
    CHECK(sg_pin_mode("yes") == SG_PIN_AUTO, "an unknown value is not auto");
}

int main(void) {
    modes();

    uint32_t s = expect("auto", 1, 32, 64, ALL, 1, ALL & ~(VS | FS), "RDNA 1/2 on AMD's Windows driver, the default");
    CHECK(!(s & VS) && !(s & FS), "RDNA 1/2 on AMD's Windows driver: vertex or fragment pinned (%#x)", s);
    CHECK((s & CS_TS_MS) == CS_TS_MS, "RDNA 1/2 on AMD's Windows driver: compute, task or mesh not pinned (%#x)", s);
    expect(NULL, 1, 32, 64, ALL, 1, ALL & ~(VS | FS), "RDNA 1/2 on AMD's Windows driver, the setting unset");
    expect("1", 1, 32, 64, ALL, 1, ALL, "RDNA 1/2 on AMD's Windows driver, vk_subgroup_pin = 1");
    expect("0", 1, 32, 64, ALL, 1, 0, "RDNA 1/2 on AMD's Windows driver, vk_subgroup_pin = 0");
    expect("auto", 1, 32, 64, CS_TS_MS, 1, CS_TS_MS, "AMD's Windows driver listing no graphics stage");

    expect("auto", 1, 64, 64, ALL, 1, 0, "GCN on AMD's Windows driver (64 lanes only), the default");
    expect("1", 1, 64, 64, ALL, 1, 0, "GCN on AMD's Windows driver, vk_subgroup_pin = 1");

    expect("auto", 1, 32, 64, ALL, 0, ALL, "RDNA 3 and 4 on AMD's Windows driver (LLPC), the default");
    expect("auto", 1, 32, 64, CS_TS_MS, 0, CS_TS_MS, "RADV, the default");
    expect("auto", 1, 32, 32, ALL, 0, ALL, "NVIDIA (32 lanes only), the default");
    expect("auto", 1, 8, 32, ALL, 0, ALL, "Intel (8 to 32 lanes), the default");
    expect("0", 1, 32, 32, ALL, 0, 0, "NVIDIA, vk_subgroup_pin = 0");
    expect("auto", 0, 32, 64, ALL, 0, 0, "no subgroup size control");

    const char *why = NULL;
    sg_pin_stages(SG_PIN_AUTO, 1, 32, 64, 32, ALL, 1, &why);
    CHECK(why && strstr(why, "RDNA 1 and 2") && strstr(why, "NX2SARIA_VK_SUBGROUP_PIN=1"),
          "the RDNA 1/2 reason does not name the driver or how to pin every stage: %s", why ? why : "(none)");
    sg_pin_stages(SG_PIN_AUTO, 1, 32, 64, 32, ALL, 0, &why);
    CHECK(why && !strstr(why, "RDNA"), "the reason elsewhere names RDNA 1 and 2: %s", why ? why : "(none)");

    printf("sg_pin_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
