#ifndef SARC_H
#define SARC_H

#include <stddef.h>
#include <stdint.h>

int sarc_next(const uint8_t *p, size_t n, const char *name, unsigned *next, size_t *at, size_t *size);

int sarc_member(const uint8_t *p, size_t n, const char *name, size_t *at, size_t *size);

int sarc_count(const uint8_t *p, size_t n);

uint8_t *sarc_rebuild(const uint8_t *p, size_t n, const uint8_t *const *with, const size_t *with_n, size_t *out_n);

uint8_t *zsdic_unpack(const void *z, size_t zn, size_t max, size_t *n);

int zsdic_find(const uint8_t *dics, size_t n, unsigned id, size_t *at, size_t *size);

typedef struct {
    const char *noun;
    uint8_t *raw;
    size_t n;
    struct ZSTD_CDict_s *cd;
    char *why;
    size_t why_n;
} ZsArchive;

int zs_archive_open(ZsArchive *a, const void *in, size_t n, const void *zsdic, size_t zsdic_n, size_t max);
void *zs_archive_pack(ZsArchive *a, size_t *out_n);
void zs_archive_close(ZsArchive *a);

#endif
