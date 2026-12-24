#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "quit_menu_text.h"
#include "quit_menu_core.h"
#include "sarc.h"

#define MAX_RAW (64u << 20)

static int add_labels(const uint8_t *sarc, size_t n, const char *member, const QmText *add, int nadd,
                      const uint8_t **with, size_t *with_n, int count, uint8_t **made) {
    unsigned next = 0;
    size_t at, size;
    *made = NULL;
    if (sarc_next(sarc, n, member, &next, &at, &size) != 1 || (int)next - 1 >= count) return -1;
    size_t out_n = 0;
    int r = qm_msbt_add(sarc + at, size, add, nadd, made, &out_n);
    if (r > 0) with[next - 1] = *made, with_n[next - 1] = out_n;
    return r;
}

int quit_menu_archive(uint8_t **sarc, size_t *n, char *why, size_t why_n) {
    static const struct { const char *member, *label; } from[3] = {
        {QUIT_MENU_MSG_QUIT, QUIT_MENU_LABEL_QUIT}, {QUIT_MENU_MSG_PAUSE, QUIT_MENU_LABEL_TITLE_SCREEN}, {QUIT_MENU_MSG_SAVE, QUIT_MENU_LABEL_CANCEL}};
    const uint8_t *text[3];
    size_t text_n[3], at, size;
    for (int i = 0; i < 3; i++)
        if (!sarc_member(*sarc, *n, from[i].member, &at, &size) ||
            !qm_msbt_find(*sarc + at, size, from[i].label, &text[i], &text_n[i]) || !text_n[i]) {
            snprintf(why, why_n, "%s has no %s", from[i].member, from[i].label);
            return -1;
        }
    const QmText window[] = {{"1010", text[1], text_n[1]}, {"1011", text[2], text_n[2]}, {"1012", text[0], text_n[0]}};
    int count = sarc_count(*sarc, *n), result = -1;
    if (count <= 0) {
        snprintf(why, why_n, "the message archive is no SARC");
        return -1;
    }
    const uint8_t **with = calloc((size_t)count, sizeof *with);
    size_t *with_n = calloc((size_t)count, sizeof *with_n);
    uint8_t *made = NULL;
    if (!with || !with_n) {
        snprintf(why, why_n, "out of memory");
        goto done;
    }
    int a = add_labels(*sarc, *n, QUIT_MENU_MSG_WINDOW, window, 3, with, with_n, count, &made);
    if (a < 0) {
        snprintf(why, why_n, "%s is not the message file this expects", QUIT_MENU_MSG_WINDOW);
        goto done;
    }
    if (a == 0) {
        result = 0;
        goto done;
    }
    size_t rn = 0;
    uint8_t *rebuilt = sarc_rebuild(*sarc, *n, with, with_n, &rn);
    if (!rebuilt) {
        snprintf(why, why_n, "the message archive cannot be laid out again");
        goto done;
    }
    free(*sarc);
    *sarc = rebuilt, *n = rn;
    result = a;
done:
    free(made);
    free(with);
    free(with_n);
    return result;
}

int quit_menu_build(const void *in, size_t n, const void *zsdic, size_t zsdic_n, void **out, size_t *out_n, char *why,
                    size_t why_n) {
    *out = NULL;
    ZsArchive a = {.noun = "the message archive", .why = why, .why_n = why_n};
    int result = zs_archive_open(&a, in, n, zsdic, zsdic_n, MAX_RAW) ? quit_menu_archive(&a.raw, &a.n, why, why_n) : -1;
    if (result > 0) {
        *out = zs_archive_pack(&a, out_n);
        result = *out ? 1 : -1;
    }
    zs_archive_close(&a);
    return result;
}
