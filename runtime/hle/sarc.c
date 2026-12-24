#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zstd.h>

#include "sarc.h"

static int sarc_head(const uint8_t *p, size_t n, uint16_t *head, uint16_t *count, uint32_t *data) {
    uint16_t bom;
    if (n < 0x14 || memcmp(p, "SARC", 4)) return 0;
    memcpy(head, p + 4, 2);
    memcpy(&bom, p + 6, 2);
    memcpy(data, p + 12, 4);
    if (bom != 0xfeff || (size_t)*head + 12 > n || memcmp(p + *head, "SFAT", 4)) return 0;
    memcpy(count, p + *head + 6, 2);
    size_t names = (size_t)*head + 12 + (size_t)*count * 16;
    return names + 8 <= n && !memcmp(p + names, "SFNT", 4);
}

int sarc_count(const uint8_t *p, size_t n) {
    uint32_t data;
    uint16_t head, count;
    return sarc_head(p, n, &head, &count, &data) ? count : -1;
}

int sarc_next(const uint8_t *p, size_t n, const char *name, unsigned *next, size_t *at, size_t *size) {
    uint32_t data;
    uint16_t head, count;
    if (!sarc_head(p, n, &head, &count, &data)) return -1;
    size_t names = (size_t)head + 12 + (size_t)count * 16 + 8;
    size_t len = name ? strlen(name) : 0;
    for (unsigned i = *next; i < count; i++) {
        uint32_t attr, lo, hi;
        const uint8_t *e = p + head + 12 + (size_t)i * 16;
        memcpy(&attr, e + 4, 4);
        memcpy(&lo, e + 8, 4);
        memcpy(&hi, e + 12, 4);
        if (name) {
            size_t s = names + (size_t)(attr & 0xffffff) * 4;
            if (!(attr >> 24) || s > n || n - s < len + 1 || memcmp(p + s, name, len + 1)) continue;
        }
        if (lo > hi || (size_t)data + hi > n) return -1;
        *at = (size_t)data + lo;
        *size = hi - lo;
        *next = i + 1;
        return 1;
    }
    *next = count;
    return 0;
}

int sarc_member(const uint8_t *p, size_t n, const char *name, size_t *at, size_t *size) {
    unsigned next = 0;
    return sarc_next(p, n, name, &next, at, size) == 1;
}

typedef struct {
    uint32_t lo, hi;
    unsigned entry;
} Range;

static int range_order(const void *a, const void *b) {
    const Range *x = a, *y = b;
    if (x->lo != y->lo) return x->lo < y->lo ? -1 : 1;
    if (x->hi != y->hi) return x->hi < y->hi ? -1 : 1;
    return x->entry < y->entry ? -1 : x->entry > y->entry;
}

uint8_t *sarc_rebuild(const uint8_t *p, size_t n, const uint8_t *const *with, const size_t *with_n, size_t *out_n) {
    enum { MAX_ALIGN = 0x2000 };
    uint32_t data;
    uint16_t head, count;
    if (!sarc_head(p, n, &head, &count, &data) || data > n || data < (size_t)head + 12 + (size_t)count * 16 + 8)
        return NULL;
    Range *r = malloc(((size_t)count + 1) * sizeof *r);
    uint64_t *at = malloc(((size_t)count + 1) * sizeof *at);
    uint8_t *out = NULL;
    if (!r || !at) goto fail;
    for (unsigned i = 0; i < count; i++) {
        const uint8_t *e = p + head + 12 + (size_t)i * 16;
        memcpy(&r[i].lo, e + 8, 4);
        memcpy(&r[i].hi, e + 12, 4);
        r[i].entry = i;
        if (r[i].lo > r[i].hi || (size_t)data + r[i].hi > n) goto fail;
        if (with[i] && with_n[i] > UINT32_MAX) goto fail;
    }
    qsort(r, count, sizeof *r, range_order);
    uint64_t pos = data, old_end = data;
    int kept = -1;
    for (unsigned k = 0; k < count; k++) {
        const Range *e = &r[k];
        int same = k && r[k - 1].lo == e->lo && r[k - 1].hi == e->hi;
        if (!with[e->entry] && kept >= 0 && r[kept].lo == e->lo && r[kept].hi == e->hi) {
            at[e->entry] = at[r[kept].entry];
            continue;
        }
        if (!same && data + (uint64_t)e->lo < old_end) goto fail;
        uint64_t start = data + (uint64_t)e->lo, align = start ? start & (~start + 1) : MAX_ALIGN;
        if (align > MAX_ALIGN) align = MAX_ALIGN;
        pos = (pos + align - 1) & ~(align - 1);
        at[e->entry] = pos - data;
        pos += with[e->entry] ? with_n[e->entry] : e->hi - e->lo;
        if (data + (uint64_t)e->hi > old_end) old_end = data + (uint64_t)e->hi;
        if (!with[e->entry]) kept = (int)k;
    }
    uint64_t total = pos + (n - old_end);
    if (total > UINT32_MAX) goto fail;
    if (!(out = calloc((size_t)total, 1))) goto fail;
    memcpy(out, p, data);
    for (unsigned i = 0; i < count; i++) {
        uint8_t *e = out + head + 12 + (size_t)i * 16;
        uint32_t lo, hi;
        memcpy(&lo, p + head + 12 + (size_t)i * 16 + 8, 4);
        memcpy(&hi, p + head + 12 + (size_t)i * 16 + 12, 4);
        size_t size = with[i] ? with_n[i] : hi - lo;
        memcpy(out + data + at[i], with[i] ? with[i] : p + data + lo, size);
        uint32_t nlo = (uint32_t)at[i], nhi = (uint32_t)(at[i] + size);
        memcpy(e + 8, &nlo, 4);
        memcpy(e + 12, &nhi, 4);
    }
    memcpy(out + pos, p + old_end, n - old_end);
    uint32_t t32 = (uint32_t)total;
    memcpy(out + 8, &t32, 4);
    *out_n = (size_t)total;
    free(r);
    free(at);
    return out;
fail:
    free(r);
    free(at);
    free(out);
    return NULL;
}

uint8_t *zsdic_unpack(const void *z, size_t zn, size_t max, size_t *n) {
    unsigned long long rn = ZSTD_getFrameContentSize(z, zn);
    if (rn == ZSTD_CONTENTSIZE_UNKNOWN || rn == ZSTD_CONTENTSIZE_ERROR || !rn || rn > max) return NULL;
    uint8_t *raw = malloc((size_t)rn);
    size_t got = raw ? ZSTD_decompress(raw, (size_t)rn, z, zn) : 0;
    if (!raw || ZSTD_isError(got) || got != rn) {
        free(raw);
        return NULL;
    }
    *n = (size_t)rn;
    return raw;
}

int zsdic_find(const uint8_t *dics, size_t n, unsigned id, size_t *at, size_t *size) {
    unsigned next = 0;
    if (!id) return 0;
    while (sarc_next(dics, n, NULL, &next, at, size) == 1)
        if (ZSTD_getDictID_fromDict(dics + *at, *size) == id) return 1;
    return 0;
}

int zs_archive_open(ZsArchive *a, const void *in, size_t n, const void *zsdic, size_t zsdic_n, size_t max) {
    unsigned id = ZSTD_getDictID_fromFrame(in, n);
    uint8_t *dics = NULL;
    ZSTD_DDict *dd = NULL;
    size_t dn = 0, dic_at = 0, dic_n = 0;
    int ok = 0;
    if (id && (!(dics = zsdic_unpack(zsdic, zsdic_n, max, &dn)) || !zsdic_find(dics, dn, id, &dic_at, &dic_n))) {
        snprintf(a->why, a->why_n, "no dictionary %u in Pack/ZsDic.pack.zs", id);
        goto done;
    }
    if (id && (!(dd = ZSTD_createDDict(dics + dic_at, dic_n)) || !(a->cd = ZSTD_createCDict(dics + dic_at, dic_n, 3)))) {
        snprintf(a->why, a->why_n, "dictionary %u of Pack/ZsDic.pack.zs cannot be loaded", id);
        goto done;
    }
    unsigned long long rn = ZSTD_getFrameContentSize(in, n);
    if (rn == ZSTD_CONTENTSIZE_UNKNOWN || rn == ZSTD_CONTENTSIZE_ERROR || !rn || rn > max) {
        snprintf(a->why, a->why_n, "%s is not a zstd frame with a size", a->noun);
        goto done;
    }
    a->n = (size_t)rn;
    if (!(a->raw = malloc(a->n))) {
        snprintf(a->why, a->why_n, "out of memory");
        goto done;
    }
    ZSTD_DCtx *dctx = ZSTD_createDCtx();
    size_t got = !dctx ? 0 : dd ? ZSTD_decompress_usingDDict(dctx, a->raw, a->n, in, n, dd)
                                : ZSTD_decompressDCtx(dctx, a->raw, a->n, in, n);
    ZSTD_freeDCtx(dctx);
    ok = !ZSTD_isError(got) && got == a->n;
    if (!ok) snprintf(a->why, a->why_n, "%s does not decompress", a->noun);
done:
    ZSTD_freeDDict(dd);
    free(dics);
    return ok;
}

void *zs_archive_pack(ZsArchive *a, size_t *out_n) {
    size_t cap = ZSTD_compressBound(a->n), zn = 0;
    void *z = NULL;
    ZSTD_CCtx *cctx = ZSTD_createCCtx();
    if (cctx && (z = malloc(cap)))
        zn = a->cd ? ZSTD_compress_usingCDict(cctx, z, cap, a->raw, a->n, a->cd)
                   : ZSTD_compressCCtx(cctx, z, cap, a->raw, a->n, 3);
    ZSTD_freeCCtx(cctx);
    if (z && zn && !ZSTD_isError(zn)) return *out_n = zn, z;
    snprintf(a->why, a->why_n, "%s cannot be compressed again", a->noun);
    free(z);
    return NULL;
}

void zs_archive_close(ZsArchive *a) {
    free(a->raw);
    ZSTD_freeCDict(a->cd);
}
