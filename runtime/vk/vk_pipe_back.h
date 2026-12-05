#pragma once

#include <stdint.h>

#define BACK_SLOTS 32768

typedef struct {
    uint64_t keys[BACK_SLOTS];
    uint64_t n, fast, hist[6];
    double ms, max;
} PipeBack;

static inline void pipe_back_put(PipeBack *b, uint64_t h) {
    uint64_t v = h | 2;
    int64_t free_at = -1;
    uint32_t at = (uint32_t)h & (BACK_SLOTS - 1);
    for (uint32_t i = 0; i < BACK_SLOTS && b->keys[at]; i++, at = (at + 1) & (BACK_SLOTS - 1)) {
        if (b->keys[at] == v) return;
        if (b->keys[at] == 1 && free_at < 0) free_at = at;
    }
    if (free_at >= 0) b->keys[free_at] = v;
    else if (!b->keys[at]) b->keys[at] = v;
}

static inline int pipe_back_take(PipeBack *b, uint64_t h) {
    uint64_t v = h | 2;
    for (uint32_t i = 0, at = (uint32_t)h & (BACK_SLOTS - 1); i < BACK_SLOTS && b->keys[at];
         i++, at = (at + 1) & (BACK_SLOTS - 1))
        if (b->keys[at] == v) {
            b->keys[at] = 1;
            return 1;
        }
    return 0;
}

static inline int pipe_back_bin(double ms) { return ms < 4 ? 0 : ms < 8 ? 1 : ms < 17 ? 2 : ms < 50 ? 3 : ms < 150 ? 4 : 5; }

static inline void pipe_back_note(PipeBack *b, double ms, int fast) {
    b->n++, b->fast += fast != 0, b->ms += ms;
    if (ms > b->max) b->max = ms;
    b->hist[pipe_back_bin(ms)]++;
}
