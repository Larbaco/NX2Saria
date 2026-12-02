#include <math.h>
#include <stdio.h>
#include "heap_lazy_auto.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    CHECK(heap_lazy_setting(NULL) == -1, "unset is auto");
    CHECK(heap_lazy_setting("auto") == -1 && heap_lazy_setting("") == -1 && heap_lazy_setting("maybe") == -1,
          "auto, empty and unknown words are auto");
    CHECK(heap_lazy_setting("0") == 0 && heap_lazy_setting("off") == 0 && heap_lazy_setting("FALSE") == 0 &&
          heap_lazy_setting("no") == 0, "the off words");
    CHECK(heap_lazy_setting("1") == 1 && heap_lazy_setting("On") == 1 && heap_lazy_setting("true") == 1 &&
          heap_lazy_setting("yes") == 1, "the on words");
    CHECK(heap_lazy_setting("10") == -1 && heap_lazy_setting("o") == -1, "no prefix matches");

    double heap = 6910;
    CHECK(heap_lazy_choice(-1, 12000, 40000, heap) == HL_EAGER, "28000 MB left: up front");
    CHECK(heap_lazy_choice(-1, 30000, 32000, heap) == HL_LAZY_AUTO, "2000 MB left for 6910: on first use");
    CHECK(heap_lazy_choice(-1, 32000 - heap - HEAP_LAZY_MARGIN_MB, 32000, heap) == HL_EAGER,
          "exactly the heap and the margin left: up front");
    CHECK(heap_lazy_choice(-1, 32000 - heap - HEAP_LAZY_MARGIN_MB + 1, 32000, heap) == HL_LAZY_AUTO,
          "1 MB short of the heap and the margin: on first use");
    CHECK(heap_lazy_choice(-1, 31000, 32000, heap) == HL_LAZY_AUTO, "less left than the heap alone: on first use");
    CHECK(heap_lazy_choice(0, 31000, 32000, heap) == HL_EAGER_SETTING, "heap_lazy = 0 wins, even short");
    CHECK(heap_lazy_choice(1, 12000, 40000, heap) == HL_LAZY_SETTING, "heap_lazy = 1 wins, even with room");
    CHECK(heap_lazy_choice(-1, -1, -1, heap) == HL_EAGER_UNKNOWN, "no numbers from the system: up front");
    CHECK(heap_lazy_choice(-1, 12000, 0, heap) == HL_EAGER_UNKNOWN, "a zero limit: up front");
    CHECK(heap_lazy_choice(-1, NAN, 32000, heap) == HL_EAGER_UNKNOWN && heap_lazy_choice(-1, 12000, NAN, heap) ==
          HL_EAGER_UNKNOWN, "NaN numbers: up front");
    CHECK(heap_lazy_choice(-1, 31000, 32000, 0) == HL_EAGER_UNKNOWN, "no heap to commit: nothing to decide");

    if (fails) return printf("heap_lazy_auto_check: %d checks failed\n", fails), 1;
    printf("heap_lazy_auto_check: all checks passed\n");
    return 0;
}
