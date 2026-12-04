#include <stdio.h>
#include <string.h>
#include "../runtime/hle/area_name.h"

static int fails;

static void expect(const char *path, const char *want) {
    char name[96] = "";
    int got = area_name(path, name, sizeof name);
    if (want ? !got || strcmp(name, want) : got) {
        printf("FAIL: %s gave %s \"%s\", not %s\n", path, got ? "an area" : "no area", name, want ? want : "none");
        fails++;
    } else {
        printf("ok: %s: %s\n", path, want ? want : "no area");
    }
}

int main(void) {
    expect("Banc/HyruleField/HyruleField_Child_Static.bcett.byml.zs", "HyruleField_Child");
    expect("Banc/ZoraFountain/ZoraFountain_Adult_Static.bcett.byml", "ZoraFountain_Adult");
    expect("Banc/HyruleField/HyruleField_Child_Dynamic.bcett.byml.zs", NULL);
    expect("Banc/HyruleField/HyruleField_Child_Static.bcett.byml.zs.bak", NULL);
    expect("Model/HyruleField_Child_Static.bcett.byml.zs", NULL);
    expect("Banc/", NULL);
    char small[8];
    area_name("Banc/HyruleField/HyruleField_Child_Static.bcett.byml.zs", small, sizeof small);
    if (strlen(small) != sizeof small - 1) printf("FAIL: a short buffer is not cut: \"%s\"\n", small), fails++;
    else printf("ok: a short buffer is cut to \"%s\"\n", small);
    AreaWatch w = {0};
    struct { const char *read; int changed; const char *now; } steps[] = {
        {"HyruleField_Child", 0, ""}, {"HyruleField_Child", 1, "HyruleField_Child"},
        {"HyruleField_Child", 0, "HyruleField_Child"}, {"Market_Child", 0, "HyruleField_Child"},
        {"Market_Child", 1, "Market_Child"}, {"Hyrule\x01Field", 0, "Market_Child"}, {"", 0, "Market_Child"},
        {"HyruleField_Child", 0, "Market_Child"}, {"Market_Child", 0, "Market_Child"},
        {"HyruleField_Child", 0, "Market_Child"}, {"HyruleField_Child", 1, "HyruleField_Child"},
    };
    for (size_t i = 0; i < sizeof steps / sizeof *steps; i++) {
        int got = area_watch_step(&w, steps[i].read);
        if (got != steps[i].changed || strcmp(w.now, steps[i].now)) {
            printf("FAIL: watch step %zu (%s): changed %d now \"%s\", wanted %d \"%s\"\n", i, steps[i].read, got, w.now,
                   steps[i].changed, steps[i].now);
            fails++;
        }
    }
    printf("ok: the watch takes a new area on its second read in a row, ignores bad text and a one-read blip, and "
           "names a return to an area already visited\n");
    if (fails) return printf("area_name_check: %d checks failed\n", fails), 1;
    printf("area_name_check: all checks passed\n");
    return 0;
}
