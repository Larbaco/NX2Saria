#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mesh_fb.h"

static uint32_t *read_spv(const char *path, size_t *words) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint32_t *w = n > 20 && n % 4 == 0 ? malloc((size_t)n) : NULL;
    if (w && fread(w, 1, (size_t)n, f) != (size_t)n) free(w), w = NULL;
    fclose(f);
    *words = w ? (size_t)n / 4 : 0;
    return w;
}

static int write_spv(const char *path, const uint32_t *w, size_t words) {
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    int ok = fwrite(w, 4, words, f) == words;
    return fclose(f) == 0 && ok;
}

static int caps(const uint32_t *w, size_t n, uint32_t want) {
    int found = 0;
    for (size_t i = 5; i < n;) {
        uint32_t op = w[i] & 0xffff, len = w[i] >> 16;
        if (!len) break;
        if (op == 17 && w[i + 1] == want) found = 1;
        if (op == 15) break;
        i += len;
    }
    return found;
}

static uint32_t top_binding(const uint32_t *w, size_t n) {
    uint32_t top = 0;
    for (size_t i = 5; i < n;) {
        uint32_t op = w[i] & 0xffff, len = w[i] >> 16;
        if (!len) break;
        if (op == 71 && len == 4 && w[i + 2] == 33 && w[i + 3] > top) top = w[i + 3];
        i += len;
    }
    return top;
}

static void control(int stage, int fed_by_task, uint8_t *ctl, uint8_t *code) {
    uint32_t magic = 0x98761234u, len = 0x100, st = (uint32_t)stage << 16, w58 = 32u | 1u << 24;
    uint32_t w5c = 3u << 24 | (fed_by_task ? 1u << 16 : 0), w60 = 64u | 32u << 16;
    memcpy(ctl, &magic, 4), memcpy(ctl + 0x38, &len, 4), memcpy(ctl + 0x54, &st, 4), memcpy(ctl + 0x58, &w58, 4);
    if (stage == 7) memcpy(ctl + 0x5c, &w5c, 4), memcpy(ctl + 0x60, &w60, 4), code[0x35] = 0xf0, code[0x36] = 0x0f;
}

int main(int argc, char **argv) {
    if (argc != 4) {
        fprintf(stderr, "usage: mesh_cs_shader_check <mesh.spv> <task.spv> <out dir>\n");
        return 2;
    }
    int fails = 0;
    char path[1024];
    for (int k = 0; k < 2; k++) {
        size_t n = 0;
        uint32_t *w = read_spv(argv[1 + k], &n);
        if (!w) return printf("FAIL cannot read %s\n", argv[1 + k]), 1;
        int stage = k ? 6 : 7;
        printf("%s: input declares Shader %d, MeshShadingEXT %d\n", k ? "task" : "mesh", caps(w, n, 1), caps(w, n, 5283));
        if (caps(w, n, 1)) printf("FAIL the input already declares Shader: the check proves nothing\n"), fails++;
        uint8_t ctl[0x880] = {0}, code[0x100] = {0};
        control(stage, 0, ctl, code);
        MeshFbInfo m;
        char err[200] = "";
        uint64_t on = 0;
        uint32_t *cs = NULL;
        if (!meshfb_info(ctl, code, stage, &m, err, sizeof err)) printf("FAIL meshfb_info: %s\n", err), fails++;
        else
            cs = stage == 6 ? meshfb_task_cs(w, n, &m, top_binding(w, n) + 1, &on, err, sizeof err)
                            : meshfb_mesh_cs(w, n, &m, top_binding(w, n) + 1, m.payload_bytes / 4, &on, err, sizeof err);
        if (!cs) printf("FAIL the mesh fallback's %s compute module was not made: %s\n", k ? "task" : "mesh", err), fails++;
        else {
            if (!caps(cs, on, 1)) printf("FAIL the mesh fallback's %s compute module lacks Shader\n", k ? "task" : "mesh"), fails++;
            if (caps(cs, on, 5283)) printf("FAIL the mesh fallback's %s compute module keeps MeshShadingEXT\n", k ? "task" : "mesh"), fails++;
            snprintf(path, sizeof path, "%s/fb_%s.spv", argv[3], k ? "task" : "mesh");
            if (!write_spv(path, cs, on)) printf("FAIL cannot write %s\n", path), fails++;
        }
        free(cs);
        free(w);
    }
    printf("mesh_cs_shader_check: converters %s\n", fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
