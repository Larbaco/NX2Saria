#pragma once
#include <string.h>

#define DYN_VERTEX_INTEL 0x8086u
#define DYN_VERTEX_INTEL_LAST_LEGACY ((1u << 22) | (3u << 12) | 215u)

static inline int dyn_vertex_wanted(const char *knob, unsigned vendor, unsigned api, int amd_llpc, int amd_sc,
                                    const char **why) {
    *why = NULL;
    if (knob && *knob) {
        int on = strcmp(knob, "0") != 0;
        if (!on) *why = "NX2SARIA_VK_DYN_VERTEX=0";
        return on;
    }
    if (vendor == DYN_VERTEX_INTEL && api <= DYN_VERTEX_INTEL_LAST_LEGACY)
        return *why = "Intel's older Windows driver draws nothing with it", 0;
    if (amd_llpc || amd_sc)
        return *why = amd_sc ? "AMD's Windows driver for RDNA 2 and older compiles pipelines that have it again at every "
                               "start; NX2SARIA_VK_DYN_VERTEX=1 turns it on"
                             : "AMD's driver compiles pipelines that have it again at every boot",
               0;
    return 1;
}
