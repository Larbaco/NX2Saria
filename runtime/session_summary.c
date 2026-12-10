#include <stdio.h>
#include <string.h>

#include "cfg.h"
#include "dispatch.h"
#include "host.h"
#include "log_privacy.h"
#include "log_stall.h"
#include "platform/platform.h"
#include "session_summary.h"
#include "suspend_track.h"
#include "sysinfo.h"

__attribute__((weak)) int vk_caps_gpu(SsGpu *out) { (void)out; return 0; }
__attribute__((weak)) int gfx_shader_prewarm_stats(int64_t *ms, int64_t *translated) { (void)ms, (void)translated; return 0; }
__attribute__((weak)) int vk_pipeline_boot_stats(int64_t *built, int64_t *ms) { (void)built, (void)ms; return 0; }
__attribute__((weak)) int wide_picture_known(unsigned *w, unsigned *h) { (void)w, (void)h; return 0; }
__attribute__((weak)) int rt_patches_on(const char **names, int cap) { (void)names, (void)cap; return -1; }
__attribute__((weak)) int vk_mesh_path_tokens(const char **path, const char **reason) { (void)path, (void)reason; return 0; }
__attribute__((weak)) int vk_replay_pipe_effective(void) { return -1; }
__attribute__((weak)) int mods_in_use(int *count, int *code) { (void)count, (void)code; return 0; }

#define FILE_NAME "session-summary.json"
#define HEADER_NAME "session-start.json"
#define HEADER_LINES 8

static volatile int32_t armed, written;
static uint64_t start_ns;
static char path[PLAT_PATH_MAX * 3 + 32], header_path[PLAT_PATH_MAX * 3 + 32];
static PlatMutex header_lock = PLAT_MUTEX_INIT;
static int header_lines;
static char version[64], game_version[16], os_name[256], cpu_name[128];
static int64_t cpu_threads = -1, ram_mb = -1;
static int wine = -1;
static SuspendTrack susp;

void session_summary_start(void) {
    start_ns = plat_now_ns();
    const char *clocks = NULL;
    uint64_t asleep = plat_suspended_ns(&clocks);
    st_start(&susp, start_ns, asleep, asleep != PLAT_SUSPENDED_NONE);
    if (susp.on)
        rt_log("telemetry: sleep counter on: the time the system is suspended is read from %s; a resume is a jump of "
               "more than %d s", clocks ? clocks : "the system clocks", (int)(SUSPEND_GAP_NS / 1000000000ull));
    else
        rt_log("telemetry: sleep counter off: %s", clocks && strncmp(clocks, "none", 4) == 0
                   ? "the system has no clock for it" : "the system clocks could not be read");
    const char *log = rt_log_path();
    char exe[PLAT_PATH_MAX * 3];
    int beside_exe = 0;
    if (!log && plat_exe_path(exe, sizeof exe) && strlen(exe) < sizeof path - sizeof FILE_NAME - 8)
        log = exe, beside_exe = 1;
    if (log && strlen(log) < sizeof path - sizeof FILE_NAME - 8) {
        snprintf(path, sizeof path, "%s", log);
        char *s = strrchr(path, '\\'), *f = strrchr(path, '/');
        if (f > s) s = f;
        if (s && beside_exe) {
            snprintf(s, sizeof path - (size_t)(s - path), "/logs");
            plat_file_mkdir_p(path);
            s += 5;
            *s = '/';
        }
        if (s) snprintf(s + 1, sizeof path - (size_t)(s + 1 - path), "%s", FILE_NAME);
        else path[0] = 0;
    }
    if (path[0]) {
        size_t dir = strlen(path) - (sizeof FILE_NAME - 1);
        snprintf(header_path, sizeof header_path, "%.*s%s", (int)dir, path, HEADER_NAME);
        plat_file_delete(path);
        plat_file_delete(header_path);
    }
    snprintf(version, sizeof version, "%.*s", (int)strcspn(rt_port_version, "+"), rt_port_version);
    snprintf(game_version, sizeof game_version, "%d.%d.%d", rt_game_version / 100, rt_game_version / 10 % 10,
             rt_game_version % 10);
    char raw[256];
    if (plat_os_version(raw, sizeof raw)) ss_os_name(raw, os_name, sizeof os_name);
#ifdef _WIN32
    wine = plat_is_wine() != 0;
#else
    wine = 0;
#endif
    sysinfo_cpu_name(cpu_name, sizeof cpu_name);
    unsigned n = plat_cpu_count();
    cpu_threads = n ? (int64_t)n : -1;
    float used, total, proc;
    plat_mem_info(&used, &total, &proc);
    ram_mb = total > 0 ? (int64_t)total : -1;
    (void)cfg_preset_custom();
    __atomic_store_n(&armed, 1, __ATOMIC_RELEASE);
    if (path[0])
        rt_log("telemetry: a session summary goes to logs/%s at the end; the game sends nothing (the launcher sends it "
               "only while session reports are on)", FILE_NAME);
    else
        rt_log("telemetry: no session summary this run: no folder for it");
    session_summary_header("start");
}

void session_summary_tick(uint64_t now_ns) {
    if (!st_due(&susp, now_ns)) return;
    uint64_t asleep = plat_suspended_ns(NULL);
    uint64_t gap = st_sample(&susp, now_ns, asleep, asleep != PLAT_SUSPENDED_NONE);
    if (!gap) return;
    if (st_line_due(&susp))
        rt_log("telemetry: the system resumed after %llu s asleep (resume %u of this session%s)",
               (unsigned long long)((gap + 500000000ull) / 1000000000ull), susp.resumes,
               susp.resumes == SUSPEND_LINES ? "; later ones are only counted" : "");
}

static const char *setting(const char *key, char *out, size_t cap) {
    const CfgMeta *m = cfg_meta(key);
    if (!m) return NULL;
    char name[64];
    snprintf(name, sizeof name, "NX2SARIA_%s", key);
    return ss_setting(cfg_value(name), m->values, out, cap);
}

static const char *priv(const char *s, char *out, size_t cap) { return s && *s ? log_privacy_str_always(s, out, cap) : NULL; }

typedef struct {
    char json[8192], fatal[1024], os_p[256], cpu_p[256], gpu_p[256], drv_p[288];
    char out_v[40], scale_v[40], aspect_v[40], picture_v[40], up_v[40], taa_v[40], dlss_v[40], fg_v[40], fps_v[40],
        present_v[40];
    SsGpu gpu;
    const char *patch_names[96];
} Gathered;

static int gather(SessionSummary *ps, Gathered *g, const char *end, int whole) {
    SessionSummary s = {
        .version = version, .game_version = game_version,
#ifdef _WIN32
        .os_family = "windows",
#else
        .os_family = "linux",
#endif
        .wine = wine, .cpu_threads = cpu_threads, .ram_mb = ram_mb, .end = end,
        .suspended_s = -1, .gpu_vendor = -1, .gpu_device = -1, .vram_mb = -1, .fps_limit = -1, .replay_pipe = -1,
        .shader_prewarm_ms = -1, .shaders_translated = -1, .pipelines_built = -1, .pipeline_build_ms = -1,
        .n_patches = -1, .mods_count = -1, .mods_code = -1,
    };
    s.patches = g->patch_names;
    s.n_patches = rt_patches_on(g->patch_names, (int)(sizeof g->patch_names / sizeof *g->patch_names));
    int mods_n, mods_c;
    if (mods_in_use(&mods_n, &mods_c)) s.mods_count = mods_n, s.mods_code = mods_c;
    s.os_name = priv(os_name, g->os_p, sizeof g->os_p);
    s.cpu_name = priv(cpu_name, g->cpu_p, sizeof g->cpu_p);
    int gpu_known = vk_caps_gpu(&g->gpu);
    if (gpu_known) {
        s.gpu_name = priv(g->gpu.name, g->gpu_p, sizeof g->gpu_p);
        s.gpu_driver = priv(g->gpu.driver, g->drv_p, sizeof g->drv_p);
        s.gpu_vendor = g->gpu.vendor, s.gpu_device = g->gpu.device;
        s.vram_mb = g->gpu.vram_mb ? (int64_t)g->gpu.vram_mb : -1;
    }
    s.output = setting("OUTPUT_RES", g->out_v, sizeof g->out_v);
    s.render_scale = setting("RENDER_SCALE", g->scale_v, sizeof g->scale_v);
    s.fullscreen = cfg_meta("FULLSCREEN") ? cfg_bool("NX2SARIA_FULLSCREEN") : -1;
    s.game_aspect = setting("GAME_ASPECT", g->aspect_v, sizeof g->aspect_v);
    unsigned pw, ph;
    if (wide_picture_known(&pw, &ph)) {
        snprintf(g->picture_v, sizeof g->picture_v, "%ux%u", pw, ph);
        s.picture = g->picture_v;
    }
    int tier = cfg_preset_in_use();
    if (tier >= 0) s.preset = cfg_preset_custom() ? "custom" : cfg_preset_name(tier);
    s.upscaler = setting("UPSCALER", g->up_v, sizeof g->up_v);
    s.taa = setting("TAA", g->taa_v, sizeof g->taa_v);
    s.dlss = setting("DLSS", g->dlss_v, sizeof g->dlss_v);
    s.framegen = setting("FRAMEGEN", g->fg_v, sizeof g->fg_v);
    s.vk_present = setting("VK_PRESENT", g->present_v, sizeof g->present_v);
    const char *fps = setting("FPS_LIMIT", g->fps_v, sizeof g->fps_v);
    if (fps && fps[0] >= '0' && fps[0] <= '9') {
        int64_t v = 0;
        for (const char *p = fps; *p >= '0' && *p <= '9' && v < 100000; p++) v = v * 10 + (*p - '0');
        s.fps_limit = v;
    }
    vk_mesh_path_tokens(&s.mesh_path, &s.mesh_reason);
    s.replay_pipe = vk_replay_pipe_effective();
    if (!whole) {
        s.duration_s = -1, s.frames = -1;
    } else {
        uint64_t asleep = plat_suspended_ns(NULL);
        s.suspended_s = st_total_s(&susp, asleep, asleep != PLAT_SUSPENDED_NONE);
        uint64_t now = plat_now_ns();
        s.duration_s = now > start_ns ? (int64_t)((now - start_ns + 500000000ull) / 1000000000ull) : 0;
        PerfSession pf;
        if (perf_session_stats(&pf)) {
            s.frames = (int64_t)pf.frames;
            s.has_frametime = 1;
            s.fps_mean = pf.fps_mean, s.fps_low_1pct = pf.fps_low_1pct, s.worst_ms = pf.worst_ms;
            s.over_25ms = (int64_t)pf.over25, s.over_100ms = (int64_t)pf.over100;
        }
    }
    gfx_shader_prewarm_stats(&s.shader_prewarm_ms, &s.shaders_translated);
    vk_pipeline_boot_stats(&s.pipelines_built, &s.pipeline_build_ms);
    *ps = s;
    return gpu_known;
}

void session_summary_header(const char *at) {
    if (!__atomic_load_n(&armed, __ATOMIC_ACQUIRE) || __atomic_load_n(&written, __ATOMIC_ACQUIRE) || !header_path[0])
        return;
    static Gathered g;
    SessionSummary s;
    plat_mutex_lock(&header_lock);
    int gpu = gather(&s, &g, "running", 0);
    int startup = s.pipeline_build_ms >= 0 || s.shader_prewarm_ms >= 0;
    int n = ss_format(&s, g.json, sizeof g.json);
    int ok = n >= 0 && plat_file_write_atomic(header_path, g.json, (size_t)n);
    int line = header_lines++;
    plat_mutex_unlock(&header_lock);
    if (line < HEADER_LINES && ok)
        rt_log("telemetry: session header written to logs/%s at %s (%d bytes; gpu %s; startup %s)", HEADER_NAME, at, n,
               gpu ? "known" : "not yet known", startup ? "known" : "not yet known");
    else if (line < HEADER_LINES)
        rt_log("telemetry: session header not written at %s: %s", at,
               n < 0 ? "it does not fit its buffer" : "the file could not be written");
    if (line == HEADER_LINES - 1)
        rt_log("telemetry: session header: %d writes logged; later ones are not", HEADER_LINES);
}

static void write_summary(const char *end, const char *fatal_line) {
    if (!__atomic_load_n(&armed, __ATOMIC_ACQUIRE) || plat_xchg32(&written, 1)) return;
    static Gathered g;
    SessionSummary s;
    gather(&s, &g, end, 1);
    if (fatal_line) {
        const char *f = priv(fatal_line, g.fatal, sizeof g.fatal);
        s.fatal = f ? f : "";
    }
    if (!path[0]) {
        rt_log("telemetry: session summary not written: no folder for it");
        return;
    }
    int n = ss_format(&s, g.json, sizeof g.json);
    if (n < 0) {
        rt_log("telemetry: session summary not written: it does not fit its buffer");
        return;
    }
    if (!plat_file_write_atomic(path, g.json, (size_t)n)) {
        rt_log("telemetry: session summary not written: the file could not be written");
        return;
    }
    char asleep[24];
    if (s.suspended_s >= 0) snprintf(asleep, sizeof asleep, "%lld s", (long long)s.suspended_s);
    else snprintf(asleep, sizeof asleep, "unknown");
    rt_log("telemetry: session summary written to logs/%s (%d bytes, end %s; mesh %s, reason %s; replay_pipe %lld; "
           "asleep %s, %u resumes)",
           FILE_NAME, n, end, s.mesh_path ? s.mesh_path : "unknown", s.mesh_reason ? s.mesh_reason : "unknown",
           (long long)s.replay_pipe, asleep, susp.resumes);
}

void session_summary_exit(void) { write_summary("normal", NULL); }

void session_summary_age_line(void) {
    char at[16], line[160];
    log_stamp(at, sizeof at, 0);
    int64_t age = -1, asleep = -1;
    if (__atomic_load_n(&armed, __ATOMIC_ACQUIRE)) {
        uint64_t now = plat_now_ns(), slept = plat_suspended_ns(NULL);
        age = now > start_ns ? (int64_t)((now - start_ns + 500000000ull) / 1000000000ull) : 0;
        asleep = st_total_s(&susp, slept, slept != PLAT_SUSPENDED_NONE);
    }
    ss_age_line(line, sizeof line, at, age, asleep);
    rt_log("%s", line);
}

void session_summary_fatal(int code, const char *line) {
    write_summary(code == RT_LOST_EXIT ? "device_lost" : "fatal", line ? line : "");
}
