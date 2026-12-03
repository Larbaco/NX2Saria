#pragma once

#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum {
    CACHE_STAMP_NONE = 0,
    CACHE_STAMP_MATCHES = 1,
    CACHE_STAMP_DIFFERS = 2,
};

enum {
    CACHE_STAMP_READ = 0,
    CACHE_STAMP_READ_STAMP = 1,
    CACHE_STAMP_CARRY = 2,
    CACHE_STAMP_DROP = 3,
    CACHE_STAMP_MOVE = 4,
    CACHE_STAMP_PRUNE = 5,
};

static inline int cache_stamp_hexval(char c, int *v) {
    if (c >= '0' && c <= '9') return *v = c - '0', 1;
    if (c >= 'a' && c <= 'f') return *v = c - 'a' + 10, 1;
    if (c >= 'A' && c <= 'F') return *v = c - 'A' + 10, 1;
    return 0;
}

static inline int cache_stamp_parse(const char *text, size_t n, uint8_t id[32]) {
    if (!text || n < 64) return 0;
    for (int i = 0; i < 32; i++) {
        int hi, lo;
        if (!cache_stamp_hexval(text[2 * i], &hi) || !cache_stamp_hexval(text[2 * i + 1], &lo)) return 0;
        id[i] = (uint8_t)(hi << 4 | lo);
    }
    for (size_t k = 64; k < n; k++)
        if (text[k] != '\n' && text[k] != '\r' && text[k] != ' ' && text[k] != '\t') return 0;
    return 1;
}

static inline void cache_stamp_format(const uint8_t id[32], char out[66]) {
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < 32; i++) out[2 * i] = hex[id[i] >> 4], out[2 * i + 1] = hex[id[i] & 15];
    out[64] = '\n', out[65] = 0;
}

static inline int cache_stamp_state(const char *text, size_t n, const uint8_t cur[32], uint8_t stamped[32]) {
    if (!cache_stamp_parse(text, n, stamped)) return CACHE_STAMP_NONE;
    return memcmp(stamped, cur, 32) ? CACHE_STAMP_DIFFERS : CACHE_STAMP_MATCHES;
}

static inline int cache_stamp_action(int state, int carried, int prep) {
    switch (state) {
    case CACHE_STAMP_MATCHES: return CACHE_STAMP_READ;
    case CACHE_STAMP_DIFFERS: return prep ? CACHE_STAMP_DROP : carried ? CACHE_STAMP_CARRY : CACHE_STAMP_MOVE;
    default: return CACHE_STAMP_READ_STAMP;
    }
}

static inline uint64_t cache_carry_cap(uint64_t base) { return base + base / 4; }

static inline int cache_carry_over(uint64_t total, uint64_t base) { return base && total > cache_carry_cap(base); }

static inline uint64_t cache_carry_base(int had, uint64_t base, uint64_t total) { return had && base ? base : total; }

static inline int cache_carry_prune(int action, int had, uint64_t total, uint64_t base) {
    return action == CACHE_STAMP_READ && had && cache_carry_over(total, base) ? CACHE_STAMP_PRUNE : action;
}

static inline int cache_carry_parse(const char *text, size_t n, uint8_t from[32], uint64_t *base, int *clean) {
    *base = 0, *clean = 0;
    if (!text || n < 66 || text[64] != ' ' || !cache_stamp_parse(text, 64, from)) return 0;
    size_t k = 65;
    uint64_t v = 0;
    int digits = 0, flag = 0;
    for (; k < n && text[k] >= '0' && text[k] <= '9'; k++, digits++) {
        if (digits >= 19) return 0;
        v = v * 10 + (uint64_t)(text[k] - '0');
    }
    if (!digits) return 0;
    if (k + 1 < n && text[k] == ' ' && (text[k + 1] == '0' || text[k + 1] == '1')) flag = text[k + 1] == '1', k += 2;
    for (; k < n; k++)
        if (text[k] != '\n' && text[k] != '\r' && text[k] != ' ' && text[k] != '\t') return 0;
    *base = v, *clean = flag;
    return 1;
}

static inline size_t cache_carry_format(const uint8_t from[32], uint64_t base, int clean, char out[96]) {
    char id[66];
    cache_stamp_format(from, id);
    id[64] = 0;
    int n = snprintf(out, 96, "%s %llu %d\n", id, (unsigned long long)base, clean ? 1 : 0);
    return n > 0 && n < 96 ? (size_t)n : 0;
}

static inline int cache_carry_keeps_play(int clean, int64_t play_size) { return clean && play_size > 0; }

static inline int cache_base_at_exit(int prep, int64_t base_size) { return !prep && base_size <= 0; }

static inline int cache_save_writes_base(int play, int fold, int base_at_exit, int exiting) {
    return !play || fold || (base_at_exit && exiting);
}

static inline void cache_stamp_sibling(const char *path, const char *suffix, char *out, size_t cap) {
    if (!cap) return;
    size_t n = strlen(path), k = strlen(suffix);
    if (n > 4 && !strcmp(path + n - 4, ".bin")) n -= 4;
    if (n > cap - 1) n = cap - 1;
    memcpy(out, path, n);
    if (k > cap - 1 - n) k = cap - 1 - n;
    memcpy(out + n, suffix, k);
    out[n + k] = 0;
}

static inline const char *cache_stamp_state_name(int state) {
    return state == CACHE_STAMP_MATCHES ? "matches" : state == CACHE_STAMP_DIFFERS ? "differs" : "none";
}

static inline const char *cache_stamp_action_name(int action) {
    switch (action) {
    case CACHE_STAMP_READ: return "read";
    case CACHE_STAMP_READ_STAMP: return "read, stamped for the next start";
    case CACHE_STAMP_CARRY: return "read for the carried shaders, stamp kept";
    case CACHE_STAMP_MOVE: return "read, carried to this translator's stamp";
    case CACHE_STAMP_PRUNE: return "deleted, over the carry's cap; starting empty";
    default: return "deleted, starting empty";
    }
}
