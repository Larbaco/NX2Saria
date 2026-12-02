#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "../runtime/diag/stderr_log.c"
#include "log_privacy.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static pthread_mutex_t log_m = PTHREAD_MUTEX_INITIALIZER;
static char logged[512][512];
static int nlogged;
static int kept_fd = -2;
static void (*fatal_note)(void);

static void put_line(const char *p, size_t n) {
    pthread_mutex_lock(&log_m);
    if (nlogged < 512) {
        if (n >= sizeof logged[0]) n = sizeof logged[0] - 1;
        memcpy(logged[nlogged], p, n), logged[nlogged][n] = 0, nlogged++;
    }
    pthread_mutex_unlock(&log_m);
}

void rt_log(const char *fmt, ...) {
    char buf[2048];
    int n = snprintf(buf, sizeof buf, "[host] ");
    va_list a;
    va_start(a, fmt);
    int k = vsnprintf(buf + n, sizeof buf - n - 1, fmt, a);
    va_end(a);
    n = k < 0 ? n : n + k < (int)sizeof buf - 1 ? n + k : (int)sizeof buf - 2;
    if (log_privacy_find(buf, (size_t)n) == (size_t)n) {
        put_line(buf, (size_t)n);
        return;
    }
    char out[2560];
    size_t o = 0;
    for (size_t at = 0; at < (size_t)n;) o += log_privacy_rewrite(buf, (size_t)n, &at, out + o, sizeof out - o);
    put_line(out, o);
}
int cfg_bool(const char *name) { (void)name; return 1; }
size_t plat_getenv(const char *name, char *out, size_t cap) {
    const char *v = getenv(name);
    size_t n = v ? strlen(v) : 0;
    if (!n || n >= cap) return 0;
    memcpy(out, v, n + 1);
    return n;
}
void rt_fatal_note_add(void (*fn)(void)) { fatal_note = fn; }
void plat_stderr_keep(int fd) { kept_fd = fd; }
static pthread_mutex_t mx = PTHREAD_MUTEX_INITIALIZER;
void plat_mutex_lock(PlatMutex *m) { (void)m, pthread_mutex_lock(&mx); }
void plat_mutex_unlock(PlatMutex *m) { (void)m, pthread_mutex_unlock(&mx); }
int plat_mutex_trylock(PlatMutex *m) { (void)m; return !pthread_mutex_trylock(&mx); }
void plat_sleep_ms(uint32_t ms) {
    struct timespec t = {ms / 1000, (long)(ms % 1000) * 1000000};
    nanosleep(&t, NULL);
}
typedef struct { PlatThreadFn fn; void *arg; } Start;
static void *thread_main(void *p) {
    Start s = *(Start *)p;
    free(p);
    s.fn(s.arg);
    return NULL;
}
int plat_thread_spawn(PlatThreadFn fn, void *arg, const char *name, size_t stack) {
    (void)name, (void)stack;
    Start *s = malloc(sizeof *s);
    *s = (Start){fn, arg};
    pthread_t t;
    if (pthread_create(&t, NULL, thread_main, s)) return 0;
    pthread_detach(t);
    return 1;
}

static int find(const char *needle) {
    pthread_mutex_lock(&log_m);
    int at = -1;
    for (int i = 0; i < nlogged && at < 0; i++)
        if (strstr(logged[i], needle)) at = i;
    pthread_mutex_unlock(&log_m);
    return at;
}

static int count(const char *needle) {
    pthread_mutex_lock(&log_m);
    int n = 0;
    for (int i = 0; i < nlogged; i++) n += strstr(logged[i], needle) != NULL;
    pthread_mutex_unlock(&log_m);
    return n;
}

static void settle(void) {
    struct timespec t = {0, 50 * 1000000};
    nanosleep(&t, NULL);
}

static char got[600][STDERR_LINE_MAX + 1];
static int ngot;
static void grab(void *arg, const char *line, size_t n) {
    (void)arg;
    if (ngot < 600) memcpy(got[ngot], line, n), got[ngot][n] = 0, ngot++;
}

static void lines_alone(void) {
    StderrLines s = {0};
    stderr_lines_feed(&s, "one\r\n\n\ntw", 9, grab, NULL);
    stderr_lines_feed(&s, "o\nthree", 7, grab, NULL);
    CHECK(ngot == 2 && !strcmp(got[0], "one") && !strcmp(got[1], "two"), "lines, \\r and empty lines: %d", ngot);
    stderr_lines_flush(&s, grab, NULL);
    CHECK(ngot == 3 && !strcmp(got[2], "three"), "the last part line at the flush");
    stderr_lines_flush(&s, grab, NULL);
    CHECK(ngot == 3, "a second flush writes nothing");
    char longl[1000];
    memset(longl, 'x', sizeof longl - 1);
    longl[sizeof longl - 1] = '\n';
    stderr_lines_feed(&s, longl, sizeof longl, grab, NULL);
    CHECK(ngot == 6 && strlen(got[3]) == STDERR_LINE_MAX && strlen(got[5]) == 999 - 2 * STDERR_LINE_MAX,
          "a 999-byte line in 3 pieces: %d lines", ngot - 3);
    for (int i = 0; i < 300; i++) stderr_lines_feed(&s, "n\n", 2, grab, NULL);
    CHECK(s.kept == STDERR_LINES_KEPT && s.cut == 300 - (STDERR_LINES_KEPT - 6) && ngot == STDERR_LINES_KEPT,
          "the limit: kept %u, cut %u, written %d", s.kept, s.cut, ngot);
    stderr_lines_feed(&s, "late", 4, grab, NULL);
    stderr_lines_flush(&s, grab, NULL);
    CHECK(ngot == STDERR_LINES_KEPT && s.cut == 300 - (STDERR_LINES_KEPT - 6) + 1, "a part line past the limit is cut");
}

static double now_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static int end_with_the_lock_held(void) {
    pthread_mutex_trylock(&mx);
    int n0 = nlogged;
    double t0 = now_s();
    stderr_log_end();
    double took = now_s() - t0;
    int at = find("lines of the error output written here");
    int ok = took < 1.0 && at >= n0 && strstr(logged[at], "not read to its end");
    printf("  the lock held by another holder: the end came back in %.0f ms with its line: %s\n", took * 1000,
           ok ? "ok" : "FAIL");
    if (at >= 0) printf("    %s\n", logged[at]);
    return ok ? 0 : 1;
}

int main(void) {
    int out = dup(1);
    FILE *say = fdopen(out, "w");
    setvbuf(say, NULL, _IONBF, 0);
    stdout = say;
    lines_alone();

    setenv("HOME", "/home/ana-souza", 1);
    setenv("USER", "ana-souza", 1);
    log_privacy_start();

    int other = open("/dev/zero", O_WRONLY);
    if (other >= 0) {
        dup2(other, 2), close(other);
        stderr_log_start();
        CHECK(count("stderr: not read: the error output is not /dev/null") == 1, "a non-null error output is left alone");
        CHECK(kept_fd == -2 && fatal_note == NULL, "nothing taken over when the error output is not /dev/null");
    }

    int null = open("/dev/null", O_WRONLY);
    dup2(null, 2), close(null);
    stderr_log_start();
    CHECK(count("stderr: on:") == 1, "the start line");
    CHECK(kept_fd > 2, "the old error output kept on its own descriptor: %d", kept_fd);
    struct stat kst, nst;
    CHECK(kept_fd > 2 && !fstat(kept_fd, &kst) && !stat("/dev/null", &nst) && kst.st_rdev == nst.st_rdev,
          "the kept descriptor is /dev/null, where the game's own echo of its log goes");
    CHECK(fcntl(2, F_GETFL) & O_NONBLOCK, "a writer to the error output never waits: O_NONBLOCK on descriptor 2");
    CHECK(!(fcntl(2, F_GETFD) & FD_CLOEXEC), "descriptor 2 is not close-on-exec");
    CHECK(fatal_note == stderr_log_end, "a fatal error drains it");

    fprintf(stderr, "a line in two ");
    fprintf(stderr, "writes\n");
    fprintf(stderr, "MESA: shader cache at /home/ana-souza/.cache/mesa_shader_cache, lock /var/tmp/ana-souza/mesa.lock\n");
    settle();
    CHECK(count("stderr: a line in two writes") == 1, "a line written in two parts");
    int priv = find("shader cache at");
    CHECK(priv >= 0 && strstr(logged[priv], "at ~/.cache/mesa_shader_cache") &&
          strstr(logged[priv], "/var/tmp/$USER/mesa.lock") && !strstr(logged[priv], "ana-souza"),
          "the home folder and the account name written short: %s", priv >= 0 ? logged[priv] : "no line");

    fflush(stdout);
    pid_t child = fork();
    if (!child) _exit(end_with_the_lock_held());
    int st = 0;
    waitpid(child, &st, 0);
    CHECK(WIFEXITED(st) && WEXITSTATUS(st) == 0, "the end with the lock held (in a child process)");

    fprintf(stderr, "radv/amdgpu: Not enough memory for command submission.\n");
    fatal_note();
    int driver = find("stderr: radv/amdgpu: Not enough memory for command submission.");
    int end = find("lines of the error output written here");
    CHECK(driver >= 0 && end > driver, "a line written just before the fatal error comes before the end line (%d, %d)",
          driver, end);
    unsigned kept = 0, cut = 0;
    CHECK(end >= 0 && sscanf(strstr(logged[end], "stderr: "), "stderr: %u lines of the error output written here, %u",
                             &kept, &cut) == 2 && kept == 3 && cut == 0 && !strstr(logged[end], "not read to its end"),
          "the end line counts 3 kept and 0 cut: %s", end >= 0 ? logged[end] : "-");

    char big[65536];
    memset(big, 'y', sizeof big);
    int stalled = 0;
    for (int i = 0; i < 64 && !stalled; i++)
        if (write(2, big, sizeof big) < 0 && errno == EAGAIN) stalled = 1;
    CHECK(stalled, "with nobody reading, a full pipe returns EAGAIN to the writer instead of blocking it");
    int n0 = nlogged;
    fprintf(stderr, "after the end\n");
    settle();
    stderr_log_end();
    CHECK(nlogged == n0, "nothing more after the end, and the end line once");

    printf("stderr_log_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
