#pragma once
#include <stdint.h>

#define VIEW_USAGE_STORAGE 0x8u

static inline uint32_t view_usage_without_storage(uint32_t image_usage, int format_storage, int chained) {
    if (chained || !(image_usage & VIEW_USAGE_STORAGE) || format_storage) return 0;
    return image_usage & ~VIEW_USAGE_STORAGE;
}
