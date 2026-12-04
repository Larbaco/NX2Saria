#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "cfg.h"
#include "host.h"
#include "mods.h"
#include "platform/platform.h"

#define TITLE "0400486024DEC000"
#define MAX_MODS 512

static ModInfo *mods;
static int nmods;
static int scanned;
static char dir[2048];
static char start_order[MAX_MODS][256];

#define MOD_DEPTH 32
typedef struct { const char *path; int found, depth; } HasFile;
static int has_file_cb(const char *name, int kind, uint64_t size, void *ctx);
static int has_file_at(const char *path, int depth) {
    HasFile c = {path, 0, depth};
    plat_fs_list(path, has_file_cb, &c);
    return c.found;
}
static int has_file(const char *path) { return has_file_at(path, 0); }
static int has_file_cb(const char *name, int kind, uint64_t size, void *ctx) {
    (void)size;
    HasFile *c = ctx;
    if (kind == PLAT_FS_FILE) {
        c->found = 1;
    } else if (kind == PLAT_FS_DIR && c->depth < MOD_DEPTH) {
        char sub[2100];
        if (snprintf(sub, sizeof sub, "%s/%s", c->path, name) < (int)sizeof sub) c->found = has_file_at(sub, c->depth + 1);
    }
    return !c->found;
}

static void find_root(const char *mod, const char *part, char *out, size_t cap);
static int holds_parts(const char *path) {
    static const char *const parts[] = {"romfs", "romfslite", "exefs", "cheats"};
    char out[2100];
    for (size_t i = 0; i < sizeof parts / sizeof *parts; i++) {
        find_root(path, parts[i], out, sizeof out);
        if (out[0]) return 1;
    }
    return 0;
}

static void find_root(const char *mod, const char *part, char *out, size_t cap) {
    static const char *const forms[] = {"%s/%s", "%s/atmosphere/contents/" TITLE "/%s", "%s/contents/" TITLE "/%s",
                                        "%s/" TITLE "/%s"};
    for (size_t i = 0; i < sizeof forms / sizeof *forms; i++) {
        if (snprintf(out, cap, forms[i], mod, part) < (int)cap && plat_dir_exists(out)) return;
    }
    out[0] = 0;
}

static int ends_with_ci(const char *s, const char *tail) {
    size_t n = strlen(s), t = strlen(tail);
    return n >= t && !strcasecmp(s + n - t, tail);
}

static int exefs_cb(const char *name, int kind, uint64_t size, void *ctx) {
    (void)size;
    int *k = ctx;
    if (kind != PLAT_FS_FILE) return 1;
    if (ends_with_ci(name, ".ips") || ends_with_ci(name, ".pchtxt")) *k |= MOD_EXEFS;
    else if (!strcasecmp(name, "main")) *k |= MOD_SUBSDK | MOD_MAIN;
    else if (strlen(name) == 7 && !strncasecmp(name, "subsdk", 6) && isdigit((unsigned char)name[6])) *k |= MOD_SUBSDK;
    return 1;
}

static int cheats_cb(const char *name, int kind, uint64_t size, void *ctx) {
    (void)size;
    if (kind == PLAT_FS_FILE && ends_with_ci(name, ".txt")) *(int *)ctx |= MOD_CHEATS;
    return 1;
}

static int listed(const char *list, const char *name) {
    size_t n = strlen(name);
    for (const char *p = list; p && *p;) {
        const char *bar = strchr(p, '|');
        size_t len = bar ? (size_t)(bar - p) : strlen(p);
        if (len == n && !memcmp(p, name, n)) return 1;
        p = bar ? bar + 1 : NULL;
    }
    return 0;
}

static int list_pos(const char *list, const char *name) {
    size_t n = strlen(name);
    int k = 0;
    for (const char *p = list; p && *p; k++) {
        const char *bar = strchr(p, '|');
        size_t len = bar ? (size_t)(bar - p) : strlen(p);
        if (len == n && !memcmp(p, name, n)) return k;
        p = bar ? bar + 1 : NULL;
    }
    return -1;
}

static const char *order_list;
static int by_order(const void *a, const void *b) {
    const ModInfo *x = a, *y = b;
    int px = list_pos(order_list, x->name), py = list_pos(order_list, y->name);
    if (px >= 0 && py >= 0) return px - py;
    if (px >= 0 || py >= 0) return px >= 0 ? -1 : 1;
    return strcmp(x->name, y->name);
}

static const char *problem_name(ModProblem p) {
    switch (p) {
    case MOD_EMPTY: return "empty";
    case MOD_PLUGIN: return "has a code module the port cannot run; the whole mod stays off";
    case MOD_PLUGIN_LATER: return "its code module waits for a rebuild of the game code; the whole mod stays off";
    case MOD_PLUGIN_FAILED: return "its code stopped the game last time (the log of that session says where); the whole mod stays off this time";
    case MOD_EXEFS_LATER: return "ExeFS patches wait for a rebuild of the game code; the whole mod stays off";
    case MOD_EXEFS_UNSUPPORTED: return "an ExeFS patch file cannot be applied; the whole mod stays off";
    case MOD_EXEFS_OTHER: return "its ExeFS patches are for another game version";
    case MOD_BAD_NAME: return "its folder name holds '|', which the order list uses; rename the folder";
    default: return "ok";
    }
}

static uint32_t fnv(const void *p, size_t n) {
    uint32_t h = 0x811C9DC5u;
    for (size_t i = 0; i < n; i++) h = (h ^ ((const uint8_t *)p)[i]) * 0x01000193u;
    return h;
}

const char *mods_main_build_id(void) {
    static char bid[65];
    static int read;
    if (read) return bid;
    read = 1;
    char path[2100];
    snprintf(path, sizeof path, "%s/main", rt_config()->exefs);
    PlatFile *f = plat_file_open(path);
    uint8_t head[0x60];
    int ok = f && plat_file_pread(f, head, sizeof head, 0) == sizeof head && !memcmp(head, "NSO0", 4);
    if (f) plat_file_close(f);
    for (int i = 0; ok && i < 32; i++) snprintf(bid + 2 * i, 3, "%02x", head[0x40 + i]);
    return bid;
}

static int same_build(const char *hex, size_t n) {
    const char *bid = mods_main_build_id();
    if (!*bid) return 1;
    if (!n || n > 64) return 0;
    for (size_t i = 0; i < 64; i++) {
        char c = i < n ? hex[i] : '0';
        if (c >= 'A' && c <= 'F') c = (char)(c - 'A' + 'a');
        if (c != bid[i]) return 0;
    }
    return 1;
}

static int pchtxt_build(const char *data, size_t n, const char **id, size_t *len) {
    int found = 0;
    const char *p = data, *end = data + n;
    if (n >= 3 && !memcmp(p, "\xEF\xBB\xBF", 3)) p += 3;
    while (p < end) {
        const char *eol = memchr(p, '\n', (size_t)(end - p));
        if (!eol) eol = end;
        while (p < eol && isspace((unsigned char)*p)) p++;
        if (eol - p >= 5 && !memcmp(p, "@stop", 5)) break;
        if (eol - p >= 8 && !memcmp(p, "@nsobid-", 8)) {
            const char *h = p + 8, *t = h;
            while (t < eol && isxdigit((unsigned char)*t)) t++;
            const char *rest = t;
            while (rest < eol && isspace((unsigned char)*rest)) rest++;
            int clean = rest == eol || (eol - rest >= 2 && rest[0] == '/' && rest[1] == '/');
            found = 1;
            *id = h;
            *len = clean ? (size_t)(t - h) : 0;
        }
        p = eol + 1;
    }
    return found;
}

static int build_cache_path(const char *file, char *out, size_t cap) {
    if (!plat_exe_path(out, cap)) return 0;
    char *cut = strrchr(out, '/'), *back = strrchr(out, '\\');
    if (back > cut) cut = back;
    if (!cut) return 0;
    return snprintf(cut + 1, cap - (size_t)(cut + 1 - out), "build-cache/%s", file) < (int)(cap - (size_t)(cut + 1 - out));
}

static const char *status_text(const char *file, char **text) {
    if (*text) return *text;
    char path[2100];
    uint64_t n = 0;
    if (build_cache_path(file, path, sizeof path)) *text = (char *)plat_file_read(path, &n);
    if (!*text) *text = calloc(1, 1);
    return *text;
}

static const char *exefs_status(void) {
    static char *text;
    return status_text("exefs.status", &text);
}

static const char *plugins_status(void) {
    static char *text;
    return status_text("plugins.status", &text);
}

static int status_line_in(const char *text, const char *key, const char *content, char *kind, char *over, char *note) {
    char want[20];
    snprintf(want, sizeof want, "%s\t%s\t", key, content);
    for (const char *line = text; *line;) {
        const char *end = strchr(line, '\n');
        size_t len = end ? (size_t)(end - line) : strlen(line);
        if (len > 18 && !memcmp(line, want, 18)) {
            char copy[600];
            size_t rest = len - 18;
            snprintf(copy, sizeof copy, "%.*s", (int)(rest < sizeof copy ? rest : sizeof copy - 1), line + 18);
            char *t1 = strchr(copy, '\t'), *t2 = t1 ? strchr(t1 + 1, '\t') : NULL;
            if (!t1 || !t2) return 0;
            *t1 = *t2 = 0;
            char *r = strchr(t2 + 1, '\r');
            if (r) *r = 0;
            snprintf(kind, 16, "%s", copy);
            snprintf(over, 256, "%s", strcmp(t1 + 1, "-") ? t1 + 1 : "");
            snprintf(note, 256, "%s", t2 + 1);
            return 1;
        }
        line = end ? end + 1 : line + len;
    }
    return 0;
}

static int status_line(const char *key, const char *content, char *kind, char *over, char *note) {
    return status_line_in(exefs_status(), key, content, kind, over, note);
}

typedef struct {
    ModInfo *m;
    const char *folder, *rel;
    int unsupported;
} ExefsWalk;

static int exefs_file_cb(const char *leaf, int kind, uint64_t size, void *ctx) {
    (void)size;
    ExefsWalk *w = ctx;
    ModInfo *m = w->m;
    int ips = ends_with_ci(leaf, ".ips");
    if (kind != PLAT_FS_FILE || (!ips && !ends_with_ci(leaf, ".pchtxt"))) return 1;
    m->kind |= MOD_EXEFS;
    char path[4300], rel[600];
    snprintf(path, sizeof path, "%s/%s", w->folder, leaf);
    snprintf(rel, sizeof rel, "%s/%s/%s", m->name, w->rel, leaf);
    uint64_t n = 0;
    char *data = (char *)plat_file_read(path, &n);
    if (!data) {
        rt_log("mods: %s: cannot read %s", m->name, path);
        return 1;
    }
    int for_main;
    if (ips) {
        for_main = same_build(leaf, strlen(leaf) - 4);
    } else {
        const char *id = NULL;
        size_t len = 0;
        for_main = pchtxt_build(data, (size_t)n, &id, &len) && len && same_build(id, len);
    }
    char key[9], content[9], kind_s[16], over[256], note[256];
    snprintf(key, sizeof key, "%08X", fnv(rel, strlen(rel)));
    snprintf(content, sizeof content, "%08X", fnv(data, (size_t)n));
    free(data);
    if (!for_main) {
        m->other_version++;
        return 1;
    }
    if (!status_line(key, content, kind_s, over, note)) {
        m->pending++;
        m->pending_key = (m->pending_key ^ fnv(key, 8)) * 0x01000193u;
        m->pending_key = (m->pending_key ^ fnv(content, 8)) * 0x01000193u;
        return 1;
    }
    if (!strcmp(kind_s, "unsupported")) {
        if (!w->unsupported) snprintf(m->note, sizeof m->note, "%s: %s", leaf, note);
        w->unsupported = 1;
    } else if (!strcmp(kind_s, "code") && m->nsets < (int)(sizeof m->sets / sizeof *m->sets)) {
        m->sets[m->nsets++] = (uint32_t)strtoul(key, NULL, 16);
        if (*note) rt_log("mods: %s: ExeFS %s/%s: built in (%s)", m->name, w->rel, leaf, note);
        size_t k = strlen(m->overrides);
        if (*over) snprintf(m->overrides + k, sizeof m->overrides - k, "%s%s", k ? "," : "", over);
    } else if (!strcmp(kind_s, "other")) {
        m->other_version++;
    }
    return 1;
}

static int exefs_patches_cb(const char *leaf, int kind, uint64_t size, void *ctx) {
    (void)size;
    ExefsWalk *w = ctx;
    if (kind != PLAT_FS_DIR) return 1;
    char folder[4300], rel[600];
    snprintf(folder, sizeof folder, "%s/%s", w->folder, leaf);
    snprintf(rel, sizeof rel, "atmosphere/exefs_patches/%s", leaf);
    ExefsWalk sub = {w->m, folder, rel, 0};
    plat_fs_list(folder, exefs_file_cb, &sub);
    w->unsupported |= sub.unsupported;
    return 1;
}

static int is_plugin_name(const char *leaf) {
    return strlen(leaf) == 7 && !strncasecmp(leaf, "subsdk", 6) && isdigit((unsigned char)leaf[6]);
}

static void mod_mark_path(const char *mod, char *out, size_t cap) {
    char file[64];
    snprintf(file, sizeof file, "mod-stopped-%08X", fnv(mod, strlen(mod)));
    if (!build_cache_path(file, out, cap)) out[0] = 0;
}

static void plugin_mark_path(const char *name, char *out, size_t cap) {
    char file[64];
    snprintf(file, sizeof file, "plugin-init-%s", name);
    if (!build_cache_path(file, out, cap)) out[0] = 0;
}

typedef struct {
    ModInfo *m;
    const char *rel;
    int refused, failed;
} PluginWalk;

static int plugin_file_cb(const char *leaf, int kind, uint64_t size, void *ctx) {
    (void)size;
    PluginWalk *w = ctx;
    ModInfo *m = w->m;
    if (kind != PLAT_FS_FILE || !is_plugin_name(leaf)) return 1;
    char path[4300], rel[600], key[9], content[9], kind_s[16], name[256], note[256];
    snprintf(path, sizeof path, "%s/%s", m->exefs, leaf);
    snprintf(rel, sizeof rel, "%s/%s/%s", m->name, w->rel, leaf);
    uint64_t n = 0;
    char *data = (char *)plat_file_read(path, &n);
    if (!data) {
        rt_log("mods: %s: cannot read %s", m->name, path);
        return 1;
    }
    snprintf(key, sizeof key, "%08X", fnv(rel, strlen(rel)));
    snprintf(content, sizeof content, "%08X", fnv(data, (size_t)n));
    free(data);
    if (!status_line_in(plugins_status(), key, content, kind_s, name, note)) {
        m->pending++;
        m->pending_key = (m->pending_key ^ fnv(key, 8)) * 0x01000193u;
        m->pending_key = (m->pending_key ^ fnv(content, 8)) * 0x01000193u;
    } else if (strcmp(kind_s, "lifted")) {
        if (!w->refused) snprintf(m->note, sizeof m->note, "%s: %s", leaf, note);
        w->refused = 1;
    } else if (m->nplugins < (int)(sizeof m->plugins / sizeof *m->plugins)) {
        snprintf(m->plugin_files[m->nplugins], sizeof m->plugin_files[0], "%s", leaf);
        snprintf(m->plugins[m->nplugins++], sizeof m->plugins[0], "%s", name);
        char mark[2100];
        plugin_mark_path(name, mark, sizeof mark);
        if (mark[0] && plat_file_exists(mark)) {
            int kept = plat_fs_unlink(mark) != PLAT_FS_OK;
            snprintf(m->note, sizeof m->note, "%s did not finish its DT_INIT last time (the log of that session says "
                     "where it stopped); %s", name, kept ? "its mark cannot be removed, so the mod stays off until it is"
                                                         : "it is tried again at the next start");
            if (kept) rt_log("mods: %s: cannot remove %s; its mod stays off until the file is gone", m->name, mark);
            w->failed = 1;
        } else {
            rt_log("mods: %s: plugin %s built in (%s)", m->name, name, note);
        }
    }
    return 1;
}

static int exefs_check(ModInfo *m, const char *path) {
    ExefsWalk w = {m, m->exefs, m->exefs + strlen(path) + 1, 0};
    if (m->exefs[0]) plat_fs_list(m->exefs, exefs_file_cb, &w);
    char patches[2200];
    snprintf(patches, sizeof patches, "%s/atmosphere/exefs_patches", path);
    ExefsWalk at = {m, patches, "", 0};
    if (plat_dir_exists(patches)) plat_fs_list(patches, exefs_patches_cb, &at);
    return w.unsupported || at.unsupported;
}

#define DEEP_DEPTH 6
#define DEEP_SUBS 32

typedef struct {
    char part[16];
    char subs[DEEP_SUBS][256];
    int nsubs;
} DeepWalk;

static int deep_cb(const char *name, int kind, uint64_t size, void *ctx) {
    (void)size;
    DeepWalk *w = ctx;
    if (kind != PLAT_FS_DIR) return 1;
    static const char *const parts[] = {"romfs", "romfslite", "exefs", "cheats"};
    for (size_t i = 0; i < sizeof parts / sizeof *parts; i++)
        if (!strcasecmp(name, parts[i])) {
            snprintf(w->part, sizeof w->part, "%s", name);
            return 0;
        }
    if (w->nsubs < DEEP_SUBS && strlen(name) < sizeof w->subs[0]) snprintf(w->subs[w->nsubs++], sizeof w->subs[0], "%s", name);
    return 1;
}

static int deep_part(const char *path, char *rel, size_t cap, int depth) {
    DeepWalk *w = calloc(1, sizeof *w);
    if (!w) return 0;
    plat_fs_list(path, deep_cb, w);
    int ok = 0;
    if (w->part[0]) ok = snprintf(rel, cap, "%s", w->part) < (int)cap;
    for (int i = 0; i < w->nsubs && !ok && depth > 1; i++) {
        char sub[2100], below[600];
        if (snprintf(sub, sizeof sub, "%s/%s", path, w->subs[i]) >= (int)sizeof sub) continue;
        if (deep_part(sub, below, sizeof below, depth - 1))
            ok = snprintf(rel, cap, "%s/%s", w->subs[i], below) < (int)cap;
    }
    free(w);
    return ok;
}

typedef struct { const char *disabled, *base; } ScanCtx;
static char lichii[2100];

static int scan_cb(const char *name, int kind, uint64_t size, void *ctx) {
    (void)size;
    const ScanCtx *sc = ctx;
    const char *disabled = sc->disabled;
    if (kind != PLAT_FS_DIR && kind != PLAT_FS_LINK) return 1;
    if (nmods == MAX_MODS) {
        rt_log("mods: more than %d folders in %s; the rest are left out", MAX_MODS, dir);
        return 0;
    }
    ModInfo *m = &mods[nmods];
    memset(m, 0, sizeof *m);
    char path[2100];
    if (snprintf(m->name, sizeof m->name, "%s", name) >= (int)sizeof m->name ||
        snprintf(path, sizeof path, "%s/%s", sc->base, name) >= (int)sizeof path) {
        rt_log("mods: %s: name too long, left out", name);
        return 1;
    }
    if (kind == PLAT_FS_LINK && !plat_dir_exists(path)) return 1;
    if (!strcasecmp(name, TITLE) && sc->base == dir && !holds_parts(path)) {
        snprintf(lichii, sizeof lichii, "%s", path);
        return 1;
    }
    for (int i = 0; i < nmods; i++)
        if (!strcmp(mods[i].name, name)) {
            rt_log("mods: %s: a second folder of this name (%s), left out", name, path);
            return 1;
        }
    find_root(path, "romfs", m->romfs, sizeof m->romfs);
    if (!m->romfs[0]) find_root(path, "romfslite", m->romfs, sizeof m->romfs);
    find_root(path, "exefs", m->exefs, sizeof m->exefs);
    find_root(path, "cheats", m->cheats, sizeof m->cheats);
    if (m->romfs[0] && has_file(m->romfs)) m->kind |= MOD_ROMFS;
    if (m->exefs[0]) plat_fs_list(m->exefs, exefs_cb, &m->kind);
    if (m->cheats[0]) plat_fs_list(m->cheats, cheats_cb, &m->kind);
    int unsupported = exefs_check(m, path);
    PluginWalk pw = {m, m->exefs + strlen(path) + 1, 0, 0};
    uint32_t exefs_pending = m->pending;
    if (m->kind & MOD_SUBSDK) plat_fs_list(m->exefs, plugin_file_cb, &pw);
    char stopped[2100];
    mod_mark_path(m->name, stopped, sizeof stopped);
    if (stopped[0] && plat_file_exists(stopped)) {
        snprintf(m->note, sizeof m->note, "it jumped into its code caves where the build lifted nothing; it is tried "
                 "again at the next start");
        if (plat_fs_unlink(stopped) != PLAT_FS_OK) rt_log("mods: %s: cannot remove %s", m->name, stopped);
        pw.failed = 1;
    }
    m->problem = strchr(m->name, '|')                                ? MOD_BAD_NAME
               : m->kind & MOD_MAIN                                  ? MOD_PLUGIN
               : pw.refused                                          ? MOD_PLUGIN
               : pw.failed                                           ? MOD_PLUGIN_FAILED
               : unsupported                                         ? MOD_EXEFS_UNSUPPORTED
               : m->pending > exefs_pending                          ? MOD_PLUGIN_LATER
               : m->pending                                          ? MOD_EXEFS_LATER
               : m->nsets || m->nplugins || m->kind & (MOD_ROMFS | MOD_CHEATS) ? MOD_OK
               : m->kind & MOD_EXEFS                                 ? MOD_EXEFS_OTHER
                                                                     : MOD_EMPTY;
    if (m->problem == MOD_EMPTY && !m->note[0]) {
        char rel[200];
        if (deep_part(path, rel, sizeof rel, DEEP_DEPTH))
            snprintf(m->note, sizeof m->note, "its files are in %s, deeper than the game looks for them; the "
                     "launcher's Play moves the mods of a title id folder up", rel);
        else
            snprintf(m->note, sizeof m->note, "it holds no romfs, romfslite, exefs or cheats folder");
    }
    if (m->kind & MOD_MAIN && !m->note[0])
        snprintf(m->note, sizeof m->note, "its exefs/main would replace the game's own code, which is lifted ahead of time");
    m->enabled = m->start_enabled = !listed(disabled, m->name);
    nmods++;
    return 1;
}

void mods_scan(void) {
    static int done;
    if (done) return;
    done = 1;
    const char *d = cfg_get("NX2SARIA_MODS_DIR");
    if (!d || !*d) d = "mods";
    int absolute = d[0] == '/' || d[0] == '\\' || (d[0] && d[1] == ':');
    char exe[2048];
    char *cut = NULL;
    if (!absolute && plat_exe_path(exe, sizeof exe)) {
        cut = strrchr(exe, '/');
        char *back = strrchr(exe, '\\');
        if (back > cut) cut = back;
    }
    if (absolute) {
        snprintf(dir, sizeof dir, "%s", d);
    } else if (cut) {
        *cut = 0;
        snprintf(dir, sizeof dir, "%s/%s", exe, d);
    } else {
        return;
    }
    if (!plat_dir_exists(dir)) {
        rt_log("mods: no folder %s", dir);
        return;
    }
    mods = calloc(MAX_MODS, sizeof *mods);
    if (!mods) return;
    ScanCtx top = {cfg_get("NX2SARIA_MODS_DISABLED"), dir};
    if (plat_fs_list(dir, scan_cb, &top) != PLAT_FS_OK)
        rt_log("mods: cannot list %s (error %d); no mods", dir, plat_fs_os_error());
    if (lichii[0]) {
        ScanCtx inner = {top.disabled, lichii};
        rt_log("mods: %s holds mods as an emulator lays them out: each of its folders is a mod", lichii);
        plat_fs_list(lichii, scan_cb, &inner);
    }
    order_list = cfg_get("NX2SARIA_MODS_ORDER");
    qsort(mods, nmods, sizeof *mods, by_order);
    order_list = NULL;
    for (int i = 0; i < nmods; i++) {
        snprintf(start_order[i], sizeof start_order[i], "%s", mods[i].name);
        const ModInfo *m = &mods[i];
        rt_log("mods: %s: %s,%s%s%s%s%s, %s%s%s", m->name, m->enabled ? "on" : "off", m->kind & MOD_ROMFS ? " romfs" : "",
               m->kind & MOD_EXEFS ? " exefs" : "", m->kind & MOD_SUBSDK ? " subsdk" : "",
               m->kind & MOD_CHEATS ? " cheats" : "", m->kind ? "" : " no files", problem_name(m->problem),
               m->note[0] ? ": " : "", m->note);
    }
    rt_log("mods: %d folders in %s", nmods, dir);
    __atomic_store_n(&scanned, 1, __ATOMIC_RELEASE);
}

int mods_in_use(int *count, int *code) {
    if (!__atomic_load_n(&scanned, __ATOMIC_ACQUIRE)) return 0;
    *count = *code = 0;
    for (int i = 0; i < nmods; i++) {
        if (!mods[i].start_enabled || mods[i].problem != MOD_OK) continue;
        ++*count;
        if (mods[i].kind & MOD_EXEFS) ++*code;
    }
    return 1;
}

void mods_exefs_switch(void) {
    mods_scan();
    for (int i = 0; i < nmods; i++) {
        const ModInfo *m = &mods[i];
        if (!m->start_enabled || m->problem != MOD_OK || !m->nsets) continue;
        for (int k = 0; k < m->nsets; k++) {
            char name[32];
            snprintf(name, sizeof name, "mod_%08x", m->sets[k]);
            int set = rt_patch_set(name);
            if (set >= 0) rt_patch_switch(set, 1);
            else rt_log("mods: %s: patch set %s is not in this build", m->name, name);
            if (set >= 0 && m->nplugins) {
                int words = rt_patch_write_sites(set);
                rt_log("mods: %s: %d words of patch set %s written into main, where its plugin checks them", m->name,
                       words, name);
            }
        }
        char over[256];
        snprintf(over, sizeof over, "%s", m->overrides);
        for (char *s = strtok(over, ","); s; s = strtok(NULL, ",")) {
            int set = rt_patch_set(s);
            if (set >= 0) rt_patch_switch(set, 0);
            rt_log("mods: %s replaces the port's patch set %s; it stays off", m->name, s);
        }
        rt_log("mods: %s: %d ExeFS patch files on", m->name, m->nsets);
    }
}

int mods_exefs_pending(uint32_t *key) {
    int n = 0;
    for (int i = 0; i < nmods; i++) {
        if (!mods[i].start_enabled || (mods[i].problem != MOD_EXEFS_LATER && mods[i].problem != MOD_PLUGIN_LATER)) continue;
        n += (int)mods[i].pending;
        *key = (*key ^ mods[i].pending_key) * 0x01000193u;
    }
    return n;
}

const ModInfo *mods_plugin(const char *name) {
    mods_scan();
    for (int i = 0; i < nmods; i++) {
        const ModInfo *m = &mods[i];
        for (int k = 0; k < m->nplugins; k++)
            if (!strcmp(m->plugins[k], name)) return m->start_enabled && m->problem == MOD_OK ? m : NULL;
    }
    return NULL;
}

const char *mods_cave_dispatch_fail(uint64_t pc) {
    int set = rt_patch_cave_set(pc);
    const char *name = set >= 0 ? rt_patch_set_name(set) : "";
    if (strncmp(name, "mod_", 4)) return NULL;
    uint32_t key = (uint32_t)strtoul(name + 4, NULL, 16);
    for (int i = 0; i < nmods; i++) {
        const ModInfo *m = &mods[i];
        for (int k = 0; k < m->nsets; k++) {
            if (m->sets[k] != key) continue;
            char mark[2100];
            mod_mark_path(m->name, mark, sizeof mark);
            if (mark[0]) plat_file_write(mark, m->name, strlen(m->name));
            rt_log("mods: %s: the mod's plugin jumped into its own cave at a place the build did not lift (%#llx, patch "
                   "set %s); the mod stays off at the next start", m->name, (unsigned long long)pc, name);
            return m->name;
        }
    }
    return NULL;
}

void mods_plugin_init_mark(const char *name, int running) {
    char mark[2100];
    plugin_mark_path(name, mark, sizeof mark);
    if (!mark[0]) return;
    if (running && !plat_file_write(mark, name, strlen(name)))
        rt_log("mods: plugin %s: cannot write %s, so a stop in its DT_INIT would not keep its mod off at the next start",
               name, mark);
    if (!running) plat_fs_unlink(mark);
}

const char *mods_dir(void) { return dir; }
int mods_count(void) { return nmods; }
ModInfo *mods_at(int i) { return i >= 0 && i < nmods ? &mods[i] : NULL; }

static void write_keys(void) {
    size_t cap = (size_t)nmods * 257 + 1;
    char *order = calloc(cap, 1), *off = calloc(cap, 1);
    if (order && off) {
        for (int i = 0; i < nmods; i++) {
            if (mods[i].problem == MOD_BAD_NAME) continue;
            if (*order) strcat(order, "|");
            strcat(order, mods[i].name);
            if (!mods[i].enabled) {
                if (*off) strcat(off, "|");
                strcat(off, mods[i].name);
            }
        }
        cfg_set("NX2SARIA_MODS_ORDER", order);
        cfg_set("NX2SARIA_MODS_DISABLED", off);
    }
    free(order);
    free(off);
}

void mods_set_enabled(int i, int on) {
    if (i < 0 || i >= nmods) return;
    mods[i].enabled = on != 0;
    write_keys();
}

void mods_move(int i, int delta) {
    int j = i + delta;
    if (i < 0 || i >= nmods || j < 0 || j >= nmods || i == j) return;
    ModInfo t = mods[i];
    mods[i] = mods[j];
    mods[j] = t;
    write_keys();
}

int mods_changed(void) {
    for (int i = 0; i < nmods; i++)
        if (strcmp(mods[i].name, start_order[i]) || mods[i].enabled != mods[i].start_enabled) return 1;
    return 0;
}
