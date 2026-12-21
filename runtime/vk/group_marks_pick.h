#pragma once
#include <string.h>

enum {
    GMP_ON_AUTO,
    GMP_ON_SETTING,
    GMP_OFF_SETTING,
    GMP_OFF_AMD_WINDOWS,
    GMP_OFF_PASS_CRUMBS,
    GMP_OFF_NO_MARKER,
};

static inline int gmp_on(int pick) { return pick == GMP_ON_AUTO || pick == GMP_ON_SETTING; }

static inline int gmp_pick(const char *setting, int amd_marker, int pass_crumbs_off, int windows, int amd_proprietary) {
    if (!amd_marker) return pass_crumbs_off ? GMP_OFF_PASS_CRUMBS : GMP_OFF_NO_MARKER;
    if (setting && !strcmp(setting, "0")) return GMP_OFF_SETTING;
    if (setting && !strcmp(setting, "1")) return GMP_ON_SETTING;
    return windows && amd_proprietary ? GMP_OFF_AMD_WINDOWS : GMP_ON_AUTO;
}

static inline const char *gmp_reason(int pick) {
    switch (pick) {
    case GMP_ON_AUTO: return "NX2SARIA_GROUP_MARKS=auto; 0 turns them off";
    case GMP_ON_SETTING: return "NX2SARIA_GROUP_MARKS=1";
    case GMP_OFF_SETTING: return "NX2SARIA_GROUP_MARKS=0";
    case GMP_OFF_AMD_WINDOWS:
        return "auto: off on Windows with AMD's driver while a crash rate is checked; NX2SARIA_GROUP_MARKS=1 turns them on";
    case GMP_OFF_PASS_CRUMBS: return "NX2SARIA_PASS_CRUMBS=0";
    default: return "no VK_AMD_buffer_marker";
    }
}
