#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mesh_fb.h"

static uint8_t *read_all(const char *path, size_t *n) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long len = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = len > 0 ? malloc((size_t)len) : NULL;
    if (b && fread(b, 1, (size_t)len, f) != (size_t)len) free(b), b = NULL;
    fclose(f);
    *n = b ? (size_t)len : 0;
    return b;
}

int main(int argc, char **argv) {
    if (argc != 4) {
        fprintf(stderr, "usage: mesh_fb_identity_check <pairs dir> <list> <out dir>\n");
        return 2;
    }
    char path[1024], name[128];
    FILE *list = fopen(argv[2], "r");
    if (!list) return 2;
    int made = 0, failed = 0;
    while (fscanf(list, "%127s", name) == 1) {
        size_t in_n = 0, spv_n = 0;
        snprintf(path, sizeof path, "%s/%s.in", argv[1], name);
        uint8_t *in = read_all(path, &in_n);
        snprintf(path, sizeof path, "%s/%s.spv", argv[1], name);
        uint8_t *spv = read_all(path, &spv_n);
        uint32_t h[6];
        if (!in || !spv || in_n < sizeof h) {
            free(in), free(spv), failed++;
            continue;
        }
        memcpy(h, in, sizeof h);
        const uint8_t *control = in + sizeof h + h[5], *code = control + 0x880;
        int stage = (int)h[2];
        char err[200] = "";
        MeshFbInfo m;
        uint64_t on = 0;
        uint32_t *cs = NULL;
        if (in_n >= sizeof h + h[5] + 0x880 + 0x80 && (stage == 6 || stage == 7) &&
            meshfb_info(control, code, stage, &m, err, sizeof err)) {
            const uint32_t *w = (const uint32_t *)spv;
            uint32_t top = 0;
            for (size_t i = 5; i < spv_n / 4;) {
                uint32_t op = w[i] & 0xffff, len = w[i] >> 16;
                if (!len) break;
                if (op == 71 && len == 4 && w[i + 2] == 33 && w[i + 3] > top) top = w[i + 3];
                i += len;
            }
            cs = stage == 6 ? meshfb_task_cs(w, spv_n / 4, &m, top + 1, &on, err, sizeof err)
                            : meshfb_mesh_cs(w, spv_n / 4, &m, top + 1, m.payload_bytes / 4, &on, err, sizeof err);
        }
        snprintf(path, sizeof path, "%s/%s.cs.spv", argv[3], name);
        FILE *o = fopen(path, "wb");
        if (o) {
            if (cs) fwrite(cs, 4, on, o);
            else fprintf(o, "not converted: %s\n", err);
            fclose(o);
        }
        made += cs != NULL, failed += cs == NULL;
        free(cs), free(in), free(spv);
    }
    fclose(list);
    printf("converted %d, not converted %d\n", made, failed);
    return 0;
}
