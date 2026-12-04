#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gfx/carry_refuse.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void from_hex(const char *h, uint8_t out[32]) {
    for (int i = 0; i < 32; i++) sscanf(h + 2 * i, "%2hhx", &out[i]);
}

static void fill(uint8_t id[32], uint8_t v) { memset(id, v, 32); }

static void key_of(const uint8_t id[32], const uint8_t iid[32], uint8_t key[32]) {
    for (int i = 0; i < 32; i++) key[i] = (uint8_t)(id[i] * 31u + iid[i] * 7u + (unsigned)i);
}

#define STORE_MAX 64
typedef struct {
    uint8_t keys[STORE_MAX][32];
    int live[STORE_MAX];
    int n, dropped;
} Store;

static void store_put(Store *s, const uint8_t key[32]) { memcpy(s->keys[s->n], key, 32), s->live[s->n++] = 1; }

static int store_find(const Store *s, const uint8_t key[32]) {
    for (int i = 0; i < s->n; i++)
        if (s->live[i] && !memcmp(s->keys[i], key, 32)) return i;
    return -1;
}

static int present(void *ctx, const uint8_t key[32]) { return store_find(ctx, key) >= 0; }

static void drop(void *ctx, const uint8_t key[32], const uint8_t iid[32]) {
    Store *s = ctx;
    (void)iid;
    int i = store_find(s, key);
    if (i >= 0) s->live[i] = 0, s->dropped++;
}

int main(void) {
    uint8_t win[32], lin[32];
    from_hex("4cef6dbc9e28ce24849149cc60f14b5641c69c0f94542327d1a17c17881bafc8", win);
    from_hex("692216b88e11d8bc00c242a6f16af5d0c3b5581eb9bacbecf8dfba71b1f7633d", lin);
    CHECK(CARRY_REFUSED_N == 2, "%zu refused identities", (size_t)CARRY_REFUSED_N);
    CHECK(carry_refused(win, NULL) && carry_refused(lin, NULL), "the rc.5/rc.6 translators are not refused");

    uint8_t cur[32], good[32], other[32], extra[32];
    fill(cur, 0x11), fill(good, 0x22), fill(other, 0x33), fill(extra, 0x44);
    CHECK(!carry_refused(good, NULL) && !carry_refused(cur, NULL), "a good identity is refused");
    CHECK(carry_refused(extra, extra) && !carry_refused(extra, NULL), "the test identity is not taken");

    uint8_t ids[6][32], prev[8][32], bad[8][32];
    memcpy(ids[0], cur, 32), memcpy(ids[1], win, 32), memcpy(ids[2], good, 32), memcpy(ids[3], lin, 32);
    memcpy(ids[4], extra, 32), memcpy(ids[5], other, 32);
    int n_bad = -1, n_prev = carry_split((const uint8_t (*)[32])ids, 6, cur, extra, prev, bad, &n_bad);
    CHECK(n_prev == 2 && !memcmp(prev[0], good, 32) && !memcmp(prev[1], other, 32), "previous identities: %d", n_prev);
    CHECK(n_bad == 3 && !memcmp(bad[0], win, 32) && !memcmp(bad[1], lin, 32) && !memcmp(bad[2], extra, 32),
          "refused identities: %d", n_bad);
    n_prev = carry_split((const uint8_t (*)[32])ids, 6, cur, NULL, prev, bad, &n_bad);
    CHECK(n_prev == 3 && n_bad == 2, "without the test identity: %d previous, %d refused", n_prev, n_bad);

    uint8_t iids[5][32], key[32];
    Store s = {0};
    for (int i = 0; i < 5; i++) fill(iids[i], (uint8_t)(0x60 + i));
    for (int i = 0; i < 5; i++) key_of(good, iids[i], key), store_put(&s, key);
    for (int i = 0; i < 3; i++) key_of(win, iids[i], key), store_put(&s, key);
    key_of(cur, iids[4], key), store_put(&s, key);
    CarryRefuseOps o = {.ctx = &s, .key_of = key_of, .present = present, .drop = drop};
    size_t found = carry_refuse_scan(win, (const uint8_t (*)[32])iids, 5, &o);
    CHECK(found == 3 && s.dropped == 3, "the refused translator's entries: %zu found, %d dropped", found, s.dropped);
    for (int i = 0; i < 3; i++) {
        key_of(win, iids[i], key);
        CHECK(store_find(&s, key) < 0, "refused entry %d kept", i);
    }
    for (int i = 0; i < 5; i++) {
        key_of(good, iids[i], key);
        CHECK(store_find(&s, key) >= 0, "good entry %d dropped", i);
    }
    key_of(cur, iids[4], key);
    CHECK(store_find(&s, key) >= 0, "the current translator's entry was dropped");
    found = carry_refuse_scan(win, (const uint8_t (*)[32])iids, 5, &o);
    CHECK(found == 0 && s.dropped == 3, "a second scan found %zu", found);

    if (fails) return 1;
    printf("carry_refuse_check: ok (2 refused translators, the split of 6 identities, 3 entries dropped of 9)\n");
    return 0;
}
