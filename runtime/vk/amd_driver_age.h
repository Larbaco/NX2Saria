#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define ADA_MIN_MAJOR 2u
#define ADA_MIN_MINOR 0u
#define ADA_MIN_PATCH 262u
#define ADA_STATE_FILE "amd-driver-notice.txt"
#define ADA_URL "https://www.amd.com/en/support/download/drivers.html"

enum { ADA_NOT_AMD, ADA_NOT_WINDOWS, ADA_CURRENT, ADA_OLD };

static inline uint32_t ada_make(unsigned major, unsigned minor, unsigned patch) {
    return (uint32_t)(major & 0x7f) << 22 | (uint32_t)(minor & 0x3ff) << 12 | (uint32_t)(patch & 0xfff);
}

static inline uint32_t ada_min(void) { return ada_make(ADA_MIN_MAJOR, ADA_MIN_MINOR, ADA_MIN_PATCH); }

static inline int ada_text(char *out, size_t cap, uint32_t raw) {
    return snprintf(out, cap, "%u.%u.%u", (unsigned)(raw >> 22 & 0x7f), (unsigned)(raw >> 12 & 0x3ff),
                    (unsigned)(raw & 0xfff));
}

static inline int ada_verdict(int amd_proprietary, int windows, uint32_t raw) {
    if (!amd_proprietary) return ADA_NOT_AMD;
    if (!windows) return ADA_NOT_WINDOWS;
    return (raw & 0x1fffffffu) < ada_min() ? ADA_OLD : ADA_CURRENT;
}

static inline int ada_told(const char *state, const char *version) {
    size_t n = strlen(version);
    for (const char *line = state; line && *line;) {
        const char *end = strchr(line, '\n');
        size_t len = end ? (size_t)(end - line) : strlen(line);
        if (len && line[len - 1] == '\r') len--;
        if (len == sizeof "noticed = " - 1 + n && !strncmp(line, "noticed = ", sizeof "noticed = " - 1) &&
            !strncmp(line + sizeof "noticed = " - 1, version, n))
            return 1;
        line = end ? end + 1 : NULL;
    }
    return 0;
}

static inline int ada_state(char *out, size_t cap, const char *version) {
    return snprintf(out, cap, "# NX2Saria: the AMD driver version the game last asked to update. The game writes this "
                              "file; delete it to see the notice again.\nnoticed = %s\n", version);
}
