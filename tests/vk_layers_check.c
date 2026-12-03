#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "vk_layers.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#ifdef LIVE
#include "vk_layers.c"
static const char *setting;
const char *cfg_value(const char *name) { return strcmp(name, "NX2SARIA_VK_LAYERS_OFF") ? "" : setting; }
void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    printf("LOG ");
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
}
size_t plat_getenv(const char *name, char *out, size_t cap) {
    const char *v = getenv(name);
    if (!v) return 0;
    snprintf(out, cap, "%s", v);
    return strlen(out) + 1;
}
int plat_setenv(const char *name, const char *value) { return value ? setenv(name, value, 1) : unsetenv(name); }
#endif

int main(int argc, char **argv) {
    CHECK(!strcmp(vk_recording_program("VK_LAYER_bandicam_helper", NULL), "Bandicam"), "bandicam by name");
    CHECK(!strcmp(vk_recording_program("MirillisLayer.dll", NULL), "Mirillis Action!"), "mirillis by library");
    CHECK(!strcmp(vk_recording_program("VK_LAYER_x", "Mirillis capture layer"), "Mirillis Action!"), "by description");
    CHECK(!vk_recording_program("VK_LAYER_MESA_device_select", "Linux device selection layer"), "not a recorder");
    CHECK(!vk_recording_program(NULL, NULL), "nothing");
    CHECK(vk_layers_off_mode(NULL) == VKL_OFF_NONE && vk_layers_off_mode("") == VKL_OFF_NONE &&
          vk_layers_off_mode("0") == VKL_OFF_NONE, "0 and unset keep every layer");
    CHECK(vk_layers_off_mode("recording") == VKL_OFF_RECORDING && vk_layers_off_mode("implicit") == VKL_OFF_IMPLICIT,
          "the two words");
    CHECK(vk_layers_off_mode("1") == VKL_OFF_UNKNOWN, "1 is not a choice");
    CHECK(vk_layers_off_mode("Recording") == VKL_OFF_RECORDING && vk_layers_off_mode("OFF") == VKL_OFF_NONE,
          "the words without case");
    CHECK(!strcmp(vk_layers_off_filter(VKL_OFF_RECORDING), "*bandicam*,*mirillis*"), "the recording filter");
    CHECK(!strcmp(vk_layers_off_filter(VKL_OFF_IMPLICIT), "~implicit~"), "the implicit filter");
    CHECK(!vk_layers_off_filter(VKL_OFF_NONE) && !vk_layers_off_filter(VKL_OFF_UNKNOWN), "no filter");
    char out[64];
    vk_layers_join(out, sizeof out, "*steam*", "~implicit~");
    CHECK(!strcmp(out, "*steam*,~implicit~"), "the player's own filter is kept (%s)", out);
    vk_layers_join(out, sizeof out, NULL, "~implicit~");
    CHECK(!strcmp(out, "~implicit~"), "ours alone (%s)", out);
    vk_layers_join(out, sizeof out, "*steam*", NULL);
    CHECK(!strcmp(out, "*steam*"), "theirs alone (%s)", out);
#ifdef LIVE
    if (argc > 1) {
        setting = argv[1];
        vk_layers_env();
        const char *now = getenv("VK_LOADER_LAYERS_DISABLE");
        printf("ENV %s\n", now ? now : "(unset)");
        uint32_t n;
        VkLayerProperties *l = layers_now(&n);
        for (uint32_t i = 0; l && i < n; i++) printf("AFTER %s\n", l[i].layerName);
        free(l);
    }
#else
    (void)argc, (void)argv;
#endif
    if (fails) return printf("vk_layers_check: %d checks failed\n", fails), 1;
    printf("vk_layers_check: header checks passed\n");
    return 0;
}
