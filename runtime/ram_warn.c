#include <stdio.h>
#include <string.h>

#include "cfg.h"
#include "host.h"
#include "mem_budget.h"
#include "platform/platform.h"
#include "ram_warn.h"

#define SAMPLE_S(n) ((int)((n) * (MEM_BUDGET_PERIOD_MS / 1000)))

#ifndef RAM_WARN_SCREEN
#ifdef _WIN32
#define RAM_WARN_SCREEN 1
#else
#define RAM_WARN_SCREEN 0
#endif
#endif

static struct {
    PlatMutex lock;
    VramWarn w;
    int on, screen;
    volatile int32_t due;
    uint64_t used_mb, limit_mb, peak_mb;
    uint32_t free_pm;
    char what[300];
    VramWait wait;
    int lines;
} R = {.lock = PLAT_MUTEX_INIT};

static const char *const wait_names[VRAM_WAIT_REASONS] = {
    "", "the settings menu is open", "a movie plays", "the game is not in play yet (title screen or file menu)",
    "the game's pause or system menu is open", "a loading screen is up", "another notice is up"};

static const char *line_take(void) {
    if (R.lines >= RAM_WARN_LINES) return NULL;
    return ++R.lines == RAM_WARN_LINES ? "; the last such line of this session" : "";
}

void ram_warn_start(void) {
    R.on = cfg_bool("NX2SARIA_RAM_WARNING");
    R.screen = RAM_WARN_SCREEN;
    if (!R.on) {
        rt_log("ram_warn: off (ram_warning = 0): no notice when the system memory runs out");
        return;
    }
    if (R.screen)
        rt_log("ram_warn: on (ram_warning = 1): a notice on screen once the system memory was critical for %d of the "
               "last %d s, at most %d a session, %d s apart; ram_warning = 0 turns it off",
               SAMPLE_S(VRAM_WARN_HOLD), SAMPLE_S(VRAM_WARN_WINDOW), VRAM_WARN_MAX, VRAM_WARN_GAP_MS / 1000);
    else
        rt_log("ram_warn: on (ram_warning = 1), log only on this system: a line once the system memory was critical "
               "for %d of the last %d s", SAMPLE_S(VRAM_WARN_HOLD), SAMPLE_S(VRAM_WARN_WINDOW));
}

void ram_warn_sample(int critical, uint64_t used_mb, uint64_t limit_mb, uint32_t free_pm, const char *what) {
    if (!R.on) return;
    uint64_t now = plat_now_ms();
    plat_mutex_lock(&R.lock);
    if (critical) {
        R.used_mb = used_mb, R.limit_mb = limit_mb, R.free_pm = free_pm;
        snprintf(R.what, sizeof R.what, "%s", what ? what : "");
        if (!R.w.active || used_mb > R.peak_mb) R.peak_mb = used_mb;
    }
    int ev = vram_warn_step(&R.w, now, critical);
    const char *last;
    if (ev == VRAM_WARN_DUE && !R.screen) {
        vram_warn_mark(&R.w, now);
        if ((last = line_take()))
            rt_log("ram_warn: system memory critical for %d of the last %d s (%s, %.1f%% free): the game may stop with "
                   "an out-of-memory error; no notice on this system%s",
                   SAMPLE_S(vram_warn_count(&R.w)), SAMPLE_S(VRAM_WARN_WINDOW), R.what, R.free_pm / 10.0, last);
    }
    __atomic_store_n(&R.due, R.w.due, __ATOMIC_RELEASE);
    if (ev == VRAM_WARN_OVER) {
        R.wait = (VramWait){0};
        if ((last = line_take()))
            rt_log("ram_warn: system memory not critical for %d s (now %llu of %llu MiB in use): the stretch lasted "
                   "%llu s, %d s of them critical, at most %llu of %llu MiB in use; %d of %d notices %s this session%s",
                   SAMPLE_S(VRAM_WARN_WINDOW), (unsigned long long)used_mb, (unsigned long long)limit_mb,
                   (unsigned long long)((now - R.w.since_ms) / 1000), SAMPLE_S(R.w.critical),
                   (unsigned long long)R.peak_mb, (unsigned long long)R.limit_mb, R.w.shown, VRAM_WARN_MAX,
                   R.screen ? "shown" : "logged", last);
    } else if (ev == VRAM_WARN_SPENT && (last = line_take())) {
        rt_log("ram_warn: system memory critical for %d of the last %d s again (%s, %.1f%% free): no notice, the "
               "session's %d were given%s",
               SAMPLE_S(vram_warn_count(&R.w)), SAMPLE_S(VRAM_WARN_WINDOW), R.what, R.free_pm / 10.0, VRAM_WARN_MAX,
               last);
    }
    plat_mutex_unlock(&R.lock);
}

int ram_warn_due(void) {
    if (!__atomic_load_n(&R.due, __ATOMIC_ACQUIRE)) return 0;
    plat_mutex_lock(&R.lock);
    int due = R.w.due;
    plat_mutex_unlock(&R.lock);
    return due;
}

void ram_warn_waits(int reason) {
    if (reason <= VRAM_WAIT_NONE || reason >= VRAM_WAIT_REASONS) return;
    plat_mutex_lock(&R.lock);
    const char *last;
    if (R.w.due && vram_warn_wait_step(&R.wait, reason) && (last = line_take()))
        rt_log("ram_warn: notice %d of %d due (system memory critical for %d of the last %d s, %s), waits: %s%s",
               R.w.shown + 1, VRAM_WARN_MAX, SAMPLE_S(vram_warn_count(&R.w)), SAMPLE_S(VRAM_WARN_WINDOW), R.what,
               wait_names[reason], last);
    plat_mutex_unlock(&R.lock);
}

void ram_warn_shown(void) {
    uint64_t now = plat_now_ms();
    plat_mutex_lock(&R.lock);
    if (R.w.due) {
        vram_warn_mark(&R.w, now);
        R.wait = (VramWait){0};
        __atomic_store_n(&R.due, 0, __ATOMIC_RELEASE);
        rt_log("ram_warn: notice %d of %d shown: system memory critical for %d of the last %d s (%s, %.1f%% free)",
               R.w.shown, VRAM_WARN_MAX, SAMPLE_S(vram_warn_count(&R.w)), SAMPLE_S(VRAM_WARN_WINDOW), R.what,
               R.free_pm / 10.0);
    }
    plat_mutex_unlock(&R.lock);
}

int ram_warn_shown_count(void) {
    plat_mutex_lock(&R.lock);
    int n = R.w.shown;
    plat_mutex_unlock(&R.lock);
    return n;
}
