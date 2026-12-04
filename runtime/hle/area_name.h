#pragma once

#include <stdio.h>
#include <string.h>

static inline int area_name(const char *p, char *name, size_t cap) {
    static const char tail[] = "_Static.bcett.byml";
    if (strncmp(p, "Banc/", 5)) return 0;
    const char *leaf = strrchr(p, '/'), *t = leaf ? strstr(leaf, tail) : NULL;
    if (!t || (t[sizeof tail - 1] && strcmp(t + sizeof tail - 1, ".zs"))) return 0;
    snprintf(name, cap, "%.*s", (int)(t - leaf - 1), leaf + 1);
    return 1;
}

typedef struct {
    char now[64], pending[64];
} AreaWatch;

static inline int area_text_ok(const char *a) {
    size_t n = strlen(a);
    if (n < 3 || n > 63) return 0;
    for (size_t i = 0; i < n; i++)
        if (!((a[i] >= 'A' && a[i] <= 'Z') || (a[i] >= 'a' && a[i] <= 'z') || (a[i] >= '0' && a[i] <= '9') || a[i] == '_'))
            return 0;
    return 1;
}

static inline int area_watch_step(AreaWatch *w, const char *read) {
    if (!area_text_ok(read) || !strcmp(read, w->now)) {
        w->pending[0] = 0;
        return 0;
    }
    if (strcmp(read, w->pending)) {
        snprintf(w->pending, sizeof w->pending, "%s", read);
        return 0;
    }
    snprintf(w->now, sizeof w->now, "%s", read);
    w->pending[0] = 0;
    return 1;
}
