#pragma once
#include <stddef.h>
#include <stdint.h>

#define THREAD_STACK_SLACK (16u << 10)

static inline size_t thread_stack_tls_round(size_t memsz, size_t align) {
    if (align < 1) align = 1;
    return (memsz + align - 1) / align * align;
}

static inline size_t thread_stack_for(size_t asked, size_t tls, size_t page) {
    if (!asked) return 0;
    if (page < 1) page = 4096;
    size_t n = asked + tls + THREAD_STACK_SLACK;
    return (n + page - 1) / page * page;
}

#ifdef __linux__
#include <link.h>

static int thread_stack_tls_one(struct dl_phdr_info *info, size_t size, void *data) {
    (void)size;
    size_t *sum = data;
    for (int i = 0; i < info->dlpi_phnum; i++)
        if (info->dlpi_phdr[i].p_type == PT_TLS)
            *sum += thread_stack_tls_round(info->dlpi_phdr[i].p_memsz, info->dlpi_phdr[i].p_align);
    return 0;
}

static inline size_t thread_stack_static_tls(void) {
    size_t sum = 0;
    dl_iterate_phdr(thread_stack_tls_one, &sum);
    return sum;
}
#endif
