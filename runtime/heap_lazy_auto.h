#pragma once

#include <ctype.h>
#include <string.h>

#define HEAP_LAZY_MARGIN_MB 1024.0

enum { HL_EAGER, HL_LAZY_AUTO, HL_EAGER_SETTING, HL_LAZY_SETTING, HL_EAGER_UNKNOWN };

static inline int heap_lazy_word(const char *v, const char *w) {
    for (; *v && *w; v++, w++)
        if (tolower((unsigned char)*v) != *w) return 0;
    return !*v && !*w;
}

static inline int heap_lazy_setting(const char *v) {
    static const char *const off[] = {"0", "off", "false", "no"}, *const on[] = {"1", "on", "true", "yes"};
    if (!v) return -1;
    for (int i = 0; i < 4; i++) {
        if (heap_lazy_word(v, off[i])) return 0;
        if (heap_lazy_word(v, on[i])) return 1;
    }
    return -1;
}

static inline int motion_hold_on(int knob, int heap_lazy) { return knob && !heap_lazy; }

static inline int heap_lazy_choice(int setting, double used_mb, double limit_mb, double need_mb) {
    if (setting > 0) return HL_LAZY_SETTING;
    if (setting == 0) return HL_EAGER_SETTING;
    if (!(limit_mb > 0) || !(used_mb >= 0) || !(need_mb > 0)) return HL_EAGER_UNKNOWN;
    return limit_mb - used_mb < need_mb + HEAP_LAZY_MARGIN_MB ? HL_LAZY_AUTO : HL_EAGER;
}
