#pragma once
#include <stdint.h>
#include <stdio.h>

#define VK_SPAN_CAP (1ull << 30)

static inline uint64_t vk_span_cap(uint64_t udmabuf_limit) {
    return udmabuf_limit < VK_SPAN_CAP ? udmabuf_limit : VK_SPAN_CAP;
}

static inline void vk_unbacked_why(char *out, size_t n, int dmabuf_on, int gtt_refused, uint64_t size, uint64_t cap,
                                   uint64_t udmabuf_limit) {
    if (!n) return;
    if (dmabuf_on && gtt_refused && size <= cap) {
        snprintf(out, n, "no room for its span in the GTT budget (the line `mem: GTT budget` has the figures)");
        return;
    }
    if (!dmabuf_on || size <= cap) {
        snprintf(out, n, "the import failed");
        return;
    }
    snprintf(out, n, "larger than the %llu MiB a dma-buf of guest memory may hold here (the least of udmabuf's %llu MiB "
             "and %llu MiB)", (unsigned long long)(cap >> 20), (unsigned long long)(udmabuf_limit >> 20),
             (unsigned long long)(VK_SPAN_CAP >> 20));
}
