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
    if (fails) return printf("area_name_check: %d checks failed\n", fails), 1;
    printf("area_name_check: all checks passed\n");
    return 0;
}
