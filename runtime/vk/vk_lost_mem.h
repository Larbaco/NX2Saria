#pragma once
#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint32_t heap;
    uint64_t size, used, budget;
} VkLostHeap;

static inline size_t vk_lost_host_line(char *o, size_t n, const VkLostHeap *h, int nh, int exact, int dmabuf_on, int spans,
                                       int64_t span_bytes) {
    const double M = 1048576.0;
    size_t k = 0;
    if (!n) return 0;
    o[0] = 0;
#define LH_PUT(...) do { if (k < n) { int w_ = snprintf(o + k, n - k, __VA_ARGS__); if (w_ > 0) k += (size_t)w_; } } while (0)
    LH_PUT("vk: system memory the GPU maps (amdgpu's GTT on Linux) when the device was lost:");
    if (!nh) LH_PUT(" no heap without device-local memory");
    for (int i = 0; i < nh; i++)
        LH_PUT("%s heap %u %.0f of %.0f MiB, budget %.0f MiB", i ? ";" : "", h[i].heap, h[i].used / M, h[i].size / M,
               h[i].budget / M);
    LH_PUT(" (%s)", exact ? "the driver's figures, every program counted in the budget" : "this game's own allocations only");
    if (dmabuf_on) LH_PUT("; the game's dma-buf spans of its memory %d live, %.0f MiB", spans, span_bytes / M);
    else LH_PUT("; no dma-buf spans (imports or shadow copies, in the heaps above)");
#undef LH_PUT
    return k < n ? k : n - 1;
}
