#pragma once
#include <stdio.h>
#include <string.h>

#define SUBMIT_THREAD_VAR "MESA_VK_ENABLE_SUBMIT_THREAD"
#define SUBMIT_THREAD_MARK "__NX2SARIA_SUBMIT_THREAD_SET"

enum { SUBMIT_THREAD_CLEAR = 1, SUBMIT_THREAD_SET = 2 };

static inline int submit_thread_plan(const char *cur, const char *mark, int setting, char *why, size_t n) {
    int ours = cur && mark && !strcmp(mark, "1") && !strcmp(cur, "1");
    int act = ours || (!cur && mark) ? SUBMIT_THREAD_CLEAR : 0;
    const char *again = ours ? "; the variable the game set before it restarted itself was decided again" : "";
    if (cur && !ours) {
        snprintf(why, n, SUBMIT_THREAD_VAR "=%s is set in the environment", cur);
        return act;
    }
    if (!setting) {
        snprintf(why, n, "NX2SARIA_SUBMIT_THREAD=0: the driver's own choice%s", again);
        return act;
    }
    snprintf(why, n, "every one on the queue's own thread (NX2SARIA_SUBMIT_THREAD=0 leaves the driver's own choice)%s",
             again);
    return act | SUBMIT_THREAD_SET;
}
