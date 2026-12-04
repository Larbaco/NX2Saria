#include <stdio.h>
#include <string.h>

#include "vk_val_count.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static ValCount c;

int main(void) {
    uint32_t kept = 0;
    for (int i = 0; i < 282; i++) kept += val_count_keep(val_count_add(&c, 0x938b32, "VUID-VkShaderModuleCreateInfo-pCode-08741", 1));
    CHECK(kept == VAL_PER_KIND, "a kind of 282 messages kept %u, not %d", kept, VAL_PER_KIND);
    kept = 0;
    for (int i = 0; i < 3; i++) kept += val_count_keep(val_count_add(&c, 0x123, "VUID-vkDestroyDevice-device-05137", 1));
    CHECK(kept == 3, "a kind of 3 messages after a noisy one kept %u", kept);
    CHECK(val_count_keep(val_count_add(&c, 0x79de34d4, NULL, 0)), "a message without a name was not kept");
    CHECK(val_count_add(&c, 0x79de34d4, "", 0) == 2, "an empty name and none are not the same kind");
    CHECK(val_count_add(&c, 0x777, "VUID-vkDestroyDevice-device-05137", 1) == 1, "the same name with another id is not a kind of its own");
    CHECK(c.total == 282 + 3 + 2 + 1 && c.kinds == 4, "total %u, kinds %u", c.total, c.kinds);

    uint16_t idx[VAL_KINDS];
    uint32_t n = val_count_order(&c, idx);
    CHECK(n == 4 && c.k[idx[0]].n == 282 && c.k[idx[1]].n == 3 && c.k[idx[2]].n == 2 && c.k[idx[3]].n == 1,
          "the order by count: %u %u %u %u", c.k[idx[0]].n, c.k[idx[1]].n, c.k[idx[2]].n, c.k[idx[3]].n);
    CHECK(c.k[idx[0]].errors == 282 && c.k[idx[2]].errors == 0, "the error counts");
    CHECK(!strcmp(c.k[idx[2]].name, "no id"), "a message without a name is listed as %s", c.k[idx[2]].name);

    ValCount full;
    memset(&full, 0, sizeof full);
    char name[32];
    for (int i = 0; i < VAL_KINDS; i++) snprintf(name, sizeof name, "VUID-%d", i), val_count_add(&full, i, name, 1);
    CHECK(val_count_add(&full, 9999, "VUID-past", 1) == 0 && !val_count_keep(0), "a kind past the table was kept");
    CHECK(full.uncounted == 1 && full.total == VAL_KINDS + 1, "uncounted %u, total %u", full.uncounted, full.total);
    CHECK(val_count_add(&full, 3, "VUID-3", 1) == 2, "a known kind stops counting once the table is full");

    printf("val_count_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
