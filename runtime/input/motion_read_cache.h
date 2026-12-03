#pragma once

#include <stdint.h>
#include <string.h>

#define MRC_PAGE 0x1000ull
#define MRC_SLOTS 64

typedef struct {
    uint64_t page[MRC_SLOTS];
    uint64_t checks, hits;
} MotionReadCache;

static inline void mrc_reset(MotionReadCache *c) { memset(c, 0, sizeof *c); }

static inline int mrc_known(const MotionReadCache *c, uint64_t page) {
    return page && c->page[(page / MRC_PAGE) % MRC_SLOTS] == page;
}

static inline int mrc_readable(MotionReadCache *c, uint64_t a, uint64_t n, int (*check)(uint64_t a, uint64_t n)) {
    if (!a || !n || a > UINT64_MAX - n) return 0;
    uint64_t lo = a & ~(MRC_PAGE - 1), last = (a + n - 1) & ~(MRC_PAGE - 1);
    if (lo != last) {
        c->checks++;
        return check(lo, last + MRC_PAGE - lo);
    }
    if (mrc_known(c, lo)) {
        c->hits++;
        return 1;
    }
    c->checks++;
    if (!check(lo, MRC_PAGE)) return 0;
    c->page[(lo / MRC_PAGE) % MRC_SLOTS] = lo;
    return 1;
}
