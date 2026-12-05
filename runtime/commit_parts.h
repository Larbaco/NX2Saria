#pragma once

#include <stdint.h>
#include <stdio.h>

#define COMMIT_PARTS_MAX 8
#define COMMIT_PARTS_SHOWN 3

typedef struct {
    const char *name;
    double mb;
} CommitPart;

static inline size_t commit_parts_text(char *out, size_t size, double session_s, const CommitPart *parts, int count,
                                       double measured_s) {
    if (!size) return 0;
    int n = snprintf(out, size, ", %.0f s in", session_s > 0 ? session_s : 0);
    if (n < 0 || (size_t)n >= size) return out[size - 1] = 0, size - 1;
    size_t k = (size_t)n;
    int used[COMMIT_PARTS_MAX] = {0}, shown = 0;
    if (count > COMMIT_PARTS_MAX) count = COMMIT_PARTS_MAX;
    while (shown < COMMIT_PARTS_SHOWN) {
        int best = -1;
        for (int i = 0; i < count; i++)
            if (!used[i] && parts[i].mb >= 0.5 && (best < 0 || parts[i].mb > parts[best].mb)) best = i;
        if (best < 0) break;
        used[best] = 1;
        n = snprintf(out + k, size - k, "%s%s %.0f", shown ? ", " : ": ", parts[best].name, parts[best].mb);
        if (n < 0 || (size_t)n >= size - k) return out[k] = 0, k;
        k += (size_t)n, shown++;
    }
    if (shown) {
        n = snprintf(out + k, size - k, " MB at %.0f s", measured_s > 0 ? measured_s : 0);
        if (n < 0 || (size_t)n >= size - k) return out[k] = 0, k;
        k += (size_t)n;
    }
    return k;
}

static inline int commit_parts_now(CommitPart *parts, double proc_mb, double gpu_mb, double heap_mb, double maps_mb) {
    if (!(proc_mb >= 0)) return 0;
    double gpu = gpu_mb > 0 ? gpu_mb : 0, other = proc_mb - gpu - heap_mb - maps_mb;
    parts[0] = (CommitPart){"GPU", gpu};
    parts[1] = (CommitPart){"heap", heap_mb};
    parts[2] = (CommitPart){"maps", maps_mb};
    parts[3] = (CommitPart){"other", other > 0 ? other : 0};
    return 4;
}

static inline size_t commit_parts_all(char *out, size_t size, const CommitPart *parts, int count, int pipes_known,
                                      uint64_t gfx, uint64_t comp) {
    if (!size) return 0;
    size_t k = 0;
    out[0] = 0;
    if (count > COMMIT_PARTS_MAX) count = COMMIT_PARTS_MAX;
    for (int i = 0; i < count; i++) {
        int n = snprintf(out + k, size - k, "%s%s %.0f", i ? ", " : "", parts[i].name, parts[i].mb);
        if (n < 0 || (size_t)n >= size - k) return out[k] = 0, k;
        k += (size_t)n;
    }
    if (count) {
        int n = snprintf(out + k, size - k, " MB");
        if (n < 0 || (size_t)n >= size - k) return out[k] = 0, k;
        k += (size_t)n;
    }
    if (pipes_known) {
        int n = snprintf(out + k, size - k, "%spipelines %llu graphics, %llu compute", count ? "; " : "",
                         (unsigned long long)gfx, (unsigned long long)comp);
        if (n < 0 || (size_t)n >= size - k) return out[k] = 0, k;
        k += (size_t)n;
    }
    return k;
}
