#pragma once
#include <stddef.h>
#include <stdint.h>

#define STDERR_LINE_MAX 400
#define STDERR_LINES_KEPT 200

typedef struct {
    char buf[STDERR_LINE_MAX];
    size_t n;
    uint32_t kept, cut;
} StderrLines;

typedef void (*StderrEmit)(void *arg, const char *line, size_t n);

static inline void stderr_lines_end_line(StderrLines *s, StderrEmit emit, void *arg) {
    size_t n = s->n;
    while (n && s->buf[n - 1] == '\r') n--;
    s->n = 0;
    if (!n) return;
    if (s->kept >= STDERR_LINES_KEPT) {
        s->cut++;
        return;
    }
    s->kept++;
    emit(arg, s->buf, n);
}

static inline void stderr_lines_feed(StderrLines *s, const char *p, size_t n, StderrEmit emit, void *arg) {
    for (size_t i = 0; i < n; i++) {
        if (p[i] == '\n') {
            stderr_lines_end_line(s, emit, arg);
            continue;
        }
        if (s->n == sizeof s->buf) stderr_lines_end_line(s, emit, arg);
        s->buf[s->n++] = p[i];
    }
}

static inline void stderr_lines_flush(StderrLines *s, StderrEmit emit, void *arg) { stderr_lines_end_line(s, emit, arg); }
