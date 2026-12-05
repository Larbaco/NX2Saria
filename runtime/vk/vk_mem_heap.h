#pragma once

#include <stdint.h>

#define CENSUS_HEAP_EVERY_NS (600ull * 1000000000ull)

static inline int mem_heap_summary_due(int census, int in_play, int slow, uint64_t since_ns) {
    if (!in_play) return census || !slow;
    return census && since_ns >= CENSUS_HEAP_EVERY_NS;
}
