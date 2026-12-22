// Contains code Copyright (c) 2026 Peiikai (MIT; see THIRD_PARTY_NOTICES.md).
#include "astc_unquant.h"
#include "tex.h"

#include <string.h>

static const uint8_t q_bits[21]   = {1, 0, 2, 0, 1, 3, 1, 2, 4, 2, 3, 5, 3, 4, 6, 4, 5, 7, 5, 6, 8};
static const uint8_t q_trits[21]  = {0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0};
static const uint8_t q_quints[21] = {0, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0};
enum { QUANT_6 = 4, QUANT_256 = 20 };

typedef struct { uint64_t lo, hi; } Bits128;

static inline uint64_t load64(const uint8_t *p) {
    uint64_t v = 0;
    for (int i = 7; i >= 0; i--) v = v << 8 | p[i];
    return v;
}

static inline uint32_t rbits(const Bits128 *b, int pos, int n) {
    if (n == 0 || pos >= 128) return 0;
    uint64_t v;
    if (pos >= 64) v = b->hi >> (pos - 64);
    else if (pos == 0) v = b->lo;
    else v = b->lo >> pos | b->hi << (64 - pos);
    return (uint32_t)(v & ((1ull << n) - 1));
}

static inline uint64_t bitrev64(uint64_t v) {
    v = (v >> 1 & 0x5555555555555555ull) | (v & 0x5555555555555555ull) << 1;
    v = (v >> 2 & 0x3333333333333333ull) | (v & 0x3333333333333333ull) << 2;
    v = (v >> 4 & 0x0F0F0F0F0F0F0F0Full) | (v & 0x0F0F0F0F0F0F0F0Full) << 4;
    v = (v >> 8 & 0x00FF00FF00FF00FFull) | (v & 0x00FF00FF00FF00FFull) << 8;
    v = (v >> 16 & 0x0000FFFF0000FFFFull) | (v & 0x0000FFFF0000FFFFull) << 16;
    return v >> 32 | v << 32;
}

static int ise_bitcount(int count, int q) {
    int n = count * q_bits[q];
    if (q_trits[q]) n += (8 * count + 4) / 5;
    if (q_quints[q]) n += (7 * count + 2) / 3;
    return n;
}

static void trits_of(uint32_t T, int t[5]) {
    uint32_t C;
    if ((T >> 2 & 7) == 7) {
        C = (T >> 5 & 7) << 2 | (T & 3);
        t[4] = t[3] = 2;
    } else {
        C = T & 0x1F;
        if ((T >> 5 & 3) == 3) { t[4] = 2; t[3] = T >> 7 & 1; }
        else { t[4] = T >> 7 & 1; t[3] = T >> 5 & 3; }
    }
    if ((C & 3) == 3) {
        t[2] = 2; t[1] = C >> 4 & 1;
        t[0] = (C >> 3 & 1) << 1 | ((C >> 2 & 1) & ~(C >> 3) & 1);
    } else if ((C >> 2 & 3) == 3) {
        t[2] = 2; t[1] = 2; t[0] = C & 3;
    } else {
        t[2] = C >> 4 & 1; t[1] = C >> 2 & 3;
        t[0] = (C >> 1 & 1) << 1 | ((C & 1) & ~(C >> 1) & 1);
    }
}

static void quints_of(uint32_t Q, int q[3]) {
    if ((Q >> 1 & 3) == 3 && (Q >> 5 & 3) == 0) {
        uint32_t q0 = Q & 1;
        q[2] = (int)(q0 << 2 | ((Q >> 4 & 1) & ~q0 & 1) << 1 | ((Q >> 3 & 1) & ~q0 & 1));
        q[1] = q[0] = 4;
        return;
    }
    uint32_t C;
    if ((Q >> 1 & 3) == 3) { q[2] = 4; C = (Q >> 3 & 3) << 3 | (~(Q >> 5) & 3) << 1 | (Q & 1); }
    else { q[2] = Q >> 5 & 3; C = Q & 0x1F; }
    if ((C & 7) == 5) { q[1] = 4; q[0] = C >> 3 & 3; }
    else { q[1] = C >> 3 & 3; q[0] = C & 7; }
}

static void ise_decode(const Bits128 *b, int pos, int count, int q, uint8_t *out) {
    int nb = q_bits[q];
    if (q_trits[q]) {
        static const uint8_t tb[5] = {2, 2, 1, 2, 1}, ts[5] = {0, 2, 4, 5, 7};
        for (int i = 0; i < count; i += 5) {
            uint32_t m[5], T = 0;
            int k = 0, t[5];
            for (; k < 5 && i + k < count; k++) {
                m[k] = rbits(b, pos, nb); pos += nb;
                T |= rbits(b, pos, tb[k]) << ts[k]; pos += tb[k];
            }
            trits_of(T, t);
            for (int j = 0; j < k; j++) out[i + j] = (uint8_t)((uint32_t)t[j] << nb | m[j]);
        }
    } else if (q_quints[q]) {
        static const uint8_t qb[3] = {3, 2, 2}, qs[3] = {0, 3, 5};
        for (int i = 0; i < count; i += 3) {
            uint32_t m[3], Q = 0;
            int k = 0, v[3];
            for (; k < 3 && i + k < count; k++) {
                m[k] = rbits(b, pos, nb); pos += nb;
                Q |= rbits(b, pos, qb[k]) << qs[k]; pos += qb[k];
            }
            quints_of(Q, v);
            for (int j = 0; j < k; j++) out[i + j] = (uint8_t)((uint32_t)v[j] << nb | m[j]);
        }
    } else {
        for (int i = 0; i < count; i++, pos += nb) out[i] = (uint8_t)rbits(b, pos, nb);
    }
}

typedef struct { int wx, wy, dual, quant, wbits; } BlockMode;

static bool block_mode_2d(uint32_t m, uint32_t bw, uint32_t bh, BlockMode *bm) {
    uint32_t r = m >> 4 & 1, h = m >> 9 & 1, d = m >> 10 & 1, a = m >> 5 & 3;
    int wx, wy;
    if (m & 3) {
        r |= (m & 3) << 1;
        uint32_t b = m >> 7 & 3;
        switch (m >> 2 & 3) {
        case 0: wx = b + 4; wy = a + 2; break;
        case 1: wx = b + 8; wy = a + 2; break;
        case 2: wx = a + 2; wy = b + 8; break;
        default:
            b &= 1;
            if (m & 0x100) { wx = b + 2; wy = a + 2; }
            else { wx = a + 2; wy = b + 6; }
            break;
        }
    } else {
        r |= (m >> 2 & 3) << 1;
        if ((m >> 2 & 3) == 0) return false;
        uint32_t b = m >> 9 & 3;
        switch (m >> 7 & 3) {
        case 0: wx = 12; wy = a + 2; break;
        case 1: wx = a + 2; wy = 12; break;
        case 2: wx = a + 6; wy = b + 6; d = 0; h = 0; break;
        default:
            if (a == 0) { wx = 6; wy = 10; }
            else if (a == 1) { wx = 10; wy = 6; }
            else return false;
            break;
        }
    }
    int count = wx * wy * (int)(d + 1);
    bm->wx = wx; bm->wy = wy; bm->dual = (int)d;
    bm->quant = (int)(r - 2 + 6 * h);
    bm->wbits = ise_bitcount(count, bm->quant);
    return count <= 64 && bm->wbits >= 24 && bm->wbits <= 96 && wx <= (int)bw && wy <= (int)bh;
}

static uint32_t hash52(uint32_t p) {
    p ^= p >> 15; p -= p << 17; p += p << 7; p += p << 4;
    p ^= p >> 5;  p += p << 16; p ^= p >> 7; p ^= p >> 3;
    p ^= p << 6;  p ^= p >> 17;
    return p;
}

typedef struct { int s[8]; uint32_t r[4]; int count; } PartSel;

static void part_init(PartSel *ps, int seed, int count) {
    seed += (count - 1) * 1024;
    uint32_t rnum = hash52((uint32_t)seed);
    int s[8];
    for (int i = 0; i < 8; i++) { int v = (int)(rnum >> (4 * i) & 0xF); s[i] = v * v; }
    int sh1, sh2;
    if (seed & 1) { sh1 = seed & 2 ? 4 : 5; sh2 = count == 3 ? 6 : 5; }
    else { sh1 = count == 3 ? 6 : 5; sh2 = seed & 2 ? 4 : 5; }
    for (int i = 0; i < 8; i++) ps->s[i] = s[i] >> (i & 1 ? sh2 : sh1);
    ps->r[0] = rnum >> 14; ps->r[1] = rnum >> 10; ps->r[2] = rnum >> 6; ps->r[3] = rnum >> 2;
    ps->count = count;
}

static inline int part_of(const PartSel *ps, int x, int y) {
    int a = (int)((uint32_t)(ps->s[0] * x + ps->s[1] * y) + ps->r[0]) & 0x3F;
    int b = (int)((uint32_t)(ps->s[2] * x + ps->s[3] * y) + ps->r[1]) & 0x3F;
    int c = ps->count >= 3 ? (int)((uint32_t)(ps->s[4] * x + ps->s[5] * y) + ps->r[2]) & 0x3F : 0;
    int d = ps->count >= 4 ? (int)((uint32_t)(ps->s[6] * x + ps->s[7] * y) + ps->r[3]) & 0x3F : 0;
    if (a >= b && a >= c && a >= d) return 0;
    if (b >= c && b >= d) return 1;
    if (c >= d) return 2;
    return 3;
}

static inline int clamp255(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }

static bool unpack_endpoints(int cem, const uint8_t *v, int e0[4], int e1[4]) {
    switch (cem) {
    case 0:
        e0[0] = e0[1] = e0[2] = v[0]; e1[0] = e1[1] = e1[2] = v[1];
        e0[3] = e1[3] = 255;
        return true;
    case 1: {
        int l0 = v[0] >> 2 | (v[1] & 0xC0);
        int l1 = l0 + (v[1] & 0x3F);
        if (l1 > 255) l1 = 255;
        e0[0] = e0[1] = e0[2] = l0; e1[0] = e1[1] = e1[2] = l1;
        e0[3] = e1[3] = 255;
        return true;
    }
    case 4:
        e0[0] = e0[1] = e0[2] = v[0]; e1[0] = e1[1] = e1[2] = v[1];
        e0[3] = v[2]; e1[3] = v[3];
        return true;
    case 5: {
        int l0 = v[0], l1 = v[1], a0 = v[2], a1 = v[3];
        l0 |= (l1 & 0x80) << 1; a0 |= (a1 & 0x80) << 1;
        l1 &= 0x7F; a1 &= 0x7F;
        if (l1 & 0x40) l1 -= 0x80;
        if (a1 & 0x40) a1 -= 0x80;
        l0 >>= 1; a0 >>= 1; l1 >>= 1; a1 >>= 1;
        l1 = clamp255(l1 + l0); a1 = clamp255(a1 + a0);
        e0[0] = e0[1] = e0[2] = l0; e1[0] = e1[1] = e1[2] = l1;
        e0[3] = a0; e1[3] = a1;
        return true;
    }
    case 6:
    case 10: {
        int s = v[3];
        for (int c = 0; c < 3; c++) { e1[c] = v[c]; e0[c] = v[c] * s >> 8; }
        if (cem == 6) e0[3] = e1[3] = 255;
        else { e0[3] = v[4]; e1[3] = v[5]; }
        return true;
    }
    case 8:
    case 12: {
        int a[4] = {v[0], v[2], v[4], cem == 12 ? v[6] : 0};
        int b[4] = {v[1], v[3], v[5], cem == 12 ? v[7] : 0};
        if (a[0] + a[1] + a[2] > b[0] + b[1] + b[2]) {
            for (int c = 0; c < 4; c++) { e0[c] = b[c]; e1[c] = a[c]; }
            e0[0] = (e0[0] + e0[2]) >> 1; e0[1] = (e0[1] + e0[2]) >> 1;
            e1[0] = (e1[0] + e1[2]) >> 1; e1[1] = (e1[1] + e1[2]) >> 1;
        } else {
            for (int c = 0; c < 4; c++) { e0[c] = a[c]; e1[c] = b[c]; }
        }
        if (cem == 8) e0[3] = e1[3] = 255;
        return true;
    }
    case 9:
    case 13: {
        int n = cem == 13 ? 4 : 3;
        int a[4] = {0, 0, 0, 0}, b[4] = {0, 0, 0, 0};
        for (int c = 0; c < n; c++) {
            int base = v[2 * c], delta = v[2 * c + 1];
            a[c] = base >> 1 | (delta & 0x80);
            b[c] = delta >> 1 & 0x3F;
            if (b[c] & 0x20) b[c] -= 0x40;
        }
        int sum = b[0] + b[1] + b[2];
        for (int c = 0; c < 4; c++) b[c] += a[c];
        if (sum < 0) {
            for (int c = 0; c < 4; c++) { e0[c] = b[c]; e1[c] = a[c]; }
            e0[0] = (e0[0] + e0[2]) >> 1; e0[1] = (e0[1] + e0[2]) >> 1;
            e1[0] = (e1[0] + e1[2]) >> 1; e1[1] = (e1[1] + e1[2]) >> 1;
        } else {
            for (int c = 0; c < 4; c++) { e0[c] = a[c]; e1[c] = b[c]; }
        }
        for (int c = 0; c < 4; c++) { e0[c] = clamp255(e0[c]); e1[c] = clamp255(e1[c]); }
        if (cem == 9) e0[3] = e1[3] = 255;
        return true;
    }
    default:
        return false;
    }
}

static void fill_error(uint8_t *out, int texels) {
    for (int i = 0; i < texels; i++) {
        out[4 * i + 0] = 0xFF; out[4 * i + 1] = 0x00; out[4 * i + 2] = 0xFF; out[4 * i + 3] = 0xFF;
    }
}

bool astc_decode_block(const uint8_t block[16], uint32_t bw, uint32_t bh, bool srgb, uint8_t *out) {
    if (bw < 4 || bh < 4 || bw > 12 || bh > 12) return false;
    int texels = (int)(bw * bh);
    Bits128 b = {load64(block), load64(block + 8)};
    uint32_t mode = (uint32_t)(b.lo & 0x7FF);

    if ((mode & 0x1FF) == 0x1FC) {
        if (mode & 0x200) goto error;
        if ((b.lo >> 10 & 3) != 3) goto error;
        uint32_t s0 = rbits(&b, 12, 13), s1 = rbits(&b, 25, 13);
        uint32_t t0 = rbits(&b, 38, 13), t1 = rbits(&b, 51, 13);
        bool all_ones = s0 == 0x1FFF && s1 == 0x1FFF && t0 == 0x1FFF && t1 == 0x1FFF;
        if ((s0 >= s1 || t0 >= t1) && !all_ones) goto error;
        uint8_t c[4] = {block[9], block[11], block[13], block[15]};
        for (int i = 0; i < texels; i++) memcpy(out + 4 * i, c, 4);
        return true;
    }

    BlockMode bm;
    if (!block_mode_2d(mode, bw, bh, &bm)) goto error;
    int pcount = (int)(b.lo >> 11 & 3) + 1;
    int wcount = bm.wx * bm.wy;

    uint8_t raw[64];
    Bits128 rev = {bitrev64(b.hi), bitrev64(b.lo)};
    ise_decode(&rev, 0, wcount << bm.dual, bm.quant, raw);
    if (bm.dual && pcount == 4) goto error;

    const uint8_t *wt = wunq_data + wunq_off[bm.quant];
    uint8_t grid[2][80];
    memset(grid, 0, sizeof grid);
    if (bm.dual) {
        for (int i = 0; i < wcount; i++) { grid[0][i] = wt[raw[2 * i]]; grid[1][i] = wt[raw[2 * i + 1]]; }
    } else {
        for (int i = 0; i < wcount; i++) grid[0][i] = wt[raw[i]];
    }

    int cem[4];
    int below = 128 - bm.wbits, high = 0;
    if (pcount == 1) {
        cem[0] = (int)(b.lo >> 13 & 0xF);
    } else {
        high = 3 * pcount - 4;
        below -= high;
        uint32_t enc = (uint32_t)(b.lo >> 23 & 0x3F) | rbits(&b, below, high) << 6;
        uint32_t base = enc & 3;
        if (base == 0) {
            for (int i = 0; i < pcount; i++) cem[i] = (int)(enc >> 2 & 0xF);
            below += high;
            high = 0;
        } else {
            base--;
            for (int i = 0; i < pcount; i++) cem[i] = (int)(((enc >> (2 + i) & 1) + base) << 2);
            for (int i = 0; i < pcount; i++) cem[i] |= (int)(enc >> (2 + pcount + 2 * i) & 3);
        }
    }
    int ccount = 0;
    for (int i = 0; i < pcount; i++) ccount += ((cem[i] >> 2) + 1) * 2;
    if (ccount > 18) goto error;
    int cbits = (pcount == 1 ? 111 : 99) - bm.wbits - high - (bm.dual ? 2 : 0);
    if (cbits < 0) cbits = 0;
    int cq = -1;
    for (int q = 20; q >= 0; q--) {
        if (ise_bitcount(ccount, q) <= cbits) { cq = q; break; }
    }
    if (cq < QUANT_6) goto error;
    uint8_t cv[18];
    ise_decode(&b, pcount == 1 ? 17 : 29, ccount, cq, cv);
    if (cq != QUANT_256) {
        const uint8_t *ct = cunq_data + cunq_off[cq - QUANT_6];
        for (int i = 0; i < ccount; i++) cv[i] = ct[cv[i]];
    }
    int ccs = bm.dual ? (int)rbits(&b, below - 2, 2) : -1;

    int ep[4][2][4];
    for (int p = 0, k = 0; p < pcount; p++) {
        int *e0 = ep[p][0], *e1 = ep[p][1];
        if (!unpack_endpoints(cem[p], cv + k, e0, e1)) {
            static const int magenta[4] = {0xFF, 0x00, 0xFF, 0xFF};
            memcpy(e0, magenta, sizeof magenta);
            memcpy(e1, magenta, sizeof magenta);
        }
        k += ((cem[p] >> 2) + 1) * 2;
        for (int c = 0; c < 4; c++) {
            e0[c] = srgb ? e0[c] << 8 | 0x80 : e0[c] * 257;
            e1[c] = srgb ? e1[c] << 8 | 0x80 : e1[c] * 257;
        }
    }

    int xi[12], xf[12], yi[12], yf[12];
    for (uint32_t x = 0; x < bw; x++) {
        int v = (int)(((1024 + bw / 2) / (bw - 1)) * x * (uint32_t)(bm.wx - 1) + 32) >> 6;
        xi[x] = v >> 4; xf[x] = v & 0xF;
    }
    for (uint32_t y = 0; y < bh; y++) {
        int v = (int)(((1024 + bh / 2) / (bh - 1)) * y * (uint32_t)(bm.wy - 1) + 32) >> 6;
        yi[y] = (v >> 4) * bm.wx; yf[y] = v & 0xF;
    }

    PartSel ps = {0};
    if (pcount > 1) part_init(&ps, (int)(b.lo >> 13 & 0x3FF), pcount);
    int small = texels < 32;

    uint8_t *o = out;
    for (uint32_t y = 0; y < bh; y++) {
        for (uint32_t x = 0; x < bw; x++, o += 4) {
            int fs = xf[x], ft = yf[y];
            int w11 = (fs * ft + 8) >> 4, w10 = fs - w11, w01 = ft - w11, w00 = 16 - fs - ft + w11;
            int i0 = yi[y] + xi[x];
            int w[2];
            for (int pl = 0; pl <= bm.dual; pl++) {
                const uint8_t *g = grid[pl];
                w[pl] = (g[i0] * w00 + g[i0 + 1] * w10 + g[i0 + bm.wx] * w01 + g[i0 + bm.wx + 1] * w11 + 8) >> 4;
            }
            int p = pcount > 1 ? part_of(&ps, small ? (int)x << 1 : (int)x, small ? (int)y << 1 : (int)y) : 0;
            const int *e0 = ep[p][0], *e1 = ep[p][1];
            for (int c = 0; c < 4; c++) {
                int wc = c == ccs ? w[1] : w[0];
                o[c] = (uint8_t)((e0[c] * (64 - wc) + e1[c] * wc + 32) >> 14);
            }
        }
    }
    return true;

error:
    fill_error(out, texels);
    return false;
}

static inline bool cem_alpha(uint32_t m) { return m == 4 || m == 5 || m == 10 || m == 12 || m == 13; }

static inline bool block_opaque(const uint8_t block[16], uint32_t bw, uint32_t bh, bool srgb, uint32_t *decoded) {
    Bits128 b = {load64(block), load64(block + 8)};
    uint32_t mode = (uint32_t)(b.lo & 0x7FF);
    if ((mode & 0x1FF) == 0x1FC) {
        if (mode & 0x200 || (b.lo >> 10 & 3) != 3) return true;
        uint32_t s0 = rbits(&b, 12, 13), s1 = rbits(&b, 25, 13);
        uint32_t t0 = rbits(&b, 38, 13), t1 = rbits(&b, 51, 13);
        bool all_ones = s0 == 0x1FFF && s1 == 0x1FFF && t0 == 0x1FFF && t1 == 0x1FFF;
        if ((s0 >= s1 || t0 >= t1) && !all_ones) return true;
        return block[15] == 0xFF;
    }
    int pcount = (int)(b.lo >> 11 & 3) + 1;
    uint32_t enc = (uint32_t)(b.lo >> 23 & 0x3F);
    if (pcount == 1 || (enc & 3) == 0) {
        if (!cem_alpha(pcount == 1 ? (uint32_t)(b.lo >> 13 & 0xF) : enc >> 2 & 0xF)) return true;
    } else {
        BlockMode bm;
        if (!block_mode_2d(mode, bw, bh, &bm) || (bm.dual && pcount == 4)) return true;
        int high = 3 * pcount - 4;
        enc |= rbits(&b, 128 - bm.wbits - high, high) << 6;
        uint32_t base = (enc & 3) - 1;
        bool alpha = false;
        for (int i = 0; i < pcount; i++)
            alpha |= cem_alpha(((enc >> (2 + i) & 1) + base) << 2 | (enc >> (2 + pcount + 2 * i) & 3));
        if (!alpha) return true;
    }
    (*decoded)++;
    uint8_t rgba[12 * 12 * 4];
    astc_decode_block(block, bw, bh, srgb, rgba);
    for (uint32_t i = 0; i < bw * bh; i++)
        if (rgba[4 * i + 3] != 0xFF) return false;
    return true;
}

bool astc_block_opaque(const uint8_t block[16], uint32_t bw, uint32_t bh, bool srgb, uint32_t *decoded) {
    if (bw < 4 || bh < 4 || bw > 12 || bh > 12) return false;
    return block_opaque(block, bw, bh, srgb, decoded);
}

#define OPAQUE_RUN 256

#define CEM_ALPHA_MASK (1u << 4 | 1u << 5 | 1u << 10 | 1u << 12 | 1u << 13)
static inline bool quick_opaque(const uint8_t *block) {
    uint32_t w;
    memcpy(&w, block, 4);
    if ((w & 0x1FF) == 0x1FC) return false;
    uint32_t cem;
    if (!(w >> 11 & 3)) cem = w >> 13 & 0xF;
    else if (!(w >> 23 & 3)) cem = w >> 25 & 0xF;
    else return false;
    return !(CEM_ALPHA_MASK >> cem & 1);
}

uint64_t astc_blocks_opaque(const uint8_t *blocks, uint64_t n, uint32_t bw, uint32_t bh, bool srgb, uint32_t max_decoded,
                            uint32_t *decoded, uint8_t *dst) {
    uint64_t bad = n;
    bool ok = bw >= 4 && bh >= 4 && bw <= 12 && bh <= 12;
    if (!ok) bad = 0;
    for (uint64_t i = 0; i < n; i += OPAQUE_RUN) {
        uint64_t m = n - i < OPAQUE_RUN ? n - i : OPAQUE_RUN;
        for (uint64_t k = 0; ok && k < m; k++) {
            const uint8_t *b = blocks + 16 * (i + k);
            if (!quick_opaque(b) && (!block_opaque(b, bw, bh, srgb, decoded) || *decoded > max_decoded))
                ok = false, bad = i + k;
        }
        if (dst) memcpy(dst + 16 * i, blocks + 16 * i, 16 * m);
        else if (!ok) break;
    }
    return bad;
}

void astc_decode_ldr(const uint8_t *blocks, uint32_t width, uint32_t height, uint32_t bw, uint32_t bh,
                     bool srgb, uint8_t *rgba_out) {
    if (bw < 4 || bh < 4 || bw > 12 || bh > 12) return;
    uint32_t bx = (width + bw - 1) / bw, by = (height + bh - 1) / bh;
    uint8_t tmp[12 * 12 * 4];
    for (uint32_t j = 0; j < by; j++) {
        for (uint32_t i = 0; i < bx; i++) {
            const uint8_t *src = blocks + 16 * ((size_t)j * bx + i);
            uint32_t x0 = i * bw, y0 = j * bh;
            uint32_t cw = width - x0 < bw ? width - x0 : bw, ch = height - y0 < bh ? height - y0 : bh;
            uint8_t *dst = width == bw && ch == bh ? rgba_out + (size_t)y0 * width * 4 : tmp;
            astc_decode_block(src, bw, bh, srgb, dst);
            if (dst == tmp) {
                for (uint32_t y = 0; y < ch; y++)
                    memcpy(rgba_out + ((size_t)(y0 + y) * width + x0) * 4, tmp + y * bw * 4, cw * 4);
            }
        }
    }
}
