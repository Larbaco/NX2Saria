#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <SDL3/SDL.h>

#include "amd_driver_age.h"
#include "host.h"
#include "platform/platform.h"
#include "ui_text.h"
#include "vk.h"

static struct {
    int checked, verdict;
    char version[24], minimum[24], device[256];
} OD;

void vk_old_driver_check(const char *device, uint32_t driver_id, uint32_t driver_version) {
#ifdef _WIN32
    const int windows = 1;
#else
    const int windows = 0;
#endif
    int verdict = ada_verdict(driver_id == VK_DRIVER_ID_AMD_PROPRIETARY, windows, driver_version);
    ada_text(OD.version, sizeof OD.version, driver_version);
    ada_text(OD.minimum, sizeof OD.minimum, ada_min());
    snprintf(OD.device, sizeof OD.device, "%s", device ? device : "");
    if (OD.checked && OD.verdict == verdict) return;
    OD.checked = 1, OD.verdict = verdict;
    if (verdict == ADA_OLD)
        rt_log("vk: old AMD driver: %s has AMD's Vulkan driver %s, older than %s, which crashes in the first seconds "
               "of play on many Radeon cards; a notice asks to update it, once per driver version (%s)",
               OD.device, OD.version, OD.minimum, ADA_STATE_FILE);
    else if (verdict == ADA_CURRENT)
        rt_log("vk: AMD driver check passed: AMD's Vulkan driver %s is %s or later", OD.version, OD.minimum);
    else if (verdict == ADA_NOT_WINDOWS)
        rt_log("vk: AMD driver check passed: AMD's proprietary Vulkan driver %s on Linux; the check is for Windows",
               OD.version);
    else
        rt_log("vk: AMD driver check passed: not AMD's proprietary driver (driver id %u)", (unsigned)driver_id);
}

static int state_path(char *out, size_t cap) {
    char path[1024];
    if (!plat_exe_path(path, sizeof path)) return 0;
    char *cut = plat_last_sep(path);
    if (!cut) cut = strrchr(path, '/');
    if (!cut) return 0;
    return snprintf(out, cap, "%.*s%s", (int)(cut + 1 - path), path, ADA_STATE_FILE) < (int)cap;
}

void vk_old_driver_notice(void) {
    static int done;
    if (done || !OD.checked || OD.verdict != ADA_OLD) return;
    done = 1;
    char path[1100];
    int have_path = state_path(path, sizeof path);
    if (have_path) {
        uint64_t size = 0;
        char *text = (char *)plat_file_read(path, &size);
        int told = text && ada_told(text, OD.version);
        free(text);
        if (told) {
            rt_log("vk: old AMD driver %s: the notice was shown for this driver version before (%s says so); not "
                   "again", OD.version, ADA_STATE_FILE);
            return;
        }
    }
    char body[1024];
    snprintf(body, sizeof body, menu_text(UI_OLD_AMD_DRIVER_TEXT), OD.version, OD.minimum);
    const SDL_MessageBoxButtonData buttons[2] = {
        {SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT | SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT, 0,
         menu_text(UI_OLD_AMD_DRIVER_CONTINUE)},
        {0, 1, menu_text(UI_OLD_AMD_DRIVER_OPEN)},
    };
    const SDL_MessageBoxData box = {SDL_MESSAGEBOX_WARNING, NULL, menu_text(UI_OLD_AMD_DRIVER_TITLE), body, 2, buttons,
                                    NULL};
    uint64_t t0 = plat_now_ms();
    int choice = -1;
    if (!SDL_ShowMessageBox(&box, &choice)) {
        rt_log("vk: old AMD driver %s: the notice could not be shown (%s); the game goes on", OD.version,
               SDL_GetError());
        return;
    }
    int opened = choice == 1 && SDL_OpenURL(ADA_URL);
    char state[256];
    int n = ada_state(state, sizeof state, OD.version);
    int saved = have_path && n > 0 && n < (int)sizeof state && plat_file_write_atomic(path, state, (size_t)n);
    rt_log("vk: old AMD driver %s: notice shown for %.1f s; the player chose %s; %s", OD.version,
           (plat_now_ms() - t0) / 1000.0,
           choice == 1 ? (opened ? "to open AMD's driver page" : "to open AMD's driver page, which did not open")
                       : "to go on",
           saved ? "not shown again for this driver version (" ADA_STATE_FILE ")"
                 : "it could not be recorded (" ADA_STATE_FILE "), so it shows again at the next start");
}
