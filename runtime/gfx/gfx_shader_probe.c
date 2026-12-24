#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cfg.h"
#include "gfx.h"
#include "host.h"
#include "shader_census.h"
#include "platform/platform.h"

int gfx_shader_raw_request(const char *line, char *reply, size_t reply_size);
uint64_t gfx_shader_requests(void);
uint64_t gfx_shader_cache_hits(void);
void gfx_shader_drop_memory(void);

#define WANT 32
#define CHECK(cond, ...) do { if (!(cond)) { printf("probe-shader: FAILED: " __VA_ARGS__); printf("\n"); return 1; } } while (0)

static int stage_index(const CensusShader *e) { return e->stage == GFX_STAGE_VS ? 0 : e->stage == GFX_STAGE_FS ? 1 : 2; }

static int pick_entries(const char *jobs, CensusShader *out) {
    CensusShader *all = malloc(sizeof *all * CENSUS_MAX);
    int n = census_parse(jobs, all, CENSUS_MAX), per_stage[3] = {0, 0, 0};
    for (int i = 0; i < n; i++) per_stage[stage_index(&all[i])]++;
    int want[3] = {11, 11, 10}, taken[3] = {0, 0, 0}, seen[3] = {0, 0, 0}, got = 0;
    for (int i = 0; i < n; i++) {
        int s = stage_index(&all[i]);
        if (per_stage[s] < want[s]) want[s] = per_stage[s];
        if (taken[s] < want[s] && seen[s] == (int)((long long)taken[s] * per_stage[s] / want[s])) out[got++] = all[i], taken[s]++;
        seen[s]++;
    }
    free(all);
    return got;
}

static char root[PLAT_PATH_MAX * 2];

static int remove_entry(const char *name, int kind, uint64_t size, void *dir) {
    (void)size;
    char f[PLAT_PATH_MAX * 2];
    snprintf(f, sizeof f, "%s/%s", (const char *)dir, name);
    if (kind == PLAT_FS_FILE) plat_fs_unlink(f);
    return 1;
}

static void remove_dir(const char *dir) {
    plat_fs_list(dir, remove_entry, (void *)dir);
    plat_fs_rmdir(dir);
}

#define FAIL_IF(cond, ...) do { if (cond) { printf("probe-shader: FAILED: " __VA_ARGS__); printf("\n"); remove_dir(dir); return 1; } } while (0)

int probe_shader(void) {
    CHECK(probe_census_dir(root, sizeof root),
          "no build/v%d/shaders/jobs.json above the exe (run tools/shader_census.py --version v%d)", rt_game_version,
          rt_game_version);
    char *jobs = census_jobs(root);
    CHECK(jobs, "cannot read %s/jobs.json", root);
    static CensusShader entries[WANT];
    int count = pick_entries(jobs, entries);
    CHECK(count == WANT, "only %d census shaders usable", count);

    char dir[PLAT_PATH_MAX];
    char tmp[PLAT_PATH_MAX];
    if (!plat_temp_dir(tmp, sizeof tmp)) strcpy(tmp, ".");
    snprintf(dir, sizeof dir, "%s/nx2navi-shader-probe-%u", tmp, plat_process_id());
    CHECK(cfg_setenv("NX2SARIA_SHADER_CACHE", dir), "cannot set NX2SARIA_SHADER_CACHE");

    const GfxShader *first[WANT];
    uint64_t req0 = gfx_shader_requests();
    for (int i = 0; i < WANT; i++) {
        first[i] = census_shader(root, &entries[i]);
        FAIL_IF(!first[i], "shader %.64s did not translate", entries[i].key);
        uint64_t words;
        const uint32_t *w = gfx_shader_spirv_pin(first[i], &words);
        uint32_t magic = w[0];
        gfx_shader_spirv_unpin(first[i]);
        FAIL_IF(words < 5 || magic != 0x07230203, "shader %.64s: bad SPIR-V magic", entries[i].key);
    }
    FAIL_IF(gfx_shader_requests() - req0 != WANT, "pass 1 sent %llu requests, expected %d",
            (unsigned long long)(gfx_shader_requests() - req0), WANT);

    gfx_shader_drop_memory();
    req0 = gfx_shader_requests();
    uint64_t hits0 = gfx_shader_cache_hits();
    const GfxShader *second[WANT];
    for (int i = 0; i < WANT; i++) {
        second[i] = census_shader(root, &entries[i]);
        FAIL_IF(!second[i], "shader %.64s missing from the disk cache", entries[i].key);
        uint64_t words;
        const uint32_t *w = gfx_shader_spirv_pin(second[i], &words);
        uint32_t magic = w[0];
        gfx_shader_spirv_unpin(second[i]);
        FAIL_IF(words < 5 || magic != 0x07230203, "shader %.64s: bad SPIR-V magic from disk", entries[i].key);
    }
    int hits = (int)(gfx_shader_cache_hits() - hits0);
    FAIL_IF(gfx_shader_requests() != req0, "pass 2 contacted the service");
    FAIL_IF(hits != WANT, "pass 2 had %d cache hits", hits);

    for (int i = 0; i < WANT; i++) {
        FAIL_IF(census_shader(root, &entries[i]) != second[i], "repeat call for %.64s returned another pointer", entries[i].key);
    }
    FAIL_IF(gfx_shader_requests() != req0, "pass 3 contacted the service");
    FAIL_IF(gfx_shader_failures() != 0, "%llu translation failures", (unsigned long long)gfx_shader_failures());

    char reply[4096];
    FAIL_IF(!gfx_shader_raw_request("this is not json", reply, sizeof reply), "service gone after the malformed line");
    FAIL_IF(strncmp(reply, "fail ", 5), "malformed line answered with \"%s\"", reply);
    FAIL_IF(!gfx_shader_raw_request("{\"job\":{\"stage\":\"ps\"},\"out\":\"x\"}", reply, sizeof reply) || strncmp(reply, "fail ", 5),
            "job without key not rejected");
    char dir_json[PLAT_PATH_MAX * 2], line[PLAT_PATH_MAX * 4 + 1024], *o = dir_json;
    for (const char *s = dir; *s; s++) { if (*s == '\\') *o++ = '\\'; *o++ = *s; }
    *o = 0;
    char esc_root[PLAT_PATH_MAX * 2];
    o = esc_root;
    for (const char *s = root; *s; s++) { if (*s == '\\') *o++ = '\\'; *o++ = *s; }
    *o = 0;
    const CensusShader *e = &entries[0];
    snprintf(line, sizeof line,
             "{\"job\":{\"key\":\"%.64sa\",\"stage\":\"%s\",\"debug\":false,\"c1\":\"%.*s\",\"code\":\"%s/code/%.64s.code\"},\"out\":\"%s\"}",
             e->key, e->stage == GFX_STAGE_VS ? "vs" : e->stage == GFX_STAGE_FS ? "ps" : "cs", (int)(e->c1_len * 2), e->c1,
             esc_root, e->key, dir_json);
    FAIL_IF(!gfx_shader_raw_request(line, reply, sizeof reply), "service did not answer a valid request after the malformed one");
    FAIL_IF(strncmp(reply, "ok ", 3), "valid request after the malformed one answered \"%s\"", reply);

    remove_dir(dir);
    printf("probe-shader: passed (%d shaders, %d cache hits, service survived malformed request)\n", count, hits);
    return 0;
}
