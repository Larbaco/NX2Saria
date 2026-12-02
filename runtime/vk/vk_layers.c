#include <stdlib.h>
#include <string.h>

#include <vulkan/vulkan.h>

#include "cfg.h"
#include "host.h"
#include "platform/platform.h"
#include "vk_layers.h"

#define DISABLE_VAR "VK_LOADER_LAYERS_DISABLE"
#define LINE_MAX_CHARS 1800
#define FILTER_LOADER VK_MAKE_API_VERSION(0, 1, 3, 234)

static VkLayerProperties *layers_now(uint32_t *n) {
    *n = 0;
    if (vkEnumerateInstanceLayerProperties(n, NULL) != VK_SUCCESS) return NULL;
    VkLayerProperties *l = calloc(*n ? *n : 1, sizeof *l);
    if (l && vkEnumerateInstanceLayerProperties(n, l) != VK_SUCCESS) *n = 0;
    return l;
}

static int listed(const VkLayerProperties *l, uint32_t n, const char *name) {
    for (uint32_t i = 0; i < n; i++)
        if (!strcmp(l[i].layerName, name)) return 1;
    return 0;
}

void vk_layers_env(void) {
    static int done;
    if (done) return;
    done = 1;
    const char *setting = cfg_value("NX2SARIA_VK_LAYERS_OFF");
    int mode = vk_layers_off_mode(setting);
    char had[2048] = "", tmp[2100];
    int user = plat_getenv(DISABLE_VAR, had, sizeof had) != 0;
    uint32_t n_all, n_exp;
    VkLayerProperties *all = layers_now(&n_all);
    vk_layers_join(tmp, sizeof tmp, user ? had : NULL, VK_IMPLICIT_FILTER);
    plat_setenv(DISABLE_VAR, tmp);
    VkLayerProperties *exp = layers_now(&n_exp);
    plat_setenv(DISABLE_VAR, user ? had : NULL);
    char line[LINE_MAX_CHARS];
    uint32_t loader = VK_API_VERSION_1_0;
    if (vkEnumerateInstanceVersion(&loader) != VK_SUCCESS) loader = VK_API_VERSION_1_0;
    int old = loader < FILTER_LOADER;
    int len = snprintf(line, sizeof line, "vk: implicit layers (vk_layers_off = %.40s, loader %u.%u.%u):",
                       setting ? setting : "0", VK_API_VERSION_MAJOR(loader), VK_API_VERSION_MINOR(loader),
                       VK_API_VERSION_PATCH(loader));
    int count = 0;
    for (uint32_t i = 0; all && i < n_all; i++) {
        if (exp && listed(exp, n_exp, all[i].layerName)) continue;
        uint32_t v = all[i].specVersion;
        if (len > 0 && len < (int)sizeof line - 160)
            len += snprintf(line + len, sizeof line - (size_t)len, "%s %s (Vulkan %u.%u.%u, version %u)",
                            count ? "," : "", all[i].layerName, VK_API_VERSION_MAJOR(v), VK_API_VERSION_MINOR(v),
                            VK_API_VERSION_PATCH(v), all[i].implementationVersion);
        count++;
    }
    if (!count && len > 0 && len < (int)sizeof line - 80)
        snprintf(line + len, sizeof line - (size_t)len, "%s",
                 old ? " not known (the loader is older than 1.3.234 and keeps no layer out)"
                 : all ? " none"
                       : " not known");
    rt_log("%s", line);
    for (uint32_t i = 0; all && i < n_all; i++) {
        if (exp && listed(exp, n_exp, all[i].layerName)) continue;
        const char *program = vk_recording_program(all[i].layerName, all[i].description);
        if (!program) continue;
        int by_name = vk_recording_program(all[i].layerName, NULL) != NULL;
        const char *what = old ? "The loader is older than 1.3.234: vk_layers_off cannot keep it out."
                         : mode == VKL_OFF_IMPLICIT || (mode == VKL_OFF_RECORDING && by_name)
                             ? "It is kept out of the game (vk_layers_off)."
                         : by_name ? "vk_layers_off = recording in nx2saria.ini keeps it out of the game."
                                   : "Its name has none of the words of vk_layers_off = recording; vk_layers_off = "
                                     "implicit keeps it out of the game.";
        rt_log("vk: %s is the Vulkan layer of %s, a recording program; its layer has ended the game on other PCs. %s",
               all[i].layerName, program, what);
    }
    free(all);
    free(exp);
    const char *filter = vk_layers_off_filter(mode);
    if (mode == VKL_OFF_UNKNOWN)
        rt_log("vk: vk_layers_off = %.40s is not 0, recording or implicit: no layer is kept out", setting);
    if (!filter) return;
    vk_layers_join(tmp, sizeof tmp, user ? had : NULL, filter);
    plat_setenv(DISABLE_VAR, tmp);
    rt_log("vk: layers kept out (vk_layers_off = %.40s): %s=%s%s", setting, DISABLE_VAR, tmp,
           old ? " (the loader is older than 1.3.234 and ignores it)" : "");
}
