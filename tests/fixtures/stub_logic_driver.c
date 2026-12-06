#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stub_logic.h"

static int load(const char *path, char *out, size_t cap)
{
    FILE *f = fopen(path, "rb");
    out[0] = 0;
    if (!f) return -1;
    size_t n = fread(out, 1, cap - 1, f);
    int whole = feof(f) && !ferror(f);
    fclose(f);
    out[n] = 0;
    return whole ? (int)n : -1;
}

static int read_under(void *context, const char *relative, char *out, size_t cap)
{
    char path[4096];
    snprintf(path, sizeof path, "%s/%s", (const char *)context, relative);
    return load(path, out, cap);
}

static void journals(int count, char **paths)
{
    static char data[NX_JOURNAL_TEXT], again[NX_JOURNAL_TEXT];
    static nx_journal journal;
    for (int i = 0; i < count; i++) {
        int n = load(paths[i], data, sizeof data);
        const char *problem = n < 0 ? "cannot be read" : nx_journal_parse(data, (size_t)n, &journal);
        if (!problem) {
            char out[4096];
            int len = nx_journal_format(&journal, again, sizeof again);
            snprintf(out, sizeof out, "%s.out", paths[i]);
            FILE *f = fopen(out, "wb");
            if (!f || len < 0) problem = "cannot be written back";
            else fwrite(again, 1, (size_t)len, f);
            if (f) fclose(f);
        }
        printf("%s\n", problem ? problem : "ok");
    }
}

static void confirmations(int count, char **paths)
{
    static char data[NX_JOURNAL_TEXT], again[NX_JOURNAL_TEXT];
    static nx_journal journal;
    for (int i = 0; i < count; i++) {
        int n = load(paths[i], data, sizeof data);
        const char *problem = n < 0 ? "cannot be read" : nx_journal_parse(data, (size_t)n, &journal);
        if (problem) {
            printf("%s\n", problem);
            continue;
        }
        int result = nx_confirm_core(&journal);
        int len = nx_journal_format(&journal, again, sizeof again);
        char out[4096];
        snprintf(out, sizeof out, "%s.out", paths[i]);
        FILE *f = fopen(out, "wb");
        if (f && len >= 0) fwrite(again, 1, (size_t)len, f);
        if (f) fclose(f);
        printf("%d\n", result);
    }
}

static void settlements(const char *path, const char *version, const char *shell)
{
    static char data[NX_JOURNAL_TEXT], again[NX_JOURNAL_TEXT];
    static nx_journal journal;
    nx_settlement settled;
    int n = load(path, data, sizeof data);
    const char *problem = n < 0 ? "cannot be read" : nx_journal_parse(data, (size_t)n, &journal);
    if (problem) {
        printf("%s\n", problem);
        return;
    }
    nx_settle(&journal, version, shell, &settled);
    int len = nx_journal_format(&journal, again, sizeof again);
    char out[4096];
    snprintf(out, sizeof out, "%s.out", path);
    FILE *f = fopen(out, "wb");
    if (f && len >= 0) fwrite(again, 1, (size_t)len, f);
    if (f) fclose(f);
    printf("%s %d %d %d\n", settled.action, settled.write, settled.remove, settled.revert_shell);
}

int main(int argc, char **argv)
{
    static char text[NX_FILE_MAX], next[NX_FILE_MAX];
    if (argc < 2) return 2;
    if (!strcmp(argv[1], "journal")) {
        journals(argc - 2, argv + 2);
        return 0;
    }
    if (!strcmp(argv[1], "confirm")) {
        confirmations(argc - 2, argv + 2);
        return 0;
    }
    if (!strcmp(argv[1], "settle") && argc == 5) {
        settlements(argv[2], argv[3], argv[4]);
        return 0;
    }
    if (!strcmp(argv[1], "select") && argc >= 4) {
        nx_selection s;
        nx_choose(read_under, argv[2], argv[3], argc - 4, argv + 4, &s);
        printf("%s %s %s %s %ld\n", s.ui, s.reason, s.setting, s.shell[0] ? s.shell : "none", s.iface);
        return 0;
    }
    if (!strcmp(argv[1], "failed") && argc == 4) {
        load(argv[2], text, sizeof text);
        int added = nx_failed_add(text, argv[3], next, sizeof next);
        printf("%d\n%s", added, added > 0 ? next : "");
        return 0;
    }
    if (!strcmp(argv[1], "health") && argc == 5) {
        char known[17], line[96];
        int streak = 0;
        load(argv[2], text, sizeof text);
        int valid = nx_health_read(text, known, &streak);
        streak = nx_health_next(known, streak, argv[3], atoi(argv[4]));
        nx_health_format(argv[3], streak, line, sizeof line);
        printf("%d\n%s", valid, line);
        return 0;
    }
    if (!strcmp(argv[1], "ms")) {
        printf("%lu\n", nx_confirm_ms(argc > 2 ? argv[2] : NULL, 45000));
        return 0;
    }
    return 2;
}
