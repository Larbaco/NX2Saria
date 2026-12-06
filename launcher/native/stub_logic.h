#pragma once
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NX_VALUE 65
#define NX_KEY 33
#define NX_EXTRAS 32
#define NX_JOURNAL_KEYS 8
#define NX_JOURNAL_TEXT 8192
#define NX_FILE_MAX 65536
#define NX_PATH 256
#define NX_HEALTHY 3
#define NX_TOO_MANY_KEYS "too many keys"
#define NX_CONFIRM_NONE 0
#define NX_CONFIRM_SHELL_PENDING 1
#define NX_CONFIRM_DONE 2

typedef struct {
    char state[NX_VALUE], from_app[NX_VALUE], to_app[NX_VALUE], from_shell[NX_VALUE], to_shell[NX_VALUE],
        python[NX_VALUE], nonce[NX_VALUE], from_ui[NX_VALUE], stub[NX_VALUE];
    int extras;
    char extra_key[NX_EXTRAS][NX_KEY];
    char extra_value[NX_EXTRAS][NX_VALUE];
} nx_journal;

typedef struct {
    const char *ui;
    const char *reason;
    const char *setting;
    char shell[17];
    long iface;
} nx_selection;

typedef struct {
    int write, remove, revert_shell;
    const char *action;
} nx_settlement;

typedef int (*nx_reader)(void *context, const char *relative, char *out, size_t cap);

static const char *const nx_journal_keys[NX_JOURNAL_KEYS] = {"state", "from_app", "to_app", "from_shell",
                                                             "to_shell", "python", "nonce", "from_ui"};

static int nx_digit(char c) { return c >= '0' && c <= '9'; }
static int nx_lower(char c) { return c >= 'a' && c <= 'z'; }
static int nx_alnum(char c) { return nx_digit(c) || nx_lower(c) || (c >= 'A' && c <= 'Z'); }
static int nx_space(char c) { return c == ' ' || (c >= '\t' && c <= '\r'); }

static int nx_hex_of(const char *s, size_t want)
{
    size_t i = 0;
    for (; s[i]; i++)
        if (!nx_digit(s[i]) && !(s[i] >= 'a' && s[i] <= 'f')) return 0;
    return i == want;
}

static int nx_is_shell_id(const char *s) { return nx_hex_of(s, 16); }
static int nx_is_nonce(const char *s) { return nx_hex_of(s, 32); }

static int nx_is_version(const char *s)
{
    if (*s == 'v') s++;
    if (!nx_digit(*s)) return 0;
    while (nx_digit(*s)) s++;
    while (s[0] == '.' && nx_digit(s[1])) {
        s++;
        while (nx_digit(*s)) s++;
    }
    for (const char *mark = "-+"; *mark; mark++) {
        if (*s != *mark) continue;
        s++;
        if (!nx_alnum(*s) && *s != '.' && *s != '-') return 0;
        while (nx_alnum(*s) || *s == '.' || *s == '-') s++;
    }
    return !*s;
}

static int nx_is_python_step(const char *s)
{
    if (!strcmp(s, "same") || !strcmp(s, "next") || !strcmp(s, "python.old")) return 1;
    if (strncmp(s, "python.old-", 11) || !nx_digit(s[11])) return 0;
    for (s += 11; nx_digit(*s); s++) {}
    return !*s;
}

static long nx_interface_of(const char *s, size_t len)
{
    long value = 0;
    if (!len || len > 9 || s[0] < '1' || s[0] > '9') return 0;
    for (size_t i = 0; i < len; i++) {
        if (!nx_digit(s[i])) return 0;
        value = value * 10 + (s[i] - '0');
    }
    return value;
}

static int nx_is_key(const char *s, size_t len)
{
    if (!len || len >= NX_KEY || !nx_lower(s[0])) return 0;
    for (size_t i = 1; i < len; i++)
        if (!nx_lower(s[i]) && !nx_digit(s[i]) && s[i] != '_') return 0;
    return 1;
}

static int nx_is_value(const char *s, size_t len)
{
    if (len >= NX_VALUE) return 0;
    for (size_t i = 0; i < len; i++)
        if (!nx_alnum(s[i]) && s[i] != '.' && s[i] != '_' && s[i] != '+' && s[i] != '-') return 0;
    return 1;
}

static char *nx_journal_field(nx_journal *j, int index)
{
    char *fields[NX_JOURNAL_KEYS] = {j->state, j->from_app, j->to_app, j->from_shell,
                                     j->to_shell, j->python, j->nonce, j->from_ui};
    return fields[index];
}

static const char *nx_journal_problem(const nx_journal *j)
{
    if (strcmp(j->state, "applying") && strcmp(j->state, "applied")) return "bad state";
    if (!nx_is_version(j->from_app)) return "bad from_app";
    if (!nx_is_version(j->to_app)) return "bad to_app";
    if (j->from_shell[0] && !nx_is_shell_id(j->from_shell)) return "bad from_shell";
    if (j->to_shell[0] ? !nx_is_shell_id(j->to_shell) : j->from_shell[0] != 0) return "bad to_shell";
    if (!nx_is_python_step(j->python)) return "bad python";
    if (!nx_is_nonce(j->nonce)) return "bad nonce";
    if (strcmp(j->from_ui, "tk") && strcmp(j->from_ui, "electron")) return "bad from_ui";
    if (j->stub[0] && strcmp(j->stub, "old")) return "bad stub";
    return NULL;
}

static const char *nx_journal_line(nx_journal *j, int *seen, const char *line, size_t len)
{
    const char *equals = memchr(line, '=', len);
    if (!equals) return "a line is not key=value";
    size_t key = (size_t)(equals - line), value = len - key - 1;
    if (!nx_is_key(line, key) || !nx_is_value(equals + 1, value)) return "a line is not key=value";
    for (int i = 0; i < NX_JOURNAL_KEYS; i++) {
        if (strlen(nx_journal_keys[i]) != key || memcmp(nx_journal_keys[i], line, key)) continue;
        if (seen[i]) return "a key repeats";
        seen[i] = 1;
        memcpy(nx_journal_field(j, i), equals + 1, value);
        return NULL;
    }
    if (key == 4 && !memcmp(line, "stub", 4)) {
        if (j->stub[0]) return "a key repeats";
        if (value != 3 || memcmp(equals + 1, "old", 3)) return "bad stub";
        memcpy(j->stub, "old", 4);
        return NULL;
    }
    for (int i = 0; i < j->extras; i++)
        if (strlen(j->extra_key[i]) == key && !memcmp(j->extra_key[i], line, key)) return "a key repeats";
    if (j->extras == NX_EXTRAS) return NX_TOO_MANY_KEYS;
    memcpy(j->extra_key[j->extras], line, key);
    memcpy(j->extra_value[j->extras], equals + 1, value);
    j->extras++;
    return NULL;
}

static const char *nx_journal_parse(const char *data, size_t len, nx_journal *j)
{
    int seen[NX_JOURNAL_KEYS] = {0};
    memset(j, 0, sizeof *j);
    for (size_t i = 0; i < len; i++)
        if ((unsigned char)data[i] >= 0x80) return "not ASCII";
    if (!len || data[len - 1] != '\n') return "the last line has no newline";
    for (size_t at = 0; at < len;) {
        const char *line = data + at;
        const char *end = memchr(line, '\n', len - at);
        size_t n = (size_t)(end - line);
        at += n + 1;
        if (n && line[n - 1] == '\r') n--;
        if (!n) continue;
        const char *problem = nx_journal_line(j, seen, line, n);
        if (problem) return problem;
    }
    for (int i = 0; i < NX_JOURNAL_KEYS; i++)
        if (!seen[i]) return "a key is missing";
    return nx_journal_problem(j);
}

static int nx_journal_format(const nx_journal *j, char *out, size_t cap)
{
    nx_journal copy = *j;
    size_t used = 0;
    if (nx_journal_problem(j)) return -1;
    int stub = j->stub[0] != 0;
    for (int i = 0; i < NX_JOURNAL_KEYS + stub + j->extras; i++) {
        int extra = i - NX_JOURNAL_KEYS - stub;
        const char *key = i < NX_JOURNAL_KEYS ? nx_journal_keys[i] : extra < 0 ? "stub" : j->extra_key[extra];
        const char *value = i < NX_JOURNAL_KEYS ? nx_journal_field(&copy, i) : extra < 0 ? j->stub : j->extra_value[extra];
        int n = snprintf(out + used, cap - used, "%s=%s\n", key, value);
        if (n < 0 || (size_t)n >= cap - used) return -1;
        used += (size_t)n;
    }
    return (int)used;
}

static int nx_core_pending(const nx_journal *j)
{
    return strcmp(j->from_app, j->to_app) || strcmp(j->python, "same") || j->stub[0];
}

static int nx_stub_only(const nx_journal *j)
{
    return j->stub[0] && !strcmp(j->from_app, j->to_app) && !strcmp(j->python, "same") &&
           !strcmp(j->from_shell, j->to_shell);
}

static int nx_confirm_core(nx_journal *j)
{
    if (strcmp(j->state, "applied") || !nx_core_pending(j)) return NX_CONFIRM_NONE;
    memcpy(j->from_app, j->to_app, sizeof j->from_app);
    strcpy(j->python, "same");
    j->stub[0] = 0;
    return strcmp(j->from_shell, j->to_shell) ? NX_CONFIRM_SHELL_PENDING : NX_CONFIRM_DONE;
}

static void nx_settle(nx_journal *j, const char *version, const char *current_shell, nx_settlement *s)
{
    nx_journal before = *j;
    int shell_pending = strcmp(j->from_shell, j->to_shell) != 0;
    memset(s, 0, sizeof *s);
    if (!strcmp(j->state, "applying")) {
        s->remove = 1;
        s->revert_shell = shell_pending;
        s->action = shell_pending ? "restored_shell" : "removed";
        return;
    }
    if (!shell_pending || strcmp(j->to_shell, current_shell)) {
        s->remove = 1;
        s->action = "removed";
        return;
    }
    s->action = "shell_only";
    if (strlen(version) >= NX_VALUE) {
        s->action = "kept_invalid";
        return;
    }
    strcpy(j->from_app, version);
    strcpy(j->to_app, version);
    strcpy(j->python, "same");
    j->stub[0] = 0;
    if (nx_journal_problem(j)) {
        *j = before;
        s->action = "kept_invalid";
        return;
    }
    s->write = strcmp(before.from_app, j->from_app) || strcmp(before.to_app, j->to_app) ||
               strcmp(before.python, j->python) || before.stub[0];
}

static const char *nx_skip_bom(const char *s)
{
    return (unsigned char)s[0] == 0xEF && (unsigned char)s[1] == 0xBB && (unsigned char)s[2] == 0xBF ? s + 3 : s;
}

static const char *nx_next_line(const char *at, const char **line, size_t *len)
{
    const char *end = at + strcspn(at, "\r\n");
    const char *next = *end ? end + 1 : end;
    while (at < end && nx_space(*at)) at++;
    while (end > at && nx_space(end[-1])) end--;
    *line = at;
    *len = (size_t)(end - at);
    return next;
}

static void nx_first_line(const char *text, char *out, size_t cap)
{
    const char *line;
    size_t len;
    nx_next_line(nx_skip_bom(text), &line, &len);
    if (len >= cap) len = 0;
    memcpy(out, line, len);
    out[len] = 0;
}

static long nx_shell_interface(const char *text)
{
    const char *start = nx_skip_bom(text);
    const char *end = start + strlen(start);
    while (start < end && nx_space(*start)) start++;
    while (end > start && nx_space(end[-1])) end--;
    return nx_interface_of(start, (size_t)(end - start));
}

static int nx_accepts(const char *text, long iface)
{
    int lines = 0, listed = 0;
    for (const char *at = nx_skip_bom(text); *at;) {
        const char *line;
        size_t len;
        at = nx_next_line(at, &line, &len);
        if (!len) continue;
        long value = nx_interface_of(line, len);
        if (!value) return -1;
        lines++;
        if (value == iface) listed = 1;
    }
    return lines ? listed : -1;
}

static int nx_listed_id(const char *text, const char *id)
{
    for (const char *at = nx_skip_bom(text); *at;) {
        const char *line;
        size_t len;
        at = nx_next_line(at, &line, &len);
        if (len == strlen(id) && !memcmp(line, id, len)) return 1;
    }
    return 0;
}

static int nx_failed_add(const char *text, const char *id, char *out, size_t cap)
{
    size_t used = 0;
    if (nx_listed_id(text, id)) return 0;
    for (const char *at = nx_skip_bom(text); *at;) {
        const char *line;
        size_t len;
        char known[17];
        at = nx_next_line(at, &line, &len);
        if (len != 16) continue;
        memcpy(known, line, 16);
        known[16] = 0;
        if (!nx_is_shell_id(known)) continue;
        if (used + 18 >= cap) return -1;
        used += (size_t)snprintf(out + used, cap - used, "%s\n", known);
    }
    if (used + 18 >= cap) return -1;
    snprintf(out + used, cap - used, "%s\n", id);
    return 1;
}

static const char *nx_json_value(const char *text, const char *name)
{
    for (const char *at = strstr(text, name); at; at = strstr(at + 1, name)) {
        const char *p = at + strlen(name);
        while (nx_space(*p)) p++;
        if (*p != ':') continue;
        p++;
        while (nx_space(*p)) p++;
        return p;
    }
    return NULL;
}

static const char *nx_ui_value(const char *text)
{
    static const char *const values[3] = {"auto", "tk", "ask"};
    const char *p = nx_skip_bom(text);
    while (nx_space(*p)) p++;
    if (*p != '{') return "ask";
    p = nx_json_value(p, "\"ui\"");
    if (!p || *p != '"') return "ask";
    for (int i = 0; i < 3; i++) {
        size_t n = strlen(values[i]);
        if (!strncmp(p + 1, values[i], n) && p[1 + n] == '"') return values[i];
    }
    return "ask";
}

static int nx_health_read(const char *text, char shell[17], int *streak)
{
    const char *id = nx_json_value(text, "\"shell\"");
    const char *n = nx_json_value(text, "\"streak\"");
    shell[0] = 0;
    *streak = 0;
    if (!id || !n || *id != '"' || strlen(id) < 18 || id[17] != '"' || !nx_digit(*n)) return 0;
    char known[17];
    memcpy(known, id + 1, 16);
    known[16] = 0;
    if (!nx_is_shell_id(known)) return 0;
    long value = strtol(n, NULL, 10);
    memcpy(shell, known, 17);
    *streak = value > NX_HEALTHY ? NX_HEALTHY : (int)value;
    return 1;
}

static int nx_health_next(const char *known, int streak, const char *shell, int confirmed)
{
    int next = !confirmed ? 0 : strcmp(known, shell) ? 1 : streak + 1;
    return next > NX_HEALTHY ? NX_HEALTHY : next;
}

static int nx_health_format(const char *shell, int streak, char *out, size_t cap)
{
    return snprintf(out, cap, "{\"shell\": \"%s\", \"streak\": %d}\n", shell, streak);
}

static unsigned long nx_confirm_ms(const char *text, unsigned long fallback)
{
    unsigned long value = 0;
    size_t i = 0;
    if (!text) return fallback;
    for (; nx_digit(text[i]) && i < 8; i++) value = value * 10 + (unsigned long)(text[i] - '0');
    return !i || text[i] || !value || value > 3600000UL ? fallback : value;
}

static int nx_electron_arguments(int argc, char **argv)
{
    static const char *const valued[4] = {"--from", "--continue-update", "--rolled-back", "--play-window"};
    for (int i = 0; i < argc; i++) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--uninstall")) continue;
        const char *equals = strchr(arg, '=');
        size_t name = equals ? (size_t)(equals - arg) : strlen(arg);
        int known = 0;
        for (int k = 0; k < 4; k++)
            if (strlen(valued[k]) == name && !memcmp(valued[k], arg, name)) known = 1;
        if (!known) return 0;
        const char *value = equals ? equals + 1 : ++i < argc ? argv[i] : "";
        if (!value[0] || !strncmp(value, "--", 2)) return 0;
    }
    return 1;
}

static void nx_select(int argc, char **argv, int accepts, int failed, nx_selection *s)
{
    int tk = 0, play = 0;
    for (int i = 0; i < argc; i++) {
        if (!strcmp(argv[i], "--tk")) tk = 1;
        if (!strcmp(argv[i], "--play")) play = 1;
    }
    s->ui = "tk";
    if (tk) s->reason = "flag_tk";
    else if (play) s->reason = "play";
    else if (!nx_electron_arguments(argc, argv)) s->reason = "argument";
    else if (!strcmp(s->setting, "tk")) s->reason = "setting_tk";
    else if (!s->shell[0] || !s->iface) s->reason = "no_shell";
    else if (accepts < 0) s->reason = "no_accepts";
    else if (!accepts) s->reason = "interface";
    else if (failed) s->reason = "failed";
    else if (!strcmp(s->setting, "ask")) s->ui = "ask", s->reason = "setting_ask";
    else s->ui = "electron", s->reason = "selected";
}

static long nx_current_shell(nx_reader read, void *context, char shell[17])
{
    static char text[NX_FILE_MAX];
    char path[NX_PATH], id[32];
    long iface = 0;
    shell[0] = 0;
    if (read(context, "shell/current.txt", text, sizeof text) < 0) return 0;
    nx_first_line(text, id, sizeof id);
    if (!nx_is_shell_id(id)) return 0;
    snprintf(path, sizeof path, "shell/%s/interface.txt", id);
    if (read(context, path, text, sizeof text) >= 0) iface = nx_shell_interface(text);
    if (iface) memcpy(shell, id, 17);
    return iface;
}

static void nx_choose(nx_reader read, void *context, const char *version, int argc, char **argv, nx_selection *s)
{
    static char text[NX_FILE_MAX];
    char path[NX_PATH];
    int accepts = -1, failed = 0;
    memset(s, 0, sizeof *s);
    s->setting = read(context, "data/launcher-ui.json", text, sizeof text) >= 0 ? nx_ui_value(text) : "ask";
    s->iface = nx_current_shell(read, context, s->shell);
    if (strlen(version) < NX_VALUE && nx_is_version(version)) {
        snprintf(path, sizeof path, "app/%s/electron/shell-accepts.txt", version);
        if (read(context, path, text, sizeof text) >= 0) accepts = nx_accepts(text, s->iface);
    }
    if (s->shell[0] && read(context, "shell/failed.txt", text, sizeof text) >= 0) failed = nx_listed_id(text, s->shell);
    nx_select(argc, argv, accepts, failed, s);
}
