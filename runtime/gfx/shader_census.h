#pragma once
#include <stddef.h>
#include <stdint.h>

struct GfxShader;

typedef struct {
    const char *key, *c1, *src;
    size_t c1_len, src_len;
    int stage;
    uint32_t local[3];
} CensusShader;

enum { CENSUS_MAX = 20000 };

int probe_census_dir(char *dir, size_t n);
char *census_jobs(const char *root);
int census_parse(const char *jobs, CensusShader *out, int max);
int census_by_source(const void *x, const void *y);
uint8_t *census_code(const char *root, const CensusShader *e, uint8_t control[0x880], size_t *size);
const struct GfxShader *census_shader(const char *root, const CensusShader *e);
