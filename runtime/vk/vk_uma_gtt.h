#pragma once
#include <stdint.h>

#include "vk_span_budget.h"

enum { UMA_GTT_AUTO = -1 };

static inline int uma_gtt_knob(const char *s) {
    if (!s || !*s || (s[0] == 'a' && s[1] == 'u' && s[2] == 't' && s[3] == 'o' && !s[4])) return UMA_GTT_AUTO;
    return s[0] == '1' && !s[1] ? 1 : s[0] == '0' && !s[1] ? 0 : UMA_GTT_AUTO;
}

static inline const char *uma_gtt_knob_name(int k) { return k == UMA_GTT_AUTO ? "auto" : k ? "1" : "0"; }

static inline int uma_gtt_on(int knob, int discrete, int amd_radv, int linux_os) {
    if (!linux_os || !knob) return 0;
    return knob == UMA_GTT_AUTO ? !discrete && amd_radv : 1;
}

static inline uint64_t uma_gtt_total(uint64_t sysfs_total, uint64_t mem_total) {
    return sysfs_total ? sysfs_total : mem_total / 2;
}

static inline uint64_t uma_gtt_used(int sysfs_ok, uint64_t sysfs_used, uint64_t heap_usage) {
    return sysfs_ok ? sysfs_used : heap_usage;
}

static inline uint64_t uma_gtt_cap(uint64_t total, uint64_t limit) {
    uint64_t t = gtt_effective(total, limit);
    uint64_t m = gtt_margin(t);
    return t > m ? t - m : 0;
}
