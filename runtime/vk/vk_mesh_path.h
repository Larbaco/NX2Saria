#pragma once
#include <string.h>

enum { MESH_PATH_NATIVE, MESH_PATH_FALLBACK, MESH_PATH_EMULATION, MESH_PATH_NONE };

#define MESH_VENDOR_NVIDIA 0x10de
#define MESH_VENDOR_INTEL 0x8086

#define MESH_DRIVER_RADV 3
#define MESH_RADV_NO_FIX 0xffffffffu

typedef struct {
    unsigned major, minor, fixed;
} MeshRadvSeries;

static const MeshRadvSeries mesh_radv_task_series[] = {{26, 2, 8}, {26, 3, MESH_RADV_NO_FIX}};

static inline int mesh_radv_task_in(const MeshRadvSeries *series, int n, unsigned driver_id, unsigned version,
                                    unsigned *fixed) {
    if (driver_id != MESH_DRIVER_RADV) return 0;
    const unsigned major = version >> 22, minor = version >> 12 & 0x3ff, patch = version & 0xfff;
    for (int i = 0; i < n; i++) {
        if (series[i].major != major || series[i].minor != minor) continue;
        if (fixed) *fixed = series[i].fixed;
        return series[i].fixed == MESH_RADV_NO_FIX || patch < series[i].fixed;
    }
    return 0;
}

static inline int mesh_radv_task_regression(unsigned driver_id, unsigned version, unsigned *fixed) {
    return mesh_radv_task_in(mesh_radv_task_series, (int)(sizeof mesh_radv_task_series / sizeof *mesh_radv_task_series),
                             driver_id, version, fixed);
}

static inline int mesh_radv_rdna2(unsigned driver_id, const char *device_name) {
    if (driver_id != MESH_DRIVER_RADV || !device_name) return 0;
    return strstr(device_name, "NAVI21") || strstr(device_name, "NAVI22") || strstr(device_name, "NAVI23") ||
           strstr(device_name, "NAVI24") ? 1 : 0;
}

static inline int mesh_path_decide_tok(int has_mesh, int amd_sc, unsigned vendor, int radv_task_bug, int radv_rdna2,
                                       const char *fallback, const char *emulation, const char **why,
                                       const char **token) {
    const int nvidia = vendor == MESH_VENDOR_NVIDIA, intel = vendor == MESH_VENDOR_INTEL;
    const char *w, *tok;
    int path;
    if (!has_mesh && strcmp(emulation, "0") && !nvidia)
        path = MESH_PATH_EMULATION, w = "mesh_emulation = 1 on a device without mesh shaders", tok = "setting";
    else if (!strcmp(fallback, "1"))
        path = MESH_PATH_FALLBACK, w = "mesh_fallback = 1", tok = "setting";
    else if (!strcmp(fallback, "0"))
        path = has_mesh ? MESH_PATH_NATIVE : MESH_PATH_NONE, w = "mesh_fallback = 0", tok = "setting";
    else if (!has_mesh)
        path = MESH_PATH_FALLBACK, w = strcmp(emulation, "0") ? "this device has no mesh shaders; mesh_emulation is "
                                                                "not used on an NVIDIA card, where it ended the game "
                                                                "inside the driver"
                                                              : "this device has no mesh shaders",
        tok = "no_mesh_shaders";
    else if (amd_sc)
        path = MESH_PATH_FALLBACK, w = "the default on AMD's driver for RDNA 1 and 2, where native mesh pipelines lost "
                                       "the device in play; mesh_fallback = 0 draws them natively",
        tok = "amd_rdna12";
    else if (intel)
        path = MESH_PATH_FALLBACK, w = "the default on Intel's drivers, where native mesh pipelines left holes in the "
                                       "fog on Arc cards; mesh_fallback = 0 draws them natively",
        tok = "intel_fog";
    else if (radv_task_bug)
        path = MESH_PATH_FALLBACK, w = "the default on the RADV releases whose task shaders lose the device, Mesa 26.2.0 "
                                       "and later until a release with the fix; mesh_fallback = 0 draws them natively",
        tok = "radv_task_regression";
    else if (radv_rdna2)
        path = MESH_PATH_FALLBACK, w = "the default on RADV for RDNA 2, where native mesh draws lost the device in "
                                       "play; mesh_fallback = 0 draws them natively",
        tok = "radv_rdna2_hang";
    else
        path = MESH_PATH_NATIVE, w = "VK_EXT_mesh_shader", tok = "default";
    if (why) *why = w;
    if (token) *token = tok;
    return path;
}

static inline int mesh_path_decide(int has_mesh, int amd_sc, unsigned vendor, int radv_task_bug, int radv_rdna2,
                                   const char *fallback, const char *emulation, const char **why) {
    return mesh_path_decide_tok(has_mesh, amd_sc, vendor, radv_task_bug, radv_rdna2, fallback, emulation, why, NULL);
}

static inline const char *mesh_path_name(int path) {
    return path == MESH_PATH_NATIVE ? "native" : path == MESH_PATH_FALLBACK ? "fallback"
         : path == MESH_PATH_EMULATION ? "emulation" : "none";
}

static inline int mesh_path_fallback_default(int path, int has_mesh, int amd_sc, unsigned vendor, int radv_task_bug,
                                             int radv_rdna2, const char *emulation) {
    return path == MESH_PATH_FALLBACK &&
           mesh_path_decide(has_mesh, amd_sc, vendor, radv_task_bug, radv_rdna2, "auto", emulation, NULL) ==
               MESH_PATH_FALLBACK;
}
