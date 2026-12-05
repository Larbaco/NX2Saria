#include <stdio.h>

#include "cfg.h"
#include "host.h"
#include "mem_budget.h"
#include "platform/platform.h"
#include "vk.h"
#include "ram_warn.h"
#include "vram_warn.h"

static struct {
    PlatOnce once;
    PlatMutex vram_lock;
    int vram_on;
    uint64_t test_mb[MEM_SIDES];
    volatile int32_t level[MEM_SIDES];
    volatile int32_t known[MEM_SIDES];
    volatile uint32_t free_pm[MEM_SIDES];
    volatile uint64_t vram_used_mb, vram_limit_mb;
} B = {PLAT_ONCE_INIT, PLAT_MUTEX_INIT, 0, {0, 0}, {MEM_NORMAL, MEM_NORMAL}, {0, 0}, {0, 0}};

static const char *const side_name[MEM_SIDES] = {"video memory", "system memory"};

static int sample_vram(MemRoom *r, char *what, size_t cap, uint64_t *used_mb, uint64_t *limit_mb, uint64_t *uma_driver_mb) {
    uint64_t used = 0, budget = 0;
    int exact = 0, ok = 0;
    plat_mutex_lock(&B.vram_lock);
    if (B.vram_on) ok = vk_mem_vram(&used, &budget, &exact);
    uint64_t dused = 0, dbudget = 0;
    int dexact = 0, uma = ok && vk_mem_vram_driver(&dused, &dbudget, &dexact) && budget < dbudget;
    plat_mutex_unlock(&B.vram_lock);
    if (!ok || !budget) return 0;
    uint64_t u = used >> 20, l = budget >> 20, t = B.test_mb[MEM_VRAM];
    if (t && t < l) l = t;
    *r = mem_room(u, l);
    *used_mb = u, *limit_mb = l, *uma_driver_mb = uma && !t ? dbudget >> 20 : 0;
    snprintf(what, cap, "%llu of %llu MiB in use%s%s%s", (unsigned long long)u, (unsigned long long)l,
             exact ? "" : ", the allocator's own estimate", uma ? ", the UMA budget: within the system's free memory" : "",
             t ? ", MEM_BUDGET_TEST_VRAM_MB" : "");
    return 1;
}

static int sample_ram(MemRoom *r, char *what, size_t cap, uint64_t *used_mb, uint64_t *limit_mb, MemRoom *commit) {
    double proc, used, limit;
    float pused, ptotal, pws;
    plat_commit_info(&proc, &used, &limit);
    plat_mem_info(&pused, &ptotal, &pws);
    uint64_t t = B.test_mb[MEM_RAM];
    if (t) {
        if (proc < 0) return 0;
        *r = mem_room((uint64_t)proc, t);
        *commit = *r;
        *used_mb = (uint64_t)proc, *limit_mb = t;
        snprintf(what, cap, "this process's commit %.0f of %llu MiB, MEM_BUDGET_TEST_RAM_MB", proc, (unsigned long long)t);
        return 1;
    }
    int have_c = used >= 0 && limit > 0, have_p = pused >= 0 && ptotal > 0;
    if (!have_c && !have_p) return 0;
    MemRoom none = {1000, UINT64_MAX};
    MemRoom c = have_c ? mem_room((uint64_t)used, (uint64_t)limit) : none;
    MemRoom p = have_p ? mem_room((uint64_t)pused, (uint64_t)ptotal) : none;
    *r = mem_room_min(c, p);
    *commit = c;
    *used_mb = have_c ? (uint64_t)used : 0, *limit_mb = have_c ? (uint64_t)limit : 0;
    snprintf(what, cap, "commit %.0f of %.0f MiB, physical memory %.0f of %.0f MiB in use", used, limit, (double)pused,
             (double)ptotal);
    return 1;
}

static void budget_main(void *arg) {
    (void)arg;
    int commit_level = MEM_ROOMY, uma_crit = 0, uma_lines = 0;
    uint64_t uma_used = 0, uma_limit = 0;
    for (;;) {
        for (int side = 0; side < MEM_SIDES; side++) {
            MemRoom r, commit = {1000, UINT64_MAX};
            char what[200];
            uint64_t used_mb = 0, limit_mb = 0, uma_driver_mb = 0;
            if (!(side == MEM_VRAM ? sample_vram(&r, what, sizeof what, &used_mb, &limit_mb, &uma_driver_mb)
                                   : sample_ram(&r, what, sizeof what, &used_mb, &limit_mb, &commit)))
                continue;
            int known = __atomic_load_n(&B.known[side], __ATOMIC_RELAXED), was = B.level[side];
            int now = mem_level_next(known ? was : MEM_ROOMY, r);
            __atomic_store_n(&B.free_pm[side], r.free_pm, __ATOMIC_RELAXED);
            __atomic_store_n(&B.level[side], now, __ATOMIC_RELAXED);
            __atomic_store_n(&B.known[side], 1, __ATOMIC_RELEASE);
            if (!known || now != was) {
                char from[32] = "";
                if (known) snprintf(from, sizeof from, ", was %s", mem_level_name[was]);
                rt_log("mem_budget: %s %s, %.1f%% free (%s%s)", side_name[side], mem_level_name[now], r.free_pm / 10.0,
                       what, from);
            }
            if (side == MEM_VRAM) {
                __atomic_store_n(&B.vram_used_mb, used_mb, __ATOMIC_RELAXED);
                __atomic_store_n(&B.vram_limit_mb, limit_mb, __ATOMIC_RELAXED);
            }
            if (side == MEM_VRAM) {
                int route = mem_notice_route(now, uma_driver_mb != 0, MEM_ROOMY), crit = (route & MEM_NOTICE_UMA) != 0;
                if (crit && !uma_crit && uma_lines < MEM_UMA_NOTICE_LINES)
                    rt_log("mem_budget: video memory critical at the UMA budget (%llu of %llu MiB in use, the driver's "
                           "budget %llu MiB): the system memory is what is short, so the system memory notice "
                           "(ram_warning) counts it, not the video memory one%s",
                           (unsigned long long)used_mb, (unsigned long long)limit_mb, (unsigned long long)uma_driver_mb,
                           ++uma_lines == MEM_UMA_NOTICE_LINES ? "; the last such line of this session" : "");
                uma_crit = crit, uma_used = used_mb, uma_limit = limit_mb;
                vram_warn_sample((route & MEM_NOTICE_VRAM) != 0, used_mb, limit_mb, r.free_pm);
            } else {
                commit_level = limit_mb ? mem_level_next(commit_level, commit) : MEM_ROOMY;
                int route = mem_notice_route(uma_crit ? MEM_CRITICAL : MEM_ROOMY, uma_crit, commit_level);
                char why[300];
                if (route & MEM_NOTICE_UMA)
                    snprintf(why, sizeof why, "%s; video memory %llu of %llu MiB at the UMA budget", what,
                             (unsigned long long)uma_used, (unsigned long long)uma_limit);
                ram_warn_sample((route & MEM_NOTICE_RAM) != 0, used_mb, limit_mb, commit.free_pm,
                                route & MEM_NOTICE_UMA ? why : what);
            }
        }
        plat_sleep_ms(MEM_BUDGET_PERIOD_MS);
    }
}

static void budget_start(void *arg) {
    (void)arg;
    int tv = cfg_int("NX2SARIA_MEM_BUDGET_TEST_VRAM_MB"), tr = cfg_int("NX2SARIA_MEM_BUDGET_TEST_RAM_MB");
    B.test_mb[MEM_VRAM] = tv > 0 ? (uint64_t)tv : 0, B.test_mb[MEM_RAM] = tr > 0 ? (uint64_t)tr : 0;
    if (B.test_mb[MEM_VRAM] || B.test_mb[MEM_RAM])
        rt_log("mem_budget: a test pretends a smaller budget (video memory %llu MiB, system memory %llu MiB; 0: as it is): "
               "the levels follow it, the texture cache's own rules do not", (unsigned long long)B.test_mb[MEM_VRAM],
               (unsigned long long)B.test_mb[MEM_RAM]);
    vram_warn_start();
    ram_warn_start();
    if (!plat_thread_spawn(budget_main, NULL, "mem budget", 0))
        rt_log("mem_budget: cannot start its thread; every level stays normal");
}

void mem_budget_vram(int on) {
    plat_mutex_lock(&B.vram_lock);
    B.vram_on = on;
    plat_mutex_unlock(&B.vram_lock);
    if (on) plat_once(&B.once, budget_start, NULL);
}

int mem_budget_level(int side) {
    if (side < 0 || side >= MEM_SIDES) return MEM_NORMAL;
    return __atomic_load_n(&B.level[side], __ATOMIC_RELAXED);
}

int mem_budget_vram_mb(uint64_t *used_mb, uint64_t *limit_mb) {
    if (!__atomic_load_n(&B.known[MEM_VRAM], __ATOMIC_ACQUIRE)) return 0;
    *used_mb = __atomic_load_n(&B.vram_used_mb, __ATOMIC_RELAXED);
    *limit_mb = __atomic_load_n(&B.vram_limit_mb, __ATOMIC_RELAXED);
    return *limit_mb != 0;
}

void mem_budget_text(char *out, unsigned cap) {
    size_t k = 0;
    if (cap) out[0] = 0;
    for (int side = 0; side < MEM_SIDES && k < cap; side++) {
        int n;
        if (__atomic_load_n(&B.known[side], __ATOMIC_ACQUIRE))
            n = snprintf(out + k, cap - k, "%s%s %s (%.1f%% free)", side ? ", " : "", side_name[side],
                         mem_level_name[__atomic_load_n(&B.level[side], __ATOMIC_RELAXED)],
                         __atomic_load_n(&B.free_pm[side], __ATOMIC_RELAXED) / 10.0);
        else n = snprintf(out + k, cap - k, "%s%s not sampled yet", side ? ", " : "", side_name[side]);
        if (n < 0) break;
        k += (size_t)n;
    }
}
