#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define VAL_KINDS 128
#define VAL_PER_KIND 10
#define VAL_NAME 72

typedef struct {
    int32_t id;
    uint32_t n, errors;
    char name[VAL_NAME];
} ValKind;

typedef struct {
    ValKind k[VAL_KINDS];
    uint32_t kinds, total, uncounted;
} ValCount;

static inline uint32_t val_count_add(ValCount *c, int32_t id, const char *name, int error) {
    const char *nm = name && *name ? name : "no id";
    c->total++;
    for (uint32_t i = 0; i < c->kinds; i++) {
        ValKind *k = &c->k[i];
        if (k->id == id && !strncmp(k->name, nm, VAL_NAME - 1)) return k->errors += error != 0, ++k->n;
    }
    if (c->kinds == VAL_KINDS) return c->uncounted++, 0;
    ValKind *k = &c->k[c->kinds++];
    k->id = id, k->n = 1, k->errors = error != 0;
    snprintf(k->name, sizeof k->name, "%s", nm);
    return 1;
}

static inline uint32_t val_count_order(const ValCount *c, uint16_t *idx) {
    for (uint32_t i = 0; i < c->kinds; i++) {
        uint32_t j = i;
        while (j && c->k[idx[j - 1]].n < c->k[i].n) idx[j] = idx[j - 1], j--;
        idx[j] = (uint16_t)i;
    }
    return c->kinds;
}

static inline int val_count_keep(uint32_t n) { return n && n <= VAL_PER_KIND; }
