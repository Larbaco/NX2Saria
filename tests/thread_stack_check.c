#define _GNU_SOURCE
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "thread_stack.h"

#define GAME_TLS 59400
#define ASKED (64u << 10)
#define WORK (48u << 10)

__thread char game_tls[GAME_TLS];

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static long usable;

static int log_like(char *out, size_t n, const char *fmt, ...) {
    char buf[2048];
    va_list ap;
    va_start(ap, fmt);
    int k = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    return snprintf(out, n, "%s", buf) + k * 0;
}

static __attribute__((noinline)) int work(int depth) {
    char buf[4096];
    memset(buf, depth, sizeof buf);
    log_like(buf, sizeof buf, "stderr: %d", depth);
    return depth > 1 ? work(depth - 1) + buf[7] : buf[7];
}

static void *thread_fn(void *arg) {
    pthread_attr_t a;
    void *lo;
    size_t sz;
    char here;
    pthread_getattr_np(pthread_self(), &a);
    pthread_attr_getstack(&a, &lo, &sz);
    pthread_attr_destroy(&a);
    usable = (long)(&here - (char *)lo);
    game_tls[0] = 1;
    if (arg) work((int)(WORK / (4096 + 2048 + 256)));
    return NULL;
}

static int run(size_t size, int with_work) {
    pthread_attr_t a;
    pthread_t t;
    usable = -1;
    pthread_attr_init(&a);
    int e = pthread_attr_setstacksize(&a, size);
    if (!e) e = pthread_create(&t, &a, thread_fn, with_work ? (void *)1 : NULL);
    pthread_attr_destroy(&a);
    if (!e) pthread_join(t, NULL);
    return e;
}

int main(void) {
    size_t page = (size_t)sysconf(_SC_PAGESIZE);
    CHECK(thread_stack_for(0, 59400, page) == 0, "no size asked must stay the default");
    CHECK(thread_stack_tls_round(59400, 16) == 59408, "the TLS block rounds to its alignment");
    size_t f = thread_stack_for(ASKED, 59408, 4096);
    CHECK(f % 4096 == 0 && f >= ASKED + 59408 + THREAD_STACK_SLACK, "64 KiB with 58 KiB of TLS: %zu", f);

    size_t tls = thread_stack_static_tls();
    CHECK(tls >= GAME_TLS, "static TLS measured %zu, under the %d this program declares", tls, GAME_TLS);

    int e = run(ASKED, 0);
    printf("thread_stack_check: static TLS %zu bytes; a raw %u KiB stack: %s", tls, ASKED >> 10,
           e ? "not created" : "created");
    if (!e) printf(", %ld bytes usable", usable);
    printf(" (the defect: %s)\n", e ? "the thread is never made" : usable < (long)(4096 + 2048 + 1024) ? "too little stack for a 4 KiB buffer and a log line" : "none on this libc");

    size_t sized = thread_stack_for(ASKED, tls, page);
    e = run(sized, 0);
    CHECK(!e, "the sized stack (%zu bytes) was not created: %d", sized, e);
    CHECK(usable >= (long)ASKED, "the sized stack leaves %ld usable bytes, under the %u asked", usable, ASKED);
    e = run(sized, 1);
    CHECK(!e, "the sized stack with %u KiB of work: %d", WORK >> 10, e);
    printf("thread_stack_check: sized %zu bytes, %ld usable, %u KiB of 4 KiB buffers and log lines run: %s\n", sized,
           usable, WORK >> 10, fails ? "FAILED" : "passed");
    return fails ? 1 : 0;
}
