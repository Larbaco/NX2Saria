#include <stdio.h>
#include <string.h>

#include "amd_driver_age.h"

static int failed;
#define CHECK(cond, ...) do { if (!(cond)) { failed++; printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const char *name(int v) {
    return v == ADA_OLD ? "old" : v == ADA_CURRENT ? "current" : v == ADA_NOT_WINDOWS ? "not windows" : "not amd";
}

int main(void) {
    static const struct { unsigned patch; int want; } amd[] = {
        {233, ADA_OLD}, {261, ADA_OLD}, {262, ADA_CURRENT}, {270, ADA_CURRENT}, {279, ADA_CURRENT},
        {283, ADA_CURRENT}, {353, ADA_CURRENT}, {401, ADA_CURRENT}, {499, ADA_CURRENT},
    };
    for (size_t i = 0; i < sizeof amd / sizeof *amd; i++) {
        uint32_t raw = ada_make(2, 0, amd[i].patch);
        int got = ada_verdict(1, 1, raw);
        CHECK(got == amd[i].want, "AMD 2.0.%u on Windows: %s, want %s", amd[i].patch, name(got), name(amd[i].want));
        CHECK(ada_verdict(1, 0, raw) == ADA_NOT_WINDOWS, "AMD 2.0.%u on Linux is not checked", amd[i].patch);
        CHECK(ada_verdict(0, 1, raw) == ADA_NOT_AMD, "another driver with the same number 2.0.%u is not checked",
              amd[i].patch);
    }
    CHECK(ada_verdict(1, 1, ada_make(1, 3, 999)) == ADA_OLD, "1.3.999 is older than 2.0.262");
    CHECK(ada_verdict(1, 1, ada_make(2, 1, 0)) == ADA_CURRENT, "2.1.0 is newer than 2.0.262");
    CHECK(ada_verdict(1, 1, 7u << 29 | ada_make(2, 0, 233)) == ADA_OLD, "the variant bits do not hide 2.0.233");
    CHECK(ada_verdict(1, 1, 7u << 29 | ada_make(2, 0, 279)) == ADA_CURRENT, "the variant bits do not hide 2.0.279");
    uint32_t nvidia = 581u << 22 | 57u << 14;
    CHECK(ada_verdict(0, 1, nvidia) == ADA_NOT_AMD, "an NVIDIA driver is not checked");
    CHECK(ada_verdict(0, 1, ada_make(1, 0, 0)) == ADA_NOT_AMD, "an old non-AMD number is not checked");

    char v[24];
    ada_text(v, sizeof v, ada_make(2, 0, 233));
    CHECK(!strcmp(v, "2.0.233"), "the version reads as telemetry writes it: %s", v);
    ada_text(v, sizeof v, ada_min());
    CHECK(!strcmp(v, "2.0.262"), "the minimum: %s", v);

    char state[256];
    int n = ada_state(state, sizeof state, "2.0.233");
    CHECK(n > 0 && n < (int)sizeof state, "the state fits: %d", n);
    CHECK(ada_told(state, "2.0.233"), "the state written records 2.0.233");
    CHECK(!ada_told(state, "2.0.23"), "2.0.23 is not 2.0.233");
    CHECK(!ada_told(state, "2.0.2331"), "2.0.2331 is not 2.0.233");
    CHECK(!ada_told(state, "2.0.250"), "another version shows the notice again");
    CHECK(ada_told("# x\r\nnoticed = 2.0.250\r\n", "2.0.250"), "a file with CRLF ends is read");
    CHECK(!ada_told("", "2.0.233") && !ada_told("noticed = \n", "2.0.233"), "an empty file records nothing");
    CHECK(!ada_told("# noticed = 2.0.233\n", "2.0.233"), "a comment is not a record");

    printf("amd_driver_age_check: %s\n", failed ? "FAILED" : "passed");
    return failed != 0;
}
