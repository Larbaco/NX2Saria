#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

static const uint8_t carry_refused_ids[][32] = {
    {0x4c, 0xef, 0x6d, 0xbc, 0x9e, 0x28, 0xce, 0x24, 0x84, 0x91, 0x49, 0xcc, 0x60, 0xf1, 0x4b, 0x56,
     0x41, 0xc6, 0x9c, 0x0f, 0x94, 0x54, 0x23, 0x27, 0xd1, 0xa1, 0x7c, 0x17, 0x88, 0x1b, 0xaf, 0xc8},
    {0x69, 0x22, 0x16, 0xb8, 0x8e, 0x11, 0xd8, 0xbc, 0x00, 0xc2, 0x42, 0xa6, 0xf1, 0x6a, 0xf5, 0xd0,
     0xc3, 0xb5, 0x58, 0x1e, 0xb9, 0xba, 0xcb, 0xec, 0xf8, 0xdf, 0xba, 0x71, 0xb1, 0xf7, 0x63, 0x3d},
};

#define CARRY_REFUSED_N (sizeof carry_refused_ids / sizeof carry_refused_ids[0])

static inline int carry_refused(const uint8_t id[32], const uint8_t *extra) {
    for (size_t i = 0; i < CARRY_REFUSED_N; i++)
        if (!memcmp(id, carry_refused_ids[i], 32)) return 1;
    return extra && !memcmp(id, extra, 32);
}

static inline int carry_split(const uint8_t (*ids)[32], int n, const uint8_t current[32], const uint8_t *extra,
                              uint8_t (*prev)[32], uint8_t (*refused)[32], int *n_refused) {
    int n_prev = 0;
    *n_refused = 0;
    for (int i = 0; i < n; i++) {
        if (!memcmp(ids[i], current, 32)) continue;
        if (carry_refused(ids[i], extra)) memcpy(refused[(*n_refused)++], ids[i], 32);
        else memcpy(prev[n_prev++], ids[i], 32);
    }
    return n_prev;
}

typedef struct {
    void *ctx;
    void (*key_of)(const uint8_t id[32], const uint8_t iid[32], uint8_t key[32]);
    int (*present)(void *ctx, const uint8_t key[32]);
    void (*drop)(void *ctx, const uint8_t key[32], const uint8_t iid[32]);
} CarryRefuseOps;

static inline size_t carry_refuse_scan(const uint8_t eff[32], const uint8_t (*iids)[32], size_t n,
                                       const CarryRefuseOps *o) {
    size_t found = 0;
    for (size_t i = 0; i < n; i++) {
        uint8_t key[32];
        o->key_of(eff, iids[i], key);
        if (!o->present(o->ctx, key)) continue;
        o->drop(o->ctx, key, iids[i]);
        found++;
    }
    return found;
}
