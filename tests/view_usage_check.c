#include <stdio.h>

#include <vulkan/vulkan_core.h>

#include "vk_view_usage.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    CHECK(VIEW_USAGE_STORAGE == VK_IMAGE_USAGE_STORAGE_BIT, "the storage bit is not Vulkan's");
    uint32_t rt = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
                  VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT |
                  VK_IMAGE_USAGE_ATTACHMENT_FEEDBACK_LOOP_BIT_EXT;
    uint32_t u = view_usage_without_storage(rt, 0, 0);
    CHECK(u == (rt & ~VK_IMAGE_USAGE_STORAGE_BIT), "an R8G8B8A8_SRGB view of the bench's render target: %#x", u);
    CHECK(u & VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT && u & VK_IMAGE_USAGE_SAMPLED_BIT &&
          u & VK_IMAGE_USAGE_ATTACHMENT_FEEDBACK_LOOP_BIT_EXT, "the view lost a usage besides storage: %#x", u);
    CHECK(view_usage_without_storage(rt, 1, 0) == 0, "a view in a storage format is restricted");
    CHECK(view_usage_without_storage(rt & ~VK_IMAGE_USAGE_STORAGE_BIT, 0, 0) == 0, "an image without storage is restricted");
    CHECK(view_usage_without_storage(rt, 0, 1) == 0, "a view that already has a usage chained (block views) is changed");
    printf("view_usage_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
