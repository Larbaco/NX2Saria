#pragma once
#include <stdint.h>

#include "vram_warn.h"

#ifdef __cplusplus
extern "C" {
#endif

#define RAM_WARN_LINES 24

void ram_warn_start(void);
void ram_warn_sample(int critical, uint64_t used_mb, uint64_t limit_mb, uint32_t free_pm, const char *what);
int ram_warn_due(void);
void ram_warn_waits(int reason);
void ram_warn_shown(void);
int ram_warn_shown_count(void);

#ifdef __cplusplus
}
#endif
