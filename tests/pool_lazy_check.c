#include <stdio.h>

#include "vk_pool_lazy.h"

static int fails;
#define MIB (1ull << 20)
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    uint64_t def = pool_lazy_mb(NULL);
    CHECK(def == 1024, "unset: %llu MiB", (unsigned long long)def);
    CHECK(pool_lazy_mb("") == 1024, "empty: %llu MiB", (unsigned long long)pool_lazy_mb(""));
    CHECK(pool_lazy_mb("0") == 0, "0 turns it off: %llu", (unsigned long long)pool_lazy_mb("0"));
    CHECK(pool_lazy_mb("-5") == 0, "a negative value turns it off: %llu", (unsigned long long)pool_lazy_mb("-5"));
    CHECK(pool_lazy_mb("512") == 512, "512: %llu", (unsigned long long)pool_lazy_mb("512"));

    uint64_t big = 0x98000000ull;
    CHECK(pool_lazy(big, def, 0, 0), "the 2432 MiB pool of 1.1.1 waits for its first GPU use");
    CHECK(!pool_lazy(1024 * MIB, def, 0, 0), "a pool of exactly 1024 MiB is imported when made");
    CHECK(pool_lazy(1024 * MIB + 4096, def, 0, 0), "a pool one page over 1024 MiB waits");
    CHECK(!pool_lazy(64 * MIB, def, 0, 0), "a 64 MiB pool is imported when made");
    CHECK(!pool_lazy(big, pool_lazy_mb("0"), 0, 0), "NX2SARIA_POOL_LAZY_MB=0: the 2432 MiB pool is imported when made");
    CHECK(!pool_lazy(big, def, 1, 0), "dma-buf imports keep their own rule");
    CHECK(!pool_lazy(big, def, 0, 1), "shadow storage keeps its own rule");
    CHECK(pool_lazy(600 * MIB, pool_lazy_mb("512"), 0, 0), "512: a 600 MiB pool waits");

    CHECK(pool_lazy_back(1, 1), "a resolve for the GPU imports a waiting pool");
    CHECK(!pool_lazy_back(1, 0), "a lookup does not import a waiting pool");
    CHECK(pool_lazy_back(0, 1) && pool_lazy_back(0, 0), "a pool given back as texture storage comes back on either");

    if (fails) {
        printf("pool_lazy_check: %d failed\n", fails);
        return 1;
    }
    printf("pool_lazy_check: all checks passed\n");
    return 0;
}
