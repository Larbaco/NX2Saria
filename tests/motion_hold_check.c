#include <stdio.h>
#include <string.h>
#include "heap_lazy_auto.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int lazy_of(int choice) { return choice == HL_LAZY_AUTO || choice == HL_LAZY_SETTING; }

static int hold_for(const char *setting, double used, double limit, int knob) {
    int lazy = lazy_of(heap_lazy_choice(heap_lazy_setting(setting), used, limit, 6910));
    return motion_hold_on(knob, lazy);
}

int main(void) {
    CHECK(hold_for("auto", 12000, 40000, 1) == 1, "auto with room: the heap is committed whole, one hold a capture");
    CHECK(hold_for(NULL, 12000, 40000, 1) == 1, "unset is auto: one hold a capture");
    CHECK(hold_for("auto", 30000, 32000, 1) == 0, "auto, short of commit: the heap is lazy, a hold per read");
    CHECK(hold_for("auto", -1, -1, 1) == 1, "auto without the system's numbers: committed whole, one hold");
    CHECK(hold_for("1", 12000, 40000, 1) == 0, "heap_lazy = 1: a hold per read");
    CHECK(hold_for("0", 30000, 32000, 1) == 1, "heap_lazy = 0, even short: one hold");
    CHECK(hold_for("auto", 12000, 40000, 0) == 0 && hold_for("auto", 30000, 32000, 0) == 0,
          "NX2SARIA_MOTION_OWNER_HOLD=0: a hold per read either way");

    if (fails) return printf("motion_hold_check: %d checks failed\n", fails), 1;
    printf("motion_hold_check: all checks passed\n");
    return 0;
}
