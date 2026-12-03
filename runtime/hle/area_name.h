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
