#pragma once
#include <stdint.h>

#define UMA_RESERVE_MIN_MB 1536ull
#define UMA_FLOOR_MB 1024ull
#define UMA_BAND_MB 256ull
#define UMA_DOWN_NS 2000000000ull
#define UMA_UP_NS 5000000000ull
#define UMA_SAMPLE_NS 250000000ull
#define UMA_GAP_NS 3000000000ull

enum { UMA_AUTO = -1 };

typedef struct {
    uint64_t cap_mb, edge_mb, since_ns, last_ns;
    int side, set;
} UmaHyst;

static inline int uma_knob(const char *s) {
    if (!s || !*s || (s[0] == 'a' && s[1] == 'u' && s[2] == 't' && s[3] == 'o' && !s[4])) return UMA_AUTO;
    return s[0] == '1' && !s[1] ? 1 : s[0] == '0' && !s[1] ? 0 : UMA_AUTO;
}

static inline const char *uma_knob_name(int k) { return k == UMA_AUTO ? "auto" : k ? "1" : "0"; }

static inline int uma_on(int knob, int discrete) { return knob == UMA_AUTO ? !discrete : knob; }

static inline uint64_t uma_ram_mb(double physical_mb, double limit_mb) {
    double r = physical_mb > 0 ? physical_mb : limit_mb;
    if (limit_mb > 0 && limit_mb < r) r = limit_mb;
    return r > 0 ? (uint64_t)r : 0;
}

static inline uint64_t uma_reserve_mb(uint64_t ram_mb) {
    uint64_t t = ram_mb / 10;
    return t > UMA_RESERVE_MIN_MB ? t : UMA_RESERVE_MIN_MB;
}

static inline uint64_t uma_target_mb(uint64_t dev_used_mb, double used_mb, double limit_mb, uint64_t reserve_mb) {
    if (!(limit_mb > 0) || !(used_mb >= 0)) return 0;
    double room = limit_mb - used_mb - (double)reserve_mb;
    uint64_t t = dev_used_mb + (room > 0 ? (uint64_t)room : 0);
    return t < UMA_FLOOR_MB ? UMA_FLOOR_MB : t;
}

static inline int uma_step(UmaHyst *h, uint64_t target_mb, uint64_t now_ns) {
    if (!target_mb) return 0;
    int gap = h->set && now_ns - h->last_ns > UMA_GAP_NS;
    h->last_ns = now_ns;
    if (!h->set) {
        h->cap_mb = target_mb, h->set = 1, h->side = 0;
        return 1;
    }
    int side = target_mb + UMA_BAND_MB < h->cap_mb ? -1 : target_mb > h->cap_mb + UMA_BAND_MB ? 1 : 0;
    if (!side) {
        h->side = 0;
        return 0;
    }
    if (side != h->side || gap) {
        h->side = side, h->since_ns = now_ns, h->edge_mb = target_mb;
        return 0;
    }
    if (side < 0 ? target_mb > h->edge_mb : target_mb < h->edge_mb) h->edge_mb = target_mb;
    if (now_ns - h->since_ns < (side < 0 ? UMA_DOWN_NS : UMA_UP_NS)) return 0;
    h->cap_mb = h->edge_mb, h->side = 0;
    return 1;
}

static inline uint64_t uma_budget(uint64_t driver, const UmaHyst *h) {
    uint64_t cap = h->set ? h->cap_mb << 20 : 0;
    return cap && cap < driver ? cap : driver;
}
