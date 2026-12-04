#pragma once

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define SVR_BUDGET_MB 4096
#define SVR_AUTO (-1)

static inline int svr_knob(const char *s) {
    if (!s || !*s || !strcmp(s, "auto")) return SVR_AUTO;
    return atoi(s) != 0;
}

static inline int svr_on(int knob, uint64_t budget_mb) {
    return knob == SVR_AUTO ? budget_mb && budget_mb <= SVR_BUDGET_MB : knob;
}

static inline int svr_mirror_over_ok(int rule_on, uint64_t mirrors, uint64_t n, uint64_t budget, uint64_t share) {
    return !rule_on && share && mirrors + n <= budget / share;
}

static inline const char *svr_knob_name(int knob) { return knob == SVR_AUTO ? "auto" : knob ? "1" : "0"; }
