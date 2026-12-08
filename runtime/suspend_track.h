#pragma once
#include <stdint.h>

#define SUSPEND_GAP_NS 30000000000ull
#define SUSPEND_EVERY_NS 1000000000ull
#define SUSPEND_LINES 5

typedef struct {
    int on;
    int primed;
    uint64_t base, prev, last_t, total_ns;
    uint32_t resumes;
} SuspendTrack;

static inline void st_start(SuspendTrack *t, uint64_t now_ns, uint64_t asleep_ns, int ok) {
    t->on = ok;
    t->primed = ok;
    t->base = t->prev = ok ? asleep_ns : 0;
    t->last_t = now_ns;
    t->total_ns = 0;
    t->resumes = 0;
}

static inline int st_due(const SuspendTrack *t, uint64_t now_ns) {
    return t->on && now_ns - t->last_t >= SUSPEND_EVERY_NS;
}

static inline uint64_t st_sample(SuspendTrack *t, uint64_t now_ns, uint64_t asleep_ns, int ok) {
    if (!t->on) return 0;
    t->last_t = now_ns;
    if (!ok) return 0;
    if (asleep_ns < t->prev) {
        t->prev = asleep_ns;
        if (asleep_ns < t->base) t->base = asleep_ns;
        return 0;
    }
    uint64_t grew = asleep_ns - t->prev;
    t->prev = asleep_ns;
    if (grew <= SUSPEND_GAP_NS) return 0;
    t->resumes++;
    t->total_ns += grew;
    return grew;
}

static inline int st_line_due(const SuspendTrack *t) { return t->resumes && t->resumes <= SUSPEND_LINES; }

static inline int64_t st_total_s(const SuspendTrack *t, uint64_t asleep_ns, int ok) {
    if (!t->on || !ok || asleep_ns < t->base) return -1;
    return (int64_t)((asleep_ns - t->base + 500000000ull) / 1000000000ull);
}
