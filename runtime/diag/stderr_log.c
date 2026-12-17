#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <stdio.h>
#include <string.h>

#include "host.h"
#include "platform/platform.h"
#include "stderr_lines.h"
#include "stderr_log.h"

#ifdef __linux__
#include <fcntl.h>
#include <poll.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

static StderrLines sl;
static PlatMutex sl_lock = PLAT_MUTEX_INIT;
static int sl_fd = -1;
static volatile int32_t sl_ended, sl_enomem;

#define SL_ENOMEM "Not enough memory for command submission"

#define SL_DRAIN_READS 64
#define SL_END_TRIES 20
#define SL_END_WAIT_MS 5

static void sl_emit(void *arg, const char *line, size_t n) {
    (void)arg;
    rt_log("stderr: %.*s", (int)n, line);
}

#ifdef __linux__
static void sl_scan(const char *buf, size_t k) {
    static char carry[sizeof SL_ENOMEM];
    static size_t nc;
    char look[sizeof carry + 4096];
    size_t keep = sizeof SL_ENOMEM - 2, all = nc + k;
    memcpy(look, carry, nc);
    memcpy(look + nc, buf, k);
    if (!sl_enomem && memmem(look, all, SL_ENOMEM, sizeof SL_ENOMEM - 1)) __atomic_store_n(&sl_enomem, 1, __ATOMIC_RELEASE);
    nc = all < keep ? all : keep;
    memcpy(carry, look + all - nc, nc);
}

static void sl_drain(void) {
    char buf[4096];
    for (int i = 0; i < SL_DRAIN_READS; i++) {
        ssize_t k = read(sl_fd, buf, sizeof buf);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) break;
        sl_scan(buf, (size_t)k);
        stderr_lines_feed(&sl, buf, (size_t)k, sl_emit, NULL);
    }
}

static void sl_main(void *arg) {
    (void)arg;
    for (;;) {
        struct pollfd q = {sl_fd, POLLIN, 0};
        int r = poll(&q, 1, -1);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0 || !(q.revents & POLLIN)) return;
        plat_mutex_lock(&sl_lock);
        int ended = __atomic_load_n(&sl_ended, __ATOMIC_ACQUIRE);
        if (!ended) sl_drain();
        plat_mutex_unlock(&sl_lock);
        if (ended) return;
    }
}

static int stderr_is_null(void) {
    struct stat e, z;
    return !fstat(2, &e) && !stat("/dev/null", &z) && S_ISCHR(e.st_mode) && e.st_rdev == z.st_rdev;
}

void stderr_log_start(void) {
    if (!stderr_is_null()) {
        rt_log("stderr: not read: the error output is not /dev/null (a terminal or a file keeps what the driver writes)");
        return;
    }
    int p[2];
    if (pipe2(p, O_CLOEXEC)) {
        rt_log("stderr: not read: no pipe (%d)", errno);
        return;
    }
    int keep = fcntl(2, F_DUPFD_CLOEXEC, 3);
    int fl = fcntl(p[1], F_GETFL);
    if (keep < 0 || fl < 0 || fcntl(p[1], F_SETFL, fl | O_NONBLOCK) < 0) {
        rt_log("stderr: not read: the pipe could not take the error output's place (%d)", errno);
        if (keep >= 0) close(keep);
        close(p[0]), close(p[1]);
        return;
    }
    fcntl(p[1], F_SETPIPE_SZ, 1 << 20);
    plat_stderr_keep(keep);
    if (dup2(p[1], 2) < 0) {
        int e = errno;
        plat_stderr_keep(2);
        close(keep), close(p[0]), close(p[1]);
        rt_log("stderr: not read: the pipe could not take the error output's place (%d)", e);
        return;
    }
    close(p[1]);
    fl = fcntl(p[0], F_GETFL);
    if (fl >= 0) fcntl(p[0], F_SETFL, fl | O_NONBLOCK);
    sl_fd = p[0];
    if (!plat_thread_spawn(sl_main, NULL, "stderr", 64 << 10)) {
        sl_fd = -1;
        rt_log("stderr: not read: no thread for it; the error output stays a pipe nobody reads, which drops what is "
               "written to it");
        return;
    }
    rt_fatal_note_add(stderr_log_end);
    rt_log("stderr: on: the error output was /dev/null, so what the Vulkan driver and other libraries write there comes "
           "into this log as stderr: lines, up to %d a session; a writer never waits for the log", STDERR_LINES_KEPT);
}

#else
void stderr_log_start(void) { rt_log("stderr: not read: only on Linux"); }

static void sl_drain(void) {}
#endif

int stderr_log_enomem(void) { return __atomic_load_n(&sl_enomem, __ATOMIC_ACQUIRE); }

void stderr_log_poll(void) {
    if (sl_fd < 0 || __atomic_load_n(&sl_ended, __ATOMIC_ACQUIRE)) return;
    int held = 0;
    for (int i = 0; i < SL_END_TRIES && !(held = plat_mutex_trylock(&sl_lock)); i++) plat_sleep_ms(SL_END_WAIT_MS);
    if (!held) return;
    if (!__atomic_load_n(&sl_ended, __ATOMIC_ACQUIRE)) sl_drain();
    plat_mutex_unlock(&sl_lock);
}

void stderr_log_end(void) {
    if (sl_fd < 0) return;
    int held = 0;
    for (int i = 0; i < SL_END_TRIES && !(held = plat_mutex_trylock(&sl_lock)); i++) plat_sleep_ms(SL_END_WAIT_MS);
    if (__atomic_exchange_n(&sl_ended, 1, __ATOMIC_ACQ_REL)) {
        if (held) plat_mutex_unlock(&sl_lock);
        return;
    }
    if (held) {
        sl_drain();
        stderr_lines_flush(&sl, sl_emit, NULL);
    }
    rt_log("stderr: %u lines of the error output written here, %u left out past the %d a session%s", sl.kept, sl.cut,
           STDERR_LINES_KEPT, held ? "" : "; not read to its end: its reader held the lock for the whole wait");
    if (held) plat_mutex_unlock(&sl_lock);
}
