#include <stdio.h>

#include "vk_pipe_back.h"

static PipeBack B;
static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    CHECK(!pipe_back_take(&B, 42), "an empty set takes nothing");
    for (uint64_t h = 1; h <= 20000; h++) pipe_back_put(&B, h * 0x9e3779b97f4a7c15ull);
    int got = 0;
    for (uint64_t h = 1; h <= 20000; h++) got += pipe_back_take(&B, h * 0x9e3779b97f4a7c15ull);
    CHECK(got == 20000, "20000 given back, %d found again", got);
    got = 0;
    for (uint64_t h = 1; h <= 20000; h++) got += pipe_back_take(&B, h * 0x9e3779b97f4a7c15ull);
    CHECK(got == 0, "a pipeline drawn again counts once: %d found a second time", got);
    pipe_back_put(&B, 7), pipe_back_put(&B, 7 + BACK_SLOTS);
    CHECK(pipe_back_take(&B, 7 + BACK_SLOTS) && pipe_back_take(&B, 7), "two keys in one slot's chain, both found");
    CHECK(!pipe_back_take(&B, 99), "a key never given back is not counted");
    pipe_back_put(&B, 5), pipe_back_put(&B, 5 + BACK_SLOTS), pipe_back_take(&B, 5);
    pipe_back_put(&B, 5 + BACK_SLOTS);
    CHECK(pipe_back_take(&B, 5 + BACK_SLOTS) && !pipe_back_take(&B, 5 + BACK_SLOTS),
          "a key given back twice, with a taken entry before it in its chain, comes back once");
    pipe_back_note(&B, 0.3, 1), pipe_back_note(&B, 12, 0), pipe_back_note(&B, 400, 0);
    CHECK(B.n == 3 && B.fast == 1 && B.hist[0] == 1 && B.hist[2] == 1 && B.hist[5] == 1 && B.max == 400,
          "the returns' bins: n %llu fast %llu", (unsigned long long)B.n, (unsigned long long)B.fast);
    if (fails) printf("%d checks failed\n", fails);
    else printf("pipe_back_check: ok (20000 pipelines given back and found again once each)\n");
    return fails != 0;
}
