#pragma once

#include <ctype.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    const char *word, *program;
} VkRecordingLayer;

static const VkRecordingLayer vk_recording_layers[] = {{"bandicam", "Bandicam"}, {"mirillis", "Mirillis Action!"}};
#define VK_RECORDING_FILTER "*bandicam*,*mirillis*"
#define VK_IMPLICIT_FILTER "~implicit~"

enum { VKL_OFF_NONE, VKL_OFF_RECORDING, VKL_OFF_IMPLICIT, VKL_OFF_UNKNOWN };

static inline int vkl_has(const char *s, const char *word) {
    if (!s || !word || !*word) return 0;
    size_t n = strlen(word);
    for (; *s; s++) {
        size_t i = 0;
        while (i < n && s[i] && tolower((unsigned char)s[i]) == word[i]) i++;
        if (i == n) return 1;
    }
    return 0;
}

static inline const char *vk_recording_program(const char *name, const char *more) {
    for (size_t i = 0; i < sizeof vk_recording_layers / sizeof *vk_recording_layers; i++)
        if (vkl_has(name, vk_recording_layers[i].word) || vkl_has(more, vk_recording_layers[i].word))
            return vk_recording_layers[i].program;
    return NULL;
}

static inline int vkl_is(const char *v, const char *word) {
    for (; *v && *word; v++, word++)
        if (tolower((unsigned char)*v) != *word) return 0;
    return !*v && !*word;
}

static inline int vk_layers_off_mode(const char *v) {
    if (!v || !*v || vkl_is(v, "0") || vkl_is(v, "off") || vkl_is(v, "no") || vkl_is(v, "false")) return VKL_OFF_NONE;
    if (vkl_is(v, "recording")) return VKL_OFF_RECORDING;
    if (vkl_is(v, "implicit")) return VKL_OFF_IMPLICIT;
    return VKL_OFF_UNKNOWN;
}

static inline const char *vk_layers_off_filter(int mode) {
    return mode == VKL_OFF_RECORDING ? VK_RECORDING_FILTER : mode == VKL_OFF_IMPLICIT ? VK_IMPLICIT_FILTER : NULL;
}

static inline void vk_layers_join(char *out, size_t cap, const char *had, const char *add) {
    if (had && *had && add && *add) snprintf(out, cap, "%s,%s", had, add);
    else snprintf(out, cap, "%s", add && *add ? add : had ? had : "");
}

void vk_layers_env(void);
