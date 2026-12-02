#include <pthread.h>
#include <stdio.h>
#include <string.h>

#include "cost_note.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define EVERY 3600
#define THREADS 4
#define ADDS 400000

static CostNote cost;
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static unsigned long long lines, line_updates, line_skipped;
static int bad_count, odd_line;

static void *worker(void *arg) {
    (void)arg;
    char line[320];
    for (int i = 0; i < ADDS; i++)
        if (cost_note_add(&cost, 1000 + (uint64_t)(i % 7), EVERY, 1 << 30, (uint64_t)i, 0, line, sizeof line)) {
            unsigned long long n = 0, skipped = 0;
            const char *left = strstr(line, "; ");
            const char *out = strstr(line, "updates left out");
            pthread_mutex_lock(&m);
            if (sscanf(line, "menu_mouse: %llu screen updates", &n) != 1 || n != EVERY) bad_count++;
            if (out && sscanf(strrchr(line, ';') + 2, "%llu", &skipped) == 1) line_skipped += skipped;
            if (!left) odd_line++;
            lines++, line_updates += n;
            pthread_mutex_unlock(&m);
        }
    return NULL;
}

int main(void) {
    char line[320];
    CostNote one = {0};
    int due = 0;
    for (int i = 0; i < EVERY - 1; i++) due += cost_note_add(&one, 2000, EVERY, 24, 0, 0, line, sizeof line);
    CHECK(!due, "no line before the 3600th update");
    CHECK(cost_note_add(&one, 5000000, EVERY, 24, 10, 3, line, sizeof line) == 1, "a line at the 3600th");
    printf("  %s\n", line);
    CHECK(strstr(line, "3600 screen updates took 12.20 ms in all") && strstr(line, "the longest 5.000 ms") &&
          strstr(line, "10 pointer checks, 3 of them by a system call") && !strstr(line, "left out"),
          "the line's figures: %s", line);
    CostNote few = {0};
    int n = 0;
    for (int i = 0; i < EVERY * 30; i++) n += cost_note_add(&few, 1, EVERY, 24, 0, 0, line, sizeof line);
    CHECK(n == 24, "at most 24 lines a session: %d", n);
    CostNote held = {0};
    held.busy = 1;
    CHECK(cost_note_add(&held, 1, EVERY, 24, 0, 0, line, sizeof line) == 0 && held.skipped == 1 && held.n == 0,
          "an update while another thread counts is left out and counted");
    held.busy = 0, held.n = EVERY - 1;
    CHECK(cost_note_add(&held, 1, EVERY, 24, 0, 0, line, sizeof line) == 1 && strstr(line, "; 1 updates left out"),
          "the next line says how many were left out: %s", line);

    pthread_t t[THREADS];
    for (int i = 0; i < THREADS; i++) pthread_create(&t[i], NULL, worker, NULL);
    for (int i = 0; i < THREADS; i++) pthread_join(t[i], NULL);
    unsigned long long total = (unsigned long long)THREADS * ADDS, rest = cost.n, skipped_now = cost.skipped;
    printf("  %d threads, %llu updates: %llu lines of %d, %llu updates in the next one, %llu left out (%llu said in the "
           "lines, %llu not yet)\n", THREADS, total, lines, EVERY, rest, line_skipped + skipped_now, line_skipped,
           skipped_now);
    CHECK(!bad_count, "%d lines with another count than %d: a line was written twice or torn", bad_count, EVERY);
    CHECK(line_updates + rest + line_skipped + skipped_now == total,
          "every update is in a line, in the next one or left out: %llu + %llu + %llu + %llu != %llu", line_updates, rest,
          line_skipped, skipped_now, total);
    CHECK(!odd_line, "%d lines without their figures", odd_line);

    printf("menu_cost_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
