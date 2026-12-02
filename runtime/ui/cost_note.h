#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    volatile int32_t busy;
    uint64_t n, all, longest, checks0, os0, skipped;
    int lines;
} CostNote;

static inline int cost_note_add(CostNote *s, uint64_t ns, uint64_t every, int max_lines, uint64_t checks, uint64_t os,
                                char *out, size_t cap) {
    if (__atomic_exchange_n(&s->busy, 1, __ATOMIC_ACQUIRE)) {
        __atomic_add_fetch(&s->skipped, 1, __ATOMIC_RELAXED);
        return 0;
    }
    int due = 0;
    s->n++, s->all += ns;
    if (ns > s->longest) s->longest = ns;
    if (s->n >= every) {
        uint64_t skipped = __atomic_exchange_n(&s->skipped, 0, __ATOMIC_RELAXED);
        if (s->lines++ < max_lines) {
            int k = snprintf(out, cap, "menu_mouse: %llu screen updates took %.2f ms in all (%.1f us each, the longest %.3f "
                             "ms); %llu pointer checks, %llu of them by a system call", (unsigned long long)s->n,
                             s->all / 1e6, s->all / 1e3 / s->n, s->longest / 1e6, (unsigned long long)(checks - s->checks0),
                             (unsigned long long)(os - s->os0));
            if (skipped && k > 0 && (size_t)k < cap)
                snprintf(out + k, cap - (size_t)k, "; %llu updates left out, another thread was counting one",
                         (unsigned long long)skipped);
            due = 1;
        }
        s->n = s->all = s->longest = 0, s->checks0 = checks, s->os0 = os;
    }
    __atomic_store_n(&s->busy, 0, __ATOMIC_RELEASE);
    return due;
}
