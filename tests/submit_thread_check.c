#include <stdio.h>
#include <string.h>

#include "submit_thread.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int plan(const char *cur, const char *mark, int setting, char *why) {
    int act = submit_thread_plan(cur, mark, setting, why, 200);
    printf("  var %-5s mark %-4s setting %d -> clear %d set %d: %s\n", cur ? cur : "-", mark ? mark : "-", setting,
           !!(act & SUBMIT_THREAD_CLEAR), !!(act & SUBMIT_THREAD_SET), why);
    return act;
}

int main(void) {
    char why[200];
    int act = plan(NULL, NULL, 1, why);
    CHECK(act == SUBMIT_THREAD_SET && strstr(why, "every one on the queue's own thread") && !strstr(why, "again"),
          "a first start sets it: %d %s", act, why);
    act = plan(NULL, NULL, 0, why);
    CHECK(act == 0 && strstr(why, "the driver's own choice") && !strstr(why, "again"), "setting 0 leaves it: %d %s", act, why);

    act = plan("1", "1", 1, why);
    CHECK(act == (SUBMIT_THREAD_CLEAR | SUBMIT_THREAD_SET) && strstr(why, "own thread") && strstr(why, "decided again") &&
          !strstr(why, "is set in the environment"), "a restart after a start that set it: %d %s", act, why);
    act = plan("1", "1", 0, why);
    CHECK(act == SUBMIT_THREAD_CLEAR && strstr(why, "NX2SARIA_SUBMIT_THREAD=0") && strstr(why, "decided again"),
          "a restart with the setting turned off takes the game's variable out: %d %s", act, why);

    act = plan("1", NULL, 1, why);
    CHECK(act == 0 && !strcmp(why, "MESA_VK_ENABLE_SUBMIT_THREAD=1 is set in the environment"), "the player's own: %d %s",
          act, why);
    act = plan("0", NULL, 1, why);
    CHECK(act == 0 && strstr(why, "=0 is set in the environment"), "the player's own 0, with its value: %d %s", act, why);
    act = plan("0", "1", 1, why);
    CHECK(act == 0 && strstr(why, "=0 is set in the environment"),
          "a value other than the game's with a mark left over is the player's: %d %s", act, why);
    act = plan(NULL, "1", 1, why);
    CHECK(act == (SUBMIT_THREAD_CLEAR | SUBMIT_THREAD_SET), "a mark without the variable is cleared: %d", act);

    printf("submit_thread_check: %s\n", fails ? "FAILED" : "ok");
    return fails != 0;
}
