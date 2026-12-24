#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gfx.h"
#include "host.h"
#include "platform/platform.h"
#include "shader_census.h"

int probe_census_dir(char *dir, size_t n) {
    const char *const versions[3] = {RT_V110 ? "v110" : RT_V143 ? "v143" : "v121",
                                     RT_V110 ? "v121" : RT_V143 ? "v121" : "v143",
                                     RT_V110 ? "v143" : RT_V143 ? "v110" : "v110"};
    for (int v = 0; v < 3; v++) {
        char exe[PLAT_PATH_MAX * 2];
        int len = plat_exe_path(exe, sizeof exe);
        if (!len || len >= sizeof exe) return 0;
        for (char *cut = plat_last_sep(exe); cut; cut = plat_last_sep(exe)) {
            *cut = 0;
            char p[PLAT_PATH_MAX * 2 + 40];
            snprintf(p, sizeof p, "%s/build/%s/shaders/jobs.json", exe, versions[v]);
            if (plat_file_exists(p)) return snprintf(dir, n, "%s/build/%s/shaders", exe, versions[v]) < (int)n;
        }
    }
    return 0;
}

static uint8_t *read_file(const char *path, size_t skip, size_t *size) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = calloc(1, skip + (size_t)n + 1);
    if (b && fread(b + skip, 1, (size_t)n, f) != (size_t)n) free(b), b = NULL;
    fclose(f);
    *size = skip + (size_t)n;
    return b;
}

char *census_jobs(const char *root) {
    char path[PLAT_PATH_MAX * 2 + 64];
    size_t size;
    snprintf(path, sizeof path, "%s/jobs.json", root);
    return (char *)read_file(path, 0, &size);
}

static const char *field(const char *from, const char *to, const char *name, size_t *len) {
    char pat[32];
    snprintf(pat, sizeof pat, "\"%s\": \"", name);
    const char *p = strstr(from, pat);
    if (!p || p >= to) return NULL;
    p += strlen(pat);
    const char *e = memchr(p, '"', (size_t)(to - p));
    if (!e) return NULL;
    *len = (size_t)(e - p);
    return p;
}

int census_parse(const char *jobs, CensusShader *out, int max) {
    int n = 0;
    for (const char *p = jobs; n < max && (p = strstr(p, "\"job\": {")); p += 8) {
        const char *end = strstr(p, "\"origin\": ");
        if (!end) break;
        size_t kl, sl, cl, rl;
        const char *k = field(p, end, "key", &kl), *s = field(p, end, "stage", &sl), *c = field(p, end, "c1", &cl),
                   *r = field(p, end, "source", &rl);
        if (!k || !s || !c || !r || kl != 64) continue;
        CensusShader *e = &out[n++];
        e->key = k, e->c1 = c, e->c1_len = cl / 2, e->src = r, e->src_len = rl;
        e->stage = !strncmp(s, "vs", sl) ? GFX_STAGE_VS : !strncmp(s, "ps", sl) ? GFX_STAGE_FS : GFX_STAGE_CS;
        e->local[0] = e->local[1] = e->local[2] = 1;
        const char *l = strstr(p, "\"local\": [");
        if (l && l < end) {
            l += 10;
            for (int i = 0; i < 3; i++) {
                while (*l == ' ' || *l == '\n' || *l == '\r' || *l == ',') l++;
                e->local[i] = (uint32_t)strtoul(l, (char **)&l, 10);
            }
        }
    }
    return n;
}

int census_by_source(const void *x, const void *y) {
    const CensusShader *a = x, *b = y;
    size_t n = a->src_len < b->src_len ? a->src_len : b->src_len;
    int c = memcmp(a->src, b->src, n);
    if (c) return c;
    if (a->src_len != b->src_len) return a->src_len < b->src_len ? -1 : 1;
    return a->stage - b->stage;
}

uint8_t *census_code(const char *root, const CensusShader *e, uint8_t control[0x880], size_t *size) {
    char path[PLAT_PATH_MAX * 2 + 128];
    snprintf(path, sizeof path, "%s/code/%.64s.code", root, e->key);
    uint8_t *code = read_file(path, e->stage == GFX_STAGE_CS ? 0 : 0x30, size);
    if (!code) return NULL;
    uint32_t c1_off = (uint32_t)(*size - e->c1_len), length = (uint32_t)*size;
    memcpy(control + 0x700, &c1_off, 4), memcpy(control + 0x704, &length, 4);
    return code;
}

static int hex(char c) { return c <= '9' ? c - '0' : (c | 32) - 'a' + 10; }

const GfxShader *census_shader(const char *root, const CensusShader *e) {
    uint8_t c1[8192], control[0x880] = {0};
    size_t size;
    if (e->c1_len > sizeof c1) return NULL;
    for (size_t b = 0; b < e->c1_len; b++) c1[b] = (uint8_t)(hex(e->c1[b * 2]) << 4 | hex(e->c1[b * 2 + 1]));
    uint8_t *code = census_code(root, e, control, &size);
    if (!code) return NULL;
    GfxShaderAnswers a = {0};
    if (e->stage == GFX_STAGE_CS) for (int k = 0; k < 3; k++) a.local[k] = (uint16_t)e->local[k];
    const GfxShader *s = gfx_shader_get(e->stage, control, code, size, c1, &a);
    free(code);
    return s;
}
