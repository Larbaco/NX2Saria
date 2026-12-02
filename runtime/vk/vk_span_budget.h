#pragma once
#include <stdint.h>

#define GTT_MARGIN_MIN (512ull << 20)
#define GTT_SMALL (12ull << 30)
#define GTT_SPAN_SMALL_MB 16
#define GTT_SPAN_MB 64

enum { GTT_SPAN_WHOLE, GTT_SPAN_CUT, GTT_SPAN_OVER };

static inline uint64_t gtt_effective(uint64_t heap, uint64_t limit) { return limit && limit < heap ? limit : heap; }

static inline uint64_t gtt_margin(uint64_t heap) {
    uint64_t m = heap / 16;
    return m > GTT_MARGIN_MIN ? m : GTT_MARGIN_MIN;
}

static inline uint64_t gtt_budget(uint64_t driver_budget, uint64_t limit) {
    return limit && (!driver_budget || limit < driver_budget) ? limit : driver_budget;
}

static inline int gtt_fits(uint64_t used, uint64_t budget, uint64_t margin, uint64_t n) {
    return budget > margin && used + n <= budget - margin;
}

static inline int gtt_span_mb(uint64_t heap, int asked) {
    if (asked > 0) return asked;
    return heap && heap < GTT_SMALL ? GTT_SPAN_SMALL_MB : GTT_SPAN_MB;
}

static inline int gtt_span_plan(int on, uint64_t used, uint64_t budget, uint64_t margin, uint64_t aligned, uint64_t own) {
    if (!on || gtt_fits(used, budget, margin, aligned)) return GTT_SPAN_WHOLE;
    if (own < aligned && gtt_fits(used, budget, margin, own)) return GTT_SPAN_CUT;
    return GTT_SPAN_OVER;
}
