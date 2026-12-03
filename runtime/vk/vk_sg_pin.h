#pragma once
#include <stdint.h>
#include <string.h>

enum { SG_PIN_AUTO, SG_PIN_OFF, SG_PIN_ON };

#define SG_PIN_VERTEX 0x1u
#define SG_PIN_FRAGMENT 0x10u

static inline int sg_pin_mode(const char *v) {
    return v && !strcmp(v, "0") ? SG_PIN_OFF : v && !strcmp(v, "1") ? SG_PIN_ON : SG_PIN_AUTO;
}

static inline uint32_t sg_pin_stages(int mode, int size_control, uint32_t min, uint32_t max, uint32_t want,
                                     uint32_t required, int amd_sc, const char **why) {
    const uint32_t graphics = SG_PIN_VERTEX | SG_PIN_FRAGMENT;
    if (mode == SG_PIN_OFF) return *why = "off (NX2SARIA_VK_SUBGROUP_PIN=0): every stage runs at the driver's size", 0;
    if (!size_control) return *why = "none: the driver has no subgroup size control", 0;
    if (want < min || want > max) return *why = "none: the size is outside the device's range", 0;
    if (mode == SG_PIN_AUTO && amd_sc && required & graphics)
        return *why = "auto: compute, task and mesh stages only; vertex and fragment stages run at the driver's size on "
                      "AMD's Windows driver for RDNA 1 and 2 (NX2SARIA_VK_SUBGROUP_PIN=1 pins them too)",
               required & ~graphics;
    return *why = mode == SG_PIN_ON ? "on (NX2SARIA_VK_SUBGROUP_PIN=1): every stage the driver can pin"
                                    : "auto: every stage the driver can pin",
           required;
}
