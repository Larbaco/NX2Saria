#include <stdio.h>
#include <string.h>

#include "group_marks_pick.h"

static int failed;
#define CHECK(cond, ...) do { if (!(cond)) { failed++; printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    static const struct { const char *set; int marker, pass_off, windows, amd, want; } cases[] = {
        {NULL, 1, 0, 1, 1, GMP_OFF_AMD_WINDOWS},  {"", 1, 0, 1, 1, GMP_OFF_AMD_WINDOWS},
        {"auto", 1, 0, 1, 1, GMP_OFF_AMD_WINDOWS}, {"1", 1, 0, 1, 1, GMP_ON_SETTING},
        {"0", 1, 0, 1, 1, GMP_OFF_SETTING},        {NULL, 1, 0, 0, 1, GMP_ON_AUTO},
        {"auto", 1, 0, 0, 1, GMP_ON_AUTO},         {"auto", 1, 0, 1, 0, GMP_ON_AUTO},
        {"auto", 1, 0, 0, 0, GMP_ON_AUTO},         {"0", 1, 0, 0, 0, GMP_OFF_SETTING},
        {"1", 1, 0, 0, 0, GMP_ON_SETTING},         {"1", 0, 0, 1, 1, GMP_OFF_NO_MARKER},
        {"1", 0, 1, 0, 0, GMP_OFF_PASS_CRUMBS},    {"auto", 0, 0, 0, 0, GMP_OFF_NO_MARKER},
    };
    for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
        int got = gmp_pick(cases[i].set, cases[i].marker, cases[i].pass_off, cases[i].windows, cases[i].amd);
        CHECK(got == cases[i].want, "case %zu (%s, marker %d, pass off %d, windows %d, AMD %d): %d, want %d", i,
              cases[i].set ? cases[i].set : "unset", cases[i].marker, cases[i].pass_off, cases[i].windows,
              cases[i].amd, got, cases[i].want);
    }
    CHECK(gmp_on(GMP_ON_AUTO) && gmp_on(GMP_ON_SETTING), "the two on picks are on");
    CHECK(!gmp_on(GMP_OFF_SETTING) && !gmp_on(GMP_OFF_AMD_WINDOWS) && !gmp_on(GMP_OFF_PASS_CRUMBS) &&
              !gmp_on(GMP_OFF_NO_MARKER), "the four off picks are off");
    CHECK(!strcmp(gmp_reason(GMP_OFF_AMD_WINDOWS), "auto: off on Windows with AMD's driver while a crash rate is "
                                                   "checked; NX2SARIA_GROUP_MARKS=1 turns them on"),
          "the reason of the Windows AMD default: %s", gmp_reason(GMP_OFF_AMD_WINDOWS));
    CHECK(strstr(gmp_reason(GMP_OFF_SETTING), "NX2SARIA_GROUP_MARKS=0") && strstr(gmp_reason(GMP_ON_SETTING), "=1") &&
              strstr(gmp_reason(GMP_OFF_PASS_CRUMBS), "PASS_CRUMBS=0") &&
              strstr(gmp_reason(GMP_OFF_NO_MARKER), "VK_AMD_buffer_marker"),
          "each reason names its cause");
    printf("group_marks_pick_check: %s\n", failed ? "FAILED" : "passed");
    return failed != 0;
}
