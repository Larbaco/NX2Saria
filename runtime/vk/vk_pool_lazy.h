#pragma once
#include <stdint.h>
#include <stdlib.h>

#define POOL_LAZY_DEFAULT_MB 1024

static inline uint64_t pool_lazy_mb(const char *value) {
    if (!value || !*value) return POOL_LAZY_DEFAULT_MB;
    long mb = atol(value);
    return mb > 0 ? (uint64_t)mb : 0;
}

static inline int pool_lazy(uint64_t size, uint64_t mb, int dmabuf_on, int shadow_on) {
    return mb && !dmabuf_on && !shadow_on && size > (mb << 20);
}

static inline int pool_lazy_back(int lazy, int touch) {
    return touch || !lazy;
}
