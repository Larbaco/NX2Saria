#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "ram_warn.c"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint64_t now_ms;
static int setting_on = 1;
static char last[600];
static int lines;

int cfg_bool(const char *name) { return !strcmp(name, "NX2SARIA_RAM_WARNING") && setting_on; }
uint64_t plat_now_ns(void) { return now_ms * 1000000ull; }
void plat_mutex_lock(PlatMutex *m) { (void)m; }
void plat_mutex_unlock(PlatMutex *m) { (void)m; }
void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(last, sizeof last, fmt, ap);
    va_end(ap);
    lines++;
    printf("  log: %s\n", last);
}

static void feed(int n, int critical) {
    for (int i = 0; i < n; i++) {
        ram_warn_sample(critical, critical ? 31800 : 20000, 32000, critical ? 6 : 375,
                        "commit 31800 of 32000 MiB, physical memory 15000 of 16000 MiB in use");
        now_ms += MEM_BUDGET_PERIOD_MS;
    }
}

int main(void) {
    ram_warn_start();
    CHECK(strstr(last, RAM_WARN_SCREEN ? "a notice on screen" : "log only on this system"), "the start line: %s", last);
    feed(VRAM_WARN_HOLD - 1, 1);
    CHECK(!ram_warn_due(), "not due before %d critical samples", VRAM_WARN_HOLD);
    int before = lines;
    feed(1, 1);
#if RAM_WARN_SCREEN
    CHECK(ram_warn_due(), "due after %d critical samples", VRAM_WARN_HOLD);
    CHECK(lines == before, "no line until it is shown or waits");
    ram_warn_waits(VRAM_WAIT_SETTINGS);
    CHECK(strstr(last, "notice 1 of 3 due") && strstr(last, "the settings menu is open"), "the wait line: %s", last);
    before = lines;
    ram_warn_waits(VRAM_WAIT_SETTINGS);
    CHECK(lines == before, "the same wait twice writes one line");
    ram_warn_shown();
    CHECK(strstr(last, "notice 1 of 3 shown") && strstr(last, "commit 31800 of 32000 MiB") && strstr(last, "0.6% free"),
          "the shown line: %s", last);
    CHECK(!ram_warn_due() && ram_warn_shown_count() == 1, "shown once");
#else
    CHECK(lines == before + 1, "one line when it would be due");
    CHECK(!ram_warn_due(), "never due for the screen on this system");
    CHECK(strstr(last, "no notice on this system") && strstr(last, "commit 31800 of 32000 MiB"), "the log line: %s",
          last);
    CHECK(ram_warn_shown_count() == 1, "counted as given");
#endif
    feed(VRAM_WARN_WINDOW, 0);
    CHECK(strstr(last, "system memory not critical") && strstr(last, RAM_WARN_SCREEN ? "notices shown" : "notices logged"),
          "the end line: %s", last);
    feed(VRAM_WARN_HOLD, 1);
    CHECK(!ram_warn_due(), "not again within %d s", VRAM_WARN_GAP_MS / 1000);
    if (fails) return printf("ram_warn_check (%s): %d checks failed\n", RAM_WARN_SCREEN ? "screen" : "log only", fails), 1;
    printf("ram_warn_check (%s): all checks passed\n", RAM_WARN_SCREEN ? "screen" : "log only");
    return 0;
}
