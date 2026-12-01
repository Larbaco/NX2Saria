#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "../runtime/diag/stderr_log.c"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static pthread_mutex_t log_m = PTHREAD_MUTEX_INITIALIZER;
static char logged[512][512];
static int nlogged;
static int kept_fd = -2;
static void (*fatal_note)(void);

void rt_log(const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    pthread_mutex_lock(&log_m);
    if (nlogged < 512) vsnprintf(logged[nlogged++], sizeof logged[0], fmt, a);
    pthread_mutex_unlock(&log_m);
    va_end(a);
}
void rt_fatal_note_add(void (*fn)(void)) { fatal_note = fn; }
void plat_stderr_keep(int fd) { kept_fd = fd; }
static pthread_mutex_t mx = PTHREAD_MUTEX_INITIALIZER;
void plat_mutex_lock(PlatMutex *m) { (void)m, pthread_mutex_lock(&mx); }
void plat_mutex_unlock(PlatMutex *m) { (void)m, pthread_mutex_unlock(&mx); }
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

int main(void) {
    int out = dup(1);
    FILE *say = fdopen(out, "w");
    setvbuf(say, NULL, _IONBF, 0);
    stdout = say;
    lines_alone();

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

    fprintf(stderr, "radv/amdgpu: Not enough memory for command submission.\n");
    fprintf(stderr, "a line in two ");
    fprintf(stderr, "writes\n");
    settle();
    CHECK(count("stderr: radv/amdgpu: Not enough memory for command submission.") == 1, "the driver's line");
    CHECK(count("stderr: a line in two writes") == 1, "a line written in two parts");

    char big[65536];
    memset(big, 'y', sizeof big);
    int stalled = 0;
    pthread_mutex_lock(&mx);
    for (int i = 0; i < 64 && !stalled; i++)
        if (write(2, big, sizeof big) < 0 && errno == EAGAIN) stalled = 1;
    pthread_mutex_unlock(&mx);
    CHECK(stalled, "a full pipe returns EAGAIN to the writer instead of blocking it");
    settle();
    fprintf(stderr, "\nlast without a newline");
    settle();

    stderr_log_end();
    CHECK(count("lines of the error output written here") == 1, "the end line");
    pthread_mutex_lock(&log_m);
    const char *end = NULL;
    for (int i = 0; i < nlogged; i++)
        if (strstr(logged[i], "lines of the error output written here")) end = logged[i];
    pthread_mutex_unlock(&log_m);
    unsigned kept = 0, cut = 0;
    CHECK(end && sscanf(end, "stderr: %u lines of the error output written here, %u left out", &kept, &cut) == 2 &&
          kept == STDERR_LINES_KEPT && cut > 0, "the end line counts %u kept and %u cut: %s", kept, cut, end ? end : "-");
    int n0 = nlogged;
    fprintf(stderr, "after the end\n");
    settle();
    stderr_log_end();
    CHECK(nlogged == n0, "nothing more after the end, and the end line once");

    printf("stderr_log_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
