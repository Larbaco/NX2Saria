#include "cfg.h"
#include "platform/platform.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "host.h"

#if __has_include("patches.h")
#include "patches.h"
#endif
#ifndef RT_PATCH_COUNT
#define RT_PATCH_COUNT 0
#endif

uint8_t rt_patch_on[RT_PATCH_COUNT > 0 ? RT_PATCH_COUNT : 1];

#ifdef RT_PATCH_PAGE
#include "debug_tools.h"
#include "ui/pause_tab.h"
#include "ui/quit_menu.h"
__attribute__((constructor)) static void freecam_register(void) { rt_register_host(RT_PATCH_PAGE + 0xf70, dbg_freecam_host); }
__attribute__((constructor)) static void fov_register(void) {
    if (RT_V111) rt_register_host(RT_PATCH_PAGE + 0xeb0, dbg_fov_host);
}
__attribute__((constructor)) static void wide_lens_register(void) {
    if (RT_V111) rt_register_host(RT_PATCH_PAGE + 0xe40, wide_lens_host);
}
__attribute__((constructor)) static void day_register(void) {
    if (!RT_V111) return;
    rt_register_host(RT_PATCH_PAGE + 0xf60, frame_rate_day_host);
    rt_register_host(RT_PATCH_PAGE + 0xf50, frame_rate_water_host);
    rt_register_host(RT_PATCH_PAGE + 0xf20, frame_rate_sim_host);
    rt_register_host(RT_PATCH_PAGE + 0xf10, frame_rate_sound_gate_host);
    rt_register_host(RT_PATCH_PAGE + 0xf00, frame_rate_sound_step_host);
    rt_register_host(RT_PATCH_PAGE + 0xea0, frame_rate_horse_jump_host);
    rt_register_host(RT_PATCH_PAGE + 0xe80, frame_rate_gohma_turn_host);
    rt_register_host(RT_PATCH_PAGE + 0xe90, animation_loop_host);
    rt_register_host(RT_PATCH_PAGE + 0xe70, battle_music_flags_host);
    rt_register_host(RT_PATCH_PAGE + 0xe60, voice_language_host);
    rt_register_host(RT_PATCH_PAGE + 0xe50, wide_balloon_host);
}
__attribute__((constructor)) static void wide_bars_register(void) {
    if (RT_V111) rt_register_host(RT_PATCH_PAGE + 0xef0, wide_bars_screen_host);
}
static void screens_host(Cpu *c) {
    menu_mouse_screen_host(c);
    quit_menu_screen_host(c);
    pause_tab_screen_host(c);
}
__attribute__((constructor)) static void menu_mouse_register(void) {
    if (!RT_V111) return;
    rt_register_host(RT_PATCH_PAGE + 0xee0, screens_host);
    rt_register_host(RT_PATCH_PAGE + 0xe20, quit_menu_window_count_host);
    rt_register_host(RT_PATCH_PAGE + 0xe10, quit_menu_window_label_host);
}
#endif

#if RT_PATCH_COUNT
static const struct { const char *name, *env; int on; } sets[] = {
#define X(i, n, e, d) {#n, e, d},
    RT_PATCH_SETS(X)
#undef X
};
static void *page;
#endif

#ifdef RT_PATCH_CAVES
static const uint32_t cave_words[] = {RT_PATCH_CAVE_WORDS};
static const struct { int set; uint64_t at; uint32_t first, count; } caves[] = {
#define X(s, a, f, n) {s, a, f, n},
    RT_PATCH_CAVES(X)
#undef X
};

static void caves_write(void) {
    int n = (int)(sizeof caves / sizeof *caves);
    uint64_t lo = UINT64_MAX, hi = 0;
    char list[512];
    size_t used = 0;
    list[0] = 0;
    for (int i = 0; i < n; i++) {
        uint64_t at = caves[i].at, end = at + 4ull * caves[i].count;
        uint64_t first = at & ~0xFFFull, last = (end + 0xFFF) & ~0xFFFull;
        if (!plat_mem_protect(first, last - first, PLAT_PROT_RW)) rt_fatal("patches: cannot open %#llx..%#llx for a code cave", (unsigned long long)at, (unsigned long long)end);
        memcpy((void *)(uintptr_t)at, cave_words + caves[i].first, 4u * caves[i].count);
        if (!plat_mem_protect(first, last - first, PLAT_PROT_READ)) rt_fatal("patches: cannot seal %#llx..%#llx after a code cave", (unsigned long long)at, (unsigned long long)end);
        if (at < lo) lo = at;
        if (end > hi) hi = end;
        if (i && caves[i].set == caves[i - 1].set) continue;
        used += (size_t)snprintf(list + used, sizeof list - used, "%s%s", used ? ", " : "", sets[caves[i].set].name);
        if (used >= sizeof list) used = sizeof list - 1;
    }
    rt_log("patches: code caves: %d bytes in %d runs written at %#llx..%#llx, of %s", RT_PATCH_CAVE_BYTES, n, (unsigned long long)lo, (unsigned long long)hi, list);
}
#endif

void rt_patches_init(void) {
#if RT_PATCH_COUNT
    mem_commit_checked(RT_PATCH_PAGE, 0x1000, "patch page");
    page = (void *)(uintptr_t)RT_PATCH_PAGE;
    char list[1024];
    size_t n = 0;
    list[0] = 0;
    for (int i = 0; i < RT_PATCH_COUNT; i++) {
        const char *e = cfg_get(sets[i].env);
        rt_patch_on[i] = (uint8_t)(cfg_meta(sets[i].env) ? cfg_bool(sets[i].env) : e && *e ? strcmp(e, "0") != 0 : sets[i].on);
        n += (size_t)snprintf(list + n, sizeof list - n, "%s%s %s", i ? ", " : "", sets[i].name,
                              rt_patch_on[i] ? "on" : "off");
        if (n >= sizeof list) n = sizeof list - 1;
    }
    rt_log("patches: %s (page %#llx)", list, RT_PATCH_PAGE);
#ifdef RT_PATCH_CAVES
    caves_write();
#endif
#endif
}

int rt_patch_set(const char *name) {
#if RT_PATCH_COUNT
    for (int i = 0; i < RT_PATCH_COUNT; i++)
        if (!strcmp(sets[i].name, name)) return i;
#endif
    (void)name;
    return -1;
}

int rt_patches_on(const char **names, int cap) {
#if RT_PATCH_COUNT
    if (!page) return -1;
    int n = 0;
    for (int i = 0; i < RT_PATCH_COUNT && n < cap; i++)
        if (__atomic_load_n(&rt_patch_on[i], __ATOMIC_RELAXED) && strncmp(sets[i].name, "mod_", 4)) names[n++] = sets[i].name;
    return n;
#else
    (void)names, (void)cap;
    return -1;
#endif
}

int rt_patch_enabled(int set) { return set >= 0 && set < RT_PATCH_COUNT && rt_patch_on[set]; }

void rt_patch_disable(int set) {
    if (set >= 0 && set < RT_PATCH_COUNT) rt_patch_on[set] = 0;
}

void rt_patch_switch(int set, int on) {
    if (set >= 0 && set < RT_PATCH_COUNT) __atomic_store_n(&rt_patch_on[set], (uint8_t)(on != 0), __ATOMIC_RELAXED);
}

int rt_patch_cave_set(uint64_t pc) {
#ifdef RT_PATCH_CAVES
    for (size_t i = 0; i < sizeof caves / sizeof *caves; i++)
        if (pc >= caves[i].at && pc < caves[i].at + 4ull * caves[i].count) return caves[i].set;
#endif
    (void)pc;
    return -1;
}

const char *rt_patch_set_name(int set) {
#if RT_PATCH_COUNT
    if (set >= 0 && set < RT_PATCH_COUNT) return sets[set].name;
#endif
    (void)set;
    return "";
}

int rt_patch_write_sites(int set) {
#ifdef RT_PATCH_MOD_SITES
    static const struct { int set; uint64_t at; uint32_t word; } sites[] = {
#define X(s, a, w) {s, a, w},
        RT_PATCH_MOD_SITES(X)
#undef X
    };
    int n = 0;
    for (size_t i = 0; i < sizeof sites / sizeof *sites; i++) {
        if (sites[i].set != set) continue;
        uint64_t page = sites[i].at & ~0xFFFull;
        if (!plat_mem_protect(page, 0x1000, PLAT_PROT_RW)) rt_fatal("patches: cannot open %#llx for a mod's site", (unsigned long long)sites[i].at);
        memcpy((void *)(uintptr_t)sites[i].at, &sites[i].word, 4);
        if (!plat_mem_protect(page, 0x1000, PLAT_PROT_READ)) rt_fatal("patches: cannot seal %#llx after a mod's site", (unsigned long long)sites[i].at);
        n++;
    }
    return n;
#else
    (void)set;
    return 0;
#endif
}

void *rt_patch_page(void) {
#if RT_PATCH_COUNT
    return page;
#else
    return NULL;
#endif
}
