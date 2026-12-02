#include <stdio.h>
#include <string.h>

#include "vk_cache_stamp.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    uint8_t cur[32], old[32], got[32];
    for (int i = 0; i < 32; i++) cur[i] = (uint8_t)(i * 7 + 1), old[i] = (uint8_t)(255 - i);

    char text[66];
    cache_stamp_format(cur, text);
    CHECK(strlen(text) == 65 && text[64] == '\n', "the stamp text is %zu bytes", strlen(text));
    CHECK(!memcmp(text, "01080f161d242b32", 16), "the stamp text starts %.16s", text);
    CHECK(cache_stamp_parse(text, 65, got) && !memcmp(got, cur, 32), "the stamp written is not read back");
    CHECK(cache_stamp_parse(text, 64, got), "a stamp without a line end refused");
    char crlf[67];
    for (int i = 0; i < 64; i++) crlf[i] = text[i] >= 'a' ? (char)(text[i] - 'a' + 'A') : text[i];
    crlf[64] = '\r', crlf[65] = '\n', crlf[66] = 0;
    CHECK(cache_stamp_parse(crlf, 66, got) && !memcmp(got, cur, 32), "upper case with CRLF refused");

    CHECK(!cache_stamp_parse(NULL, 0, got), "no file parsed as a stamp");
    CHECK(!cache_stamp_parse(text, 63, got), "a cut stamp (63 digits) parsed");
    CHECK(!cache_stamp_parse("", 0, got), "an empty file parsed");
    char bad[66];
    memcpy(bad, text, sizeof bad);
    bad[10] = 'g';
    CHECK(!cache_stamp_parse(bad, 65, got), "a stamp with a non-hex digit parsed");
    char tail[80];
    snprintf(tail, sizeof tail, "%.64s extra\n", text);
    CHECK(!cache_stamp_parse(tail, strlen(tail), got), "a stamp with text after the identity parsed");

    uint8_t st[32];
    CHECK(cache_stamp_state(NULL, 0, cur, st) == CACHE_STAMP_NONE, "no file is not 'none'");
    CHECK(cache_stamp_state(text, 65, cur, st) == CACHE_STAMP_MATCHES, "the current stamp is not 'matches'");
    char otext[66];
    cache_stamp_format(old, otext);
    CHECK(cache_stamp_state(otext, 65, cur, st) == CACHE_STAMP_DIFFERS && !memcmp(st, old, 32),
          "another translator's stamp is not 'differs' with its identity");

    CHECK(cache_stamp_action(CACHE_STAMP_MATCHES, 0, 0) == CACHE_STAMP_READ, "matches: not read");
    CHECK(cache_stamp_action(CACHE_STAMP_MATCHES, 1, 0) == CACHE_STAMP_READ, "matches, carried: not read");
    CHECK(cache_stamp_action(CACHE_STAMP_DIFFERS, 1, 0) == CACHE_STAMP_CARRY, "differs, carried: not kept for carry");
    CHECK(cache_stamp_action(CACHE_STAMP_DIFFERS, 0, 0) == CACHE_STAMP_MOVE, "differs, not carried: not moved");
    CHECK(cache_stamp_action(CACHE_STAMP_NONE, 0, 0) == CACHE_STAMP_READ_STAMP, "none: not read and stamped");
    CHECK(cache_stamp_action(CACHE_STAMP_NONE, 1, 0) == CACHE_STAMP_READ_STAMP, "none, carried: not read and stamped");
    CHECK(cache_stamp_action(CACHE_STAMP_DIFFERS, 1, 1) == CACHE_STAMP_DROP, "differs, carried, preparation: kept");
    CHECK(cache_stamp_action(CACHE_STAMP_DIFFERS, 0, 1) == CACHE_STAMP_DROP, "differs, preparation: not dropped");
    CHECK(cache_stamp_action(CACHE_STAMP_MATCHES, 1, 1) == CACHE_STAMP_READ, "matches, preparation: not read");
    CHECK(cache_stamp_action(CACHE_STAMP_NONE, 0, 1) == CACHE_STAMP_READ_STAMP, "none, preparation: not read and stamped");

    int stamp_is_old = 1, dropped = 0, moved = 0;
    for (int start = 0; start < 4; start++) {
        int carried = start < 2;
        int s = cache_stamp_state(stamp_is_old ? otext : text, 65, cur, st);
        int a = cache_stamp_action(s, carried, 0);
        if (a == CACHE_STAMP_DROP) dropped++;
        if (a == CACHE_STAMP_MOVE) moved++;
        if (a == CACHE_STAMP_MOVE || a == CACHE_STAMP_READ_STAMP) stamp_is_old = 0;
    }
    CHECK(dropped == 0 && moved == 1 && !stamp_is_old, "an update dropped %d times and moved %d times", dropped, moved);

    const uint64_t MiB = 1 << 20;
    CHECK(cache_carry_cap(600 * MiB) == 750 * MiB, "the cap of 600 MiB is %llu", (unsigned long long)cache_carry_cap(600 * MiB));
    CHECK(!cache_carry_over(750 * MiB, 600 * MiB) && cache_carry_over(750 * MiB + 1, 600 * MiB),
          "1.25x of 600 MiB is not the boundary");
    CHECK(!cache_carry_over(1, 0) && !cache_carry_over(UINT64_MAX / 2, 0), "no carried base, yet over");
    CHECK(cache_carry_over(UINT64_MAX, UINT64_MAX / 2), "a huge base overflows");
    CHECK(cache_carry_base(0, 0, 640 * MiB) == 640 * MiB, "a first carry does not take the files' size as its base");
    CHECK(cache_carry_base(1, 600 * MiB, 740 * MiB) == 600 * MiB, "a second carry took a new base");
    CHECK(cache_carry_base(1, 0, 70 * MiB) == 70 * MiB, "a note of 0 bytes kept as the base");
    CHECK(cache_carry_prune(CACHE_STAMP_READ, 1, 751 * MiB, 600 * MiB) == CACHE_STAMP_PRUNE, "over the cap: not pruned");
    CHECK(cache_carry_prune(CACHE_STAMP_READ, 1, 750 * MiB, 600 * MiB) == CACHE_STAMP_READ, "at the cap: pruned");
    CHECK(cache_carry_prune(CACHE_STAMP_READ, 0, 900 * MiB, 600 * MiB) == CACHE_STAMP_READ, "no note: pruned");
    CHECK(cache_carry_prune(CACHE_STAMP_CARRY, 1, 900 * MiB, 600 * MiB) == CACHE_STAMP_CARRY, "carried shaders: pruned");
    CHECK(cache_carry_prune(CACHE_STAMP_MOVE, 1, 900 * MiB, 600 * MiB) == CACHE_STAMP_MOVE, "a move: pruned");
    CHECK(cache_carry_prune(CACHE_STAMP_DROP, 1, 900 * MiB, 600 * MiB) == CACHE_STAMP_DROP, "a preparation: not dropped");

    char note[96];
    size_t nl = cache_carry_format(old, 681574400, 0, note);
    uint64_t nb = 0;
    int clean = -1;
    CHECK(nl == 77 && note[64] == ' ' && !strcmp(note + 65, "681574400 0\n"), "the note: %s", note);
    CHECK(cache_carry_parse(note, nl, got, &nb, &clean) && !memcmp(got, old, 32) && nb == 681574400 && clean == 0,
          "the note read back");
    CHECK(cache_carry_parse(note, nl - 1, got, &nb, &clean) && nb == 681574400, "a note without a line end refused");
    nl = cache_carry_format(old, 681574400, 1, note);
    CHECK(cache_carry_parse(note, nl, got, &nb, &clean) && clean == 1, "a clean play file not read back");
    char two[96];
    snprintf(two, sizeof two, "%.64s 681574400\n", note);
    CHECK(cache_carry_parse(two, strlen(two), got, &nb, &clean) && nb == 681574400 && clean == 0,
          "a note of two fields refused, or its play file taken for clean");
    CHECK(!cache_carry_parse(NULL, 0, got, &nb, &clean) && nb == 0 && clean == 0, "no note parsed");
    CHECK(!cache_carry_parse(note, 65, got, &nb, &clean), "a note without its size parsed");
    CHECK(!cache_carry_parse(text, 65, got, &nb, &clean), "a stamp parsed as a note");
    char badn[96];
    snprintf(badn, sizeof badn, "%.64s 12x\n", note);
    CHECK(!cache_carry_parse(badn, strlen(badn), got, &nb, &clean), "a size with a letter parsed");
    snprintf(badn, sizeof badn, "%.64s 99999999999999999999\n", note);
    CHECK(!cache_carry_parse(badn, strlen(badn), got, &nb, &clean), "a size of 20 digits parsed");
    snprintf(badn, sizeof badn, "%.64s 12 2\n", note);
    CHECK(!cache_carry_parse(badn, strlen(badn), got, &nb, &clean), "a play flag of 2 parsed");
    CHECK(cache_carry_keeps_play(1, 5 << 20) && !cache_carry_keeps_play(0, 5 << 20) && !cache_carry_keeps_play(1, 0) &&
          !cache_carry_keeps_play(1, -1), "which prunes keep the play file");

    uint64_t files = 600 * MiB, nbase = 0;
    int nhad = 0, prunes = 0, starts = 0;
    for (int update = 0; update < 6; update++) {
        int a = cache_carry_prune(cache_stamp_action(CACHE_STAMP_DIFFERS, 0, 0), nhad, files, nbase);
        CHECK(a == CACHE_STAMP_MOVE, "update %d: %d", update, a);
        nbase = cache_carry_base(nhad, nbase, files), nhad = 1;
        for (int run = 0; run < 3; run++, starts++) {
            a = cache_carry_prune(cache_stamp_action(CACHE_STAMP_MATCHES, 0, 0), nhad, files, nbase);
            if (a == CACHE_STAMP_PRUNE) prunes++, files = 0, nhad = 0, nbase = 0;
            files += 40 * MiB;
            if (!nhad && files >= 600 * MiB) files = 600 * MiB;
        }
        CHECK(files <= 2 * 600 * MiB, "update %d: the files hold %llu MiB", update, (unsigned long long)(files / MiB));
    }
    CHECK(prunes >= 1 && files <= 750 * MiB + 3 * 40 * MiB, "%d prunes over %d starts, %llu MiB at the end", prunes,
          starts, (unsigned long long)(files / MiB));

    char out[64];
    cache_stamp_sibling("/g/pipeline-cache.bin", ".id", out, sizeof out);
    CHECK(!strcmp(out, "/g/pipeline-cache.id"), "stamp path %s", out);
    cache_stamp_sibling("/g/pipeline-cache.bin", "-play.bin", out, sizeof out);
    CHECK(!strcmp(out, "/g/pipeline-cache-play.bin"), "play path %s", out);
    cache_stamp_sibling("/g/my-cache", ".id", out, sizeof out);
    CHECK(!strcmp(out, "/g/my-cache.id"), "a path without .bin: %s", out);
    cache_stamp_sibling(".bin", ".id", out, sizeof out);
    CHECK(!strcmp(out, ".bin.id"), "a path that is only .bin: %s", out);
    cache_stamp_sibling("/g/pipeline-cache.bin", "-play.bin", out, 12);
    CHECK(strlen(out) == 11 && !strncmp(out, "/g/pipeline", 11), "cut to 12 bytes: %s", out);

    CHECK(cache_base_at_exit(0, -1), "no file in play: not written at exit");
    CHECK(cache_base_at_exit(0, 0), "an empty file in play: not written at exit");
    CHECK(!cache_base_at_exit(0, (int64_t)650 << 20), "a file there: written at exit too");
    CHECK(!cache_base_at_exit(1, -1), "a preparation without the file: due at exit too");

    CHECK(cache_save_writes_base(0, 0, 0, 0), "no play cache: an autosave does not write it");
    CHECK(!cache_save_writes_base(1, 0, 0, 0) && !cache_save_writes_base(1, 0, 0, 1), "read at the start: written in play");
    CHECK(cache_save_writes_base(1, 1, 0, 0), "a fold: its autosave does not write it");
    CHECK(!cache_save_writes_base(1, 0, 1, 0), "started without it: an autosave writes it");
    CHECK(cache_save_writes_base(1, 0, 1, 1), "started without it: the save at exit does not write it");

    int64_t base = -1;
    int due = cache_base_at_exit(0, base), wrote = 0;
    CHECK(due, "the deleting start: not due");
    due = cache_base_at_exit(0, base);
    if (cache_save_writes_base(1, 0, due, 0)) wrote++;
    if (cache_save_writes_base(1, 0, due, 1)) wrote++, base = (int64_t)30 << 20;
    CHECK(due && wrote == 1 && base > 0, "the start after a crash: due %d, written %d times", due, wrote);
    due = cache_base_at_exit(0, base);
    CHECK(!due && !cache_save_writes_base(1, 0, due, 1), "the start after the file was written: due again");

    CHECK(!strcmp(cache_stamp_state_name(CACHE_STAMP_MATCHES), "matches") &&
          !strcmp(cache_stamp_state_name(CACHE_STAMP_DIFFERS), "differs") &&
          !strcmp(cache_stamp_state_name(CACHE_STAMP_NONE), "none"), "state names");
    CHECK(strstr(cache_stamp_action_name(CACHE_STAMP_DROP), "deleted") != NULL, "the drop's words");
    CHECK(strstr(cache_stamp_action_name(CACHE_STAMP_MOVE), "carried") != NULL, "the move's words");
    CHECK(strstr(cache_stamp_action_name(CACHE_STAMP_PRUNE), "deleted") != NULL, "the prune's words");

    printf("cache_stamp_check: %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
