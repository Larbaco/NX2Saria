#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#define CC_FLOOR_MIN_MB 4096.0
#define CC_NOTE_EVERY_NS (60ull * 1000000000ull)
#define CC_NOTE_LINES 30
#define CC_LATE_EVERY_NS (600ull * 1000000000ull)
#define CC_LATE_LINES 18

static inline double cc_floor_mb(long long set_mb, double limit_mb) {
    if (set_mb > 0) return (double)set_mb;
    return limit_mb / 10 > CC_FLOOR_MIN_MB ? limit_mb / 10 : CC_FLOOR_MIN_MB;
}

static inline int cc_low(double free_mb, double floor_mb) { return free_mb < floor_mb; }

static inline int cc_critical(double free_mb, double floor_mb) { return free_mb < floor_mb / 2; }

static inline int cc_note_due(int notes, uint64_t since_noted_ns) {
    if (notes < CC_NOTE_LINES) return since_noted_ns >= CC_NOTE_EVERY_NS;
    return notes < CC_NOTE_LINES + CC_LATE_LINES && since_noted_ns >= CC_LATE_EVERY_NS;
}

static inline int cc_fatal_note(char *out, size_t cap, int watched, int retire, double free_mb, double limit_mb,
                                double floor_mb, int on, double for_s, int switches) {
    if (!cap) return 0;
    if (!watched) return snprintf(out, cap, "fatal: system commit: not watched (no commit limit here, or "
                                            "NX2SARIA_TEX_COMMIT_FREE_MB=0)");
    if (free_mb < 0 || limit_mb <= 0) return snprintf(out, cap, "fatal: system commit: not read yet");
    char state[48];
    if (cc_critical(free_mb, floor_mb) && on) snprintf(state, sizeof state, "critical for %.0f s", for_s);
    else snprintf(state, sizeof state, "%s", cc_critical(free_mb, floor_mb) ? "critical" : cc_low(free_mb, floor_mb)
                                                                                 ? "low" : "not low");
    char tail[96];
    if (retire) snprintf(tail, sizeof tail, "critical %d times this session", switches);
    else snprintf(tail, sizeof tail, "textures are not retired for it (NX2SARIA_TEX_COMMIT_RETIRE=0)");
    return snprintf(out, cap, "fatal: system commit %s: %.0f MB free of %.0f MB, the floor %.0f MB; %s", state,
                    free_mb, limit_mb, floor_mb, tail);
}
