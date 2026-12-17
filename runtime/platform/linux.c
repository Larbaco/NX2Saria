#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <link.h>
#include <malloc.h>
#include <linux/fs.h>
#include <linux/futex.h>
#include <linux/userfaultfd.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/un.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <unwind.h>

#include "cfg.h"
#include "thread_stack.h"

#include <SDL3/SDL_clipboard.h>

#include "platform.h"
#include "proc_pressure.h"
#include "write_watch_note.h"

#ifndef PAGEMAP_SCAN
struct page_region {
    __u64 start;
    __u64 end;
    __u64 categories;
};
struct pm_scan_arg {
    __u64 size;
    __u64 flags;
    __u64 start;
    __u64 end;
    __u64 walk_end;
    __u64 vec;
    __u64 vec_len;
    __u64 max_pages;
    __u64 category_inverted;
    __u64 category_mask;
    __u64 category_anyof_mask;
    __u64 return_mask;
};
#define PAGEMAP_SCAN _IOWR('f', 16, struct pm_scan_arg)
#define PAGE_IS_WRITTEN (1 << 1)
#define PAGE_IS_PRESENT (1 << 3)
#define PAGE_IS_SWAPPED (1 << 4)
#define PAGE_IS_PFNZERO (1 << 5)
#define PM_SCAN_WP_MATCHING (1 << 0)
#define PM_SCAN_CHECK_WPASYNC (1 << 1)
#endif
#ifndef UFFD_FEATURE_WP_ASYNC
#define UFFD_FEATURE_WP_UNPOPULATED (1 << 13)
#define UFFD_FEATURE_WP_ASYNC (1 << 15)
#endif
#ifndef UFFD_USER_MODE_ONLY
#define UFFD_USER_MODE_ONLY 1
#endif

extern char **environ;

struct PlatThread {
    pthread_t t;
    PlatThreadFn fn;
    void *arg;
    volatile int32_t tid;
    char name[16];
};

static void alt_stack(void) {
    stack_t cur;
    if (!sigaltstack(NULL, &cur) && !(cur.ss_flags & SS_DISABLE)) return;
    size_t size = 64 << 10;
    void *p = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) return;
    stack_t ss = {.ss_sp = p, .ss_size = size};
    sigaltstack(&ss, NULL);
}

static __thread cpu_set_t cpu_rest;
static __thread int cpu_rest_set;

static __thread char thread_name[16];
const char *plat_thread_name(void) { return thread_name[0] ? thread_name : NULL; }

static void *thread_main(void *p) {
    PlatThread *t = p;
    memcpy(thread_name, t->name, sizeof thread_name);
    alt_stack();
    __atomic_store_n(&t->tid, (int32_t)syscall(SYS_gettid), __ATOMIC_RELEASE);
    if (t->name[0]) pthread_setname_np(pthread_self(), t->name);
    t->fn(t->arg);
    plat_thread_end_run();
    return NULL;
}

PlatThread *plat_thread_new(PlatThreadFn fn, void *arg, const char *name) {
    return plat_thread_new_ex(fn, arg, name, 0);
}

static struct {
    PlatOnce once;
    size_t tls;
    volatile uint32_t sized, fallbacks;
    volatile int32_t last_err;
    char last[16];
    PlatMutex lock;
} TS = {.lock = PLAT_MUTEX_INIT};

static void ts_measure(void *arg) {
    (void)arg;
    TS.tls = thread_stack_static_tls();
}

static int ts_create(PlatThread *t, size_t size) {
    pthread_attr_t a;
    pthread_attr_init(&a);
    int e = pthread_attr_setstacksize(&a, size);
    if (!e) {
        if (cpu_rest_set) pthread_attr_setaffinity_np(&a, sizeof cpu_rest, &cpu_rest);
        e = pthread_create(&t->t, &a, thread_main, t);
    }
    pthread_attr_destroy(&a);
    return e;
}

PlatThread *plat_thread_new_ex(PlatThreadFn fn, void *arg, const char *name, size_t stack) {
    PlatThread *t = calloc(1, sizeof *t);
    if (!t) return NULL;
    t->fn = fn;
    t->arg = arg;
    if (name) snprintf(t->name, sizeof t->name, "%s", name);
    size_t size = PLAT_STACK_DEFAULT;
    if (stack) {
        plat_once(&TS.once, ts_measure, NULL);
        size = thread_stack_for(stack, TS.tls, (size_t)sysconf(_SC_PAGESIZE));
        __atomic_add_fetch(&TS.sized, 1, __ATOMIC_RELAXED);
    }
    int e = ts_create(t, size);
    if (e && size != PLAT_STACK_DEFAULT && !ts_create(t, PLAT_STACK_DEFAULT)) {
        plat_mutex_lock(&TS.lock);
        TS.fallbacks++, TS.last_err = e;
        snprintf(TS.last, sizeof TS.last, "%s", t->name);
        plat_mutex_unlock(&TS.lock);
        e = 0;
    }
    if (e) { free(t); return NULL; }
    return t;
}

int plat_thread_stack_note(char *out, size_t cap, int fallbacks_only) {
    plat_once(&TS.once, ts_measure, NULL);
    plat_mutex_lock(&TS.lock);
    uint32_t fb = TS.fallbacks, sized = __atomic_load_n(&TS.sized, __ATOMIC_RELAXED);
    int n = 0;
    if (!fallbacks_only)
        n = snprintf(out, cap, "threads that ask for a stack size get %zu KiB more: the %zu KiB of static TLS this "
                     "process holds, which glibc takes from a thread's stack, and %u KiB; %u threads so far",
                     (TS.tls + THREAD_STACK_SLACK) >> 10, TS.tls >> 10, THREAD_STACK_SLACK >> 10, sized);
    if (fb && n >= 0 && (size_t)n < cap)
        n += snprintf(out + n, cap - (size_t)n, "%s%u threads ran on the default stack of %u MiB after their own size "
                      "was refused (the last: %s, error %d)", n ? "; " : "", fb, PLAT_STACK_DEFAULT >> 20, TS.last,
                      (int)TS.last_err);
    plat_mutex_unlock(&TS.lock);
    return n > 0;
}

static int read_u64_file(const char *path, uint64_t *v);

int plat_cpu_cores(uint64_t *all, uint64_t *first) {
    cpu_set_t set;
    *all = *first = 0;
    if (sched_getaffinity(0, sizeof set, &set)) return 0;
    int cores = 0;
    uint64_t seen[64][2];
    for (int i = 0; i < 64; i++) {
        if (!CPU_ISSET(i, &set)) continue;
        *all |= 1ull << i;
        uint64_t core = 0, pkg = 0;
        char path[96];
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%d/topology/core_id", i);
        if (!read_u64_file(path, &core)) core = (uint64_t)i;
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%d/topology/physical_package_id", i);
        read_u64_file(path, &pkg);
        int k = 0;
        while (k < cores && (seen[k][0] != core || seen[k][1] != pkg)) k++;
        if (k == cores) seen[cores][0] = core, seen[cores][1] = pkg, cores++, *first |= 1ull << i;
    }
    return cores;
}

uint64_t plat_cpu_cache_die(uint32_t *l3_kb) {
    cpu_set_t set;
    *l3_kb = 0;
    if (sched_getaffinity(0, sizeof set, &set)) return 0;
    uint64_t die = 0, in_set = 0;
    uint32_t big = 0, small = ~0u;
    for (int i = 0; i < 64; i++) {
        uint32_t kb = 0;
        for (int k = 0; k < 8 && !kb; k++) {
            char path[96], text[32] = "";
            uint64_t level = 0;
            snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%d/cache/index%d/level", i, k);
            if (!read_u64_file(path, &level)) break;
            if (level != 3) continue;
            snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%d/cache/index%d/size", i, k);
            FILE *f = fopen(path, "r");
            if (f) {
                if (fgets(text, sizeof text, f)) kb = (uint32_t)strtoul(text, NULL, 10) * (strchr(text, 'M') ? 1024 : 1);
                fclose(f);
            }
        }
        if (!kb) continue;
        if (kb > big) big = kb, die = 0;
        if (kb == big) die |= 1ull << i;
        if (kb < small) small = kb;
        if (CPU_ISSET(i, &set)) in_set |= 1ull << i;
    }
    if (!die || big == small) return 0;
    *l3_kb = big;
    return die & in_set;
}

static PlatMutex cpu_lock = PLAT_MUTEX_INIT;
static cpu_set_t cpu_taken, cpu_others;
static pid_t cpu_taker;

static void cpu_clear(cpu_set_t *set, const cpu_set_t *drop) {
    for (int i = 0; i < CPU_SETSIZE; i++)
        if (CPU_ISSET(i, drop)) CPU_CLR(i, set);
}

int plat_process_affinity(uint64_t mask) {
    cpu_set_t set;
    CPU_ZERO(&set);
    for (int i = 0; i < 64; i++)
        if (mask >> i & 1) CPU_SET(i, &set);
    plat_mutex_lock(&cpu_lock);
    if (cpu_taker) cpu_clear(&set, &cpu_taken);
    DIR *d = CPU_COUNT(&set) ? opendir("/proc/self/task") : NULL;
    int ok = d != NULL;
    if (ok && cpu_taker) cpu_others = set;
    for (struct dirent *e; d && (e = readdir(d));) {
        pid_t tid = (pid_t)atoi(e->d_name);
        if (tid > 0 && tid != cpu_taker && sched_setaffinity(tid, sizeof set, &set)) ok = 0;
    }
    if (d) closedir(d);
    plat_mutex_unlock(&cpu_lock);
    return ok;
}

uint64_t plat_thread_cpu_ns(uint32_t tid) {
    char path[64];
    snprintf(path, sizeof path, "/proc/self/task/%u/schedstat", tid);
    FILE *f = fopen(path, "r");
    unsigned long long ns = 0;
    if (f) {
        if (fscanf(f, "%llu", &ns) != 1) ns = 0;
        fclose(f);
    }
    return ns;
}

enum { INTR_IDLE, INTR_REQ, INTR_STOPPED, INTR_GO };
#define INTR_WAIT_NS 200000u

struct PlatIntr {
    pthread_t pt;
    volatile int32_t state;
    uint64_t rip, rsp, to;
};

static __thread PlatIntr *intr_me;
static int intr_sig;

static void intr_handler(int sig, siginfo_t *si, void *uc) {
    (void)sig, (void)si;
    PlatIntr *t = intr_me;
    ucontext_t *u = uc;
    if (!t) return;
    t->rip = (uint64_t)u->uc_mcontext.gregs[REG_RIP];
    t->rsp = (uint64_t)u->uc_mcontext.gregs[REG_RSP];
    int32_t req = INTR_REQ;
    if (!__atomic_compare_exchange_n(&t->state, &req, INTR_STOPPED, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
    while (__atomic_load_n(&t->state, __ATOMIC_ACQUIRE) != INTR_GO) plat_pause();
    if (t->to) u->uc_mcontext.gregs[REG_RIP] = (greg_t)t->to;
    __atomic_store_n(&t->state, INTR_IDLE, __ATOMIC_RELEASE);
}

PlatIntr *plat_intr_self(void) {
    static PlatMutex install = PLAT_MUTEX_INIT;
    if (!__atomic_load_n(&intr_sig, __ATOMIC_ACQUIRE)) {
        plat_mutex_lock(&install);
        if (!intr_sig) {
            int sig = SIGRTMIN + 4;
            struct sigaction sa = {.sa_sigaction = intr_handler, .sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK};
            sigemptyset(&sa.sa_mask);
            if (!sigaction(sig, &sa, NULL)) __atomic_store_n(&intr_sig, sig, __ATOMIC_RELEASE);
        }
        plat_mutex_unlock(&install);
    }
    if (!intr_sig) return NULL;
    PlatIntr *t = calloc(1, sizeof *t);
    if (!t) return NULL;
    t->pt = pthread_self();
    intr_me = t;
    return t;
}

void plat_intr_free(PlatIntr *t) {
    if (!t) return;
    if (intr_me == t) intr_me = NULL;
    free(t);
}

int plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp) {
    int32_t idle = INTR_IDLE;
    if (!__atomic_compare_exchange_n(&t->state, &idle, INTR_REQ, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return 0;
    if (pthread_kill(t->pt, intr_sig)) {
        __atomic_store_n(&t->state, INTR_IDLE, __ATOMIC_RELEASE);
        return 0;
    }
    uint64_t end = plat_now_ns() + INTR_WAIT_NS;
    while (__atomic_load_n(&t->state, __ATOMIC_ACQUIRE) != INTR_STOPPED) {
        if (plat_now_ns() < end) {
            plat_pause();
            continue;
        }
        int32_t req = INTR_REQ;
        if (__atomic_compare_exchange_n(&t->state, &req, INTR_IDLE, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return 0;
    }
    *rip = t->rip;
    *rsp = t->rsp;
    return 1;
}

int plat_intr_resume(PlatIntr *t, uint64_t to) {
    t->to = to;
    __atomic_store_n(&t->state, INTR_GO, __ATOMIC_RELEASE);
    return 1;
}

int plat_watch_set(const uint64_t *addr, const int *len, int n, PlatWatchHit hit) {
    (void)addr, (void)len, (void)n, (void)hit;
    return -1;
}

struct PlatFiber {
    void *sp;
    void *stack;
    size_t size;
};

void plat_fiber_swap(void **save, void *load);
void plat_fiber_entry(void);
__asm__(".text\n"
        ".globl plat_fiber_swap\n"
        ".type plat_fiber_swap, @function\n"
        ".p2align 4\n"
        "plat_fiber_swap:\n"
        "    .cfi_startproc\n"
        "    pushq %rbp\n"
        "    pushq %rbx\n"
        "    pushq %r12\n"
        "    pushq %r13\n"
        "    pushq %r14\n"
        "    pushq %r15\n"
        "    subq $16, %rsp\n"
        "    stmxcsr 8(%rsp)\n"
        "    fnstcw (%rsp)\n"
        "    movq %rsp, (%rdi)\n"
        "    movq %rsi, %rsp\n"
        "    fldcw (%rsp)\n"
        "    ldmxcsr 8(%rsp)\n"
        "    addq $16, %rsp\n"
        "    popq %r15\n"
        "    popq %r14\n"
        "    popq %r13\n"
        "    popq %r12\n"
        "    popq %rbx\n"
        "    popq %rbp\n"
        "    ret\n"
        "    .cfi_endproc\n"
        ".size plat_fiber_swap, .-plat_fiber_swap\n"
        ".globl plat_fiber_entry\n"
        ".type plat_fiber_entry, @function\n"
        ".p2align 4\n"
        "plat_fiber_entry:\n"
        "    andq $-16, %rsp\n"
        "    movq %r13, %rdi\n"
        "    callq *%r12\n"
        "    ud2\n"
        ".size plat_fiber_entry, .-plat_fiber_entry\n");

static __thread PlatFiber *fiber_cur;
static __thread PlatFiber fiber_own;

PlatFiber *plat_fiber_self(void) {
    fiber_own = (PlatFiber){0};
    fiber_cur = &fiber_own;
    return &fiber_own;
}

void plat_fiber_unself(void) { fiber_cur = NULL; }

PlatFiber *plat_fiber_new(size_t stack, void (*fn)(void *arg), void *arg) {
    PlatFiber *f = calloc(1, sizeof *f);
    if (!f) return NULL;
    void *m = mmap(NULL, stack, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_STACK, -1, 0);
    if (m == MAP_FAILED) {
        free(f);
        return NULL;
    }
    mprotect(m, 4096, PROT_NONE);
    f->stack = m, f->size = stack;
    uint64_t *top = (uint64_t *)(((uintptr_t)m + stack) & ~(uintptr_t)15);
    uint64_t *sp = top - 10;
    sp[0] = 0x037f;
    sp[1] = 0x1f80;
    sp[2] = sp[3] = 0;
    sp[4] = (uint64_t)(uintptr_t)arg;
    sp[5] = (uint64_t)(uintptr_t)fn;
    sp[6] = sp[7] = 0;
    sp[8] = (uint64_t)(uintptr_t)plat_fiber_entry;
    sp[9] = 0;
    f->sp = sp;
    return f;
}

void plat_fiber_switch(PlatFiber *to) {
    PlatFiber *from = fiber_cur;
    fiber_cur = to;
    plat_fiber_swap(&from->sp, to->sp);
}

void plat_fiber_free(PlatFiber *f) {
    if (!f) return;
    if (f->stack) munmap(f->stack, f->size);
    free(f);
}

int plat_thread_spawn(PlatThreadFn fn, void *arg, const char *name, size_t stack) {
    PlatThread *t = plat_thread_new_ex(fn, arg, name, stack);
    if (t) plat_thread_detach(t);
    return t != NULL;
}

void plat_thread_join(PlatThread *t) {
    pthread_join(t->t, NULL);
    free(t);
}

int plat_thread_join_ns(PlatThread *t, uint64_t ns) {
    struct timespec at;
    clock_gettime(CLOCK_REALTIME, &at);
    uint64_t end = (uint64_t)at.tv_sec * 1000000000u + (uint64_t)at.tv_nsec + ns;
    at.tv_sec = (time_t)(end / 1000000000u), at.tv_nsec = (long)(end % 1000000000u);
    if (pthread_timedjoin_np(t->t, NULL, &at)) return 0;
    free(t);
    return 1;
}

void plat_thread_detach(PlatThread *t) { pthread_detach(t->t); }

static int cpu_list_parse(const char *s, cpu_set_t *set) {
    for (;;) {
        char *e;
        long a = strtol(s, &e, 10), b = a;
        if (e == s || a < 0 || a >= CPU_SETSIZE) return 0;
        if (*e == '-') {
            s = e + 1;
            b = strtol(s, &e, 10);
            if (e == s || b < a || b >= CPU_SETSIZE) return 0;
        }
        for (long i = a; i <= b; i++) CPU_SET((int)i, set);
        if (*e != ',') return *e == '\n' || !*e;
        s = e + 1;
    }
}

static int cpu_list_file(const char *path, cpu_set_t *set) {
    char text[512];
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    size_t n = fread(text, 1, sizeof text - 1, f);
    fclose(f);
    text[n] = 0;
    CPU_ZERO(set);
    return cpu_list_parse(text, set);
}

static int cpus_highest_by(const char *root, const char *file, const cpu_set_t *in, cpu_set_t *out) {
    uint64_t v[CPU_SETSIZE], top = 0, low = UINT64_MAX;
    for (int i = 0; i < CPU_SETSIZE; i++) {
        char path[160];
        v[i] = 0;
        if (!CPU_ISSET(i, in)) continue;
        snprintf(path, sizeof path, "%s/system/cpu/cpu%d/%s", root, i, file);
        if (!read_u64_file(path, &v[i])) v[i] = 0;
        if (v[i] > top) top = v[i];
        if (v[i] < low) low = v[i];
    }
    if (low * 10 >= top * 9) return 0;
    CPU_ZERO(out);
    for (int i = 0; i < CPU_SETSIZE; i++)
        if (CPU_ISSET(i, in) && v[i] * 10 >= top * 9) CPU_SET(i, out);
    return 1;
}

static const char *cpus_fast(const char *root, const cpu_set_t *all, cpu_set_t *fast) {
    cpu_set_t perf;
    char path[160];
    snprintf(path, sizeof path, "%s/cpu_core/cpus", root);
    if (cpu_list_file(path, &perf)) {
        CPU_AND(fast, &perf, all);
        if (CPU_COUNT(fast)) return "a performance core";
    }
    if (cpus_highest_by(root, "cpu_capacity", all, fast)) return "a core of the highest capacity";
    if (cpus_highest_by(root, "cpufreq/cpuinfo_max_freq", all, fast)) return "a core of the highest clock";
    *fast = *all;
    return "a core";
}

static int cpu_pick_core(const char *root, const cpu_set_t *all, cpu_set_t *mine, const char **kind) {
    cpu_set_t fast;
    *kind = cpus_fast(root, all, &fast);
    int cores = 0;
    uint64_t best = 0;
    for (int i = 0; i < CPU_SETSIZE; i++) {
        char path[160];
        cpu_set_t sib, in;
        uint64_t freq = 0;
        if (!CPU_ISSET(i, &fast)) continue;
        snprintf(path, sizeof path, "%s/system/cpu/cpu%d/topology/thread_siblings_list", root, i);
        if (!cpu_list_file(path, &sib)) CPU_ZERO(&sib);
        CPU_SET(i, &sib);
        CPU_AND(&sib, &sib, all);
        int first = 0;
        while (!CPU_ISSET(first, &sib)) first++;
        CPU_AND(&in, &sib, &fast);
        if (first != i || !CPU_EQUAL(&in, &sib)) continue;
        snprintf(path, sizeof path, "%s/system/cpu/cpu%d/cpufreq/cpuinfo_max_freq", root, i);
        read_u64_file(path, &freq);
        if (++cores == 1 || freq >= best) best = freq, *mine = sib;
    }
    return cores < 4 ? 0 : CPU_COUNT(mine);
}

int plat_cpu_reserve(char *which, size_t size) {
    cpu_set_t all, mine, rest;
    const char *kind;
    pid_t me = (pid_t)syscall(SYS_gettid);
    if (which && size) which[0] = 0;
    if (sched_getaffinity(0, sizeof all, &all) || !cpu_pick_core("/sys/devices", &all, &mine, &kind)) return 0;
    CPU_XOR(&rest, &all, &mine);
    plat_mutex_lock(&cpu_lock);
    if (sched_setaffinity(0, sizeof mine, &mine)) {
        plat_mutex_unlock(&cpu_lock);
        return 0;
    }
    cpu_rest = rest, cpu_rest_set = 1;
    cpu_taken = mine, cpu_taker = me, cpu_others = rest;
    for (int pass = 0, moved = 1; moved && pass < 3; pass++) {
        DIR *d = opendir("/proc/self/task");
        moved = 0;
        for (struct dirent *e; d && (e = readdir(d));) {
            pid_t tid = (pid_t)atoi(e->d_name);
            cpu_set_t cur, now;
            if (tid <= 0 || tid == me || sched_getaffinity(tid, sizeof cur, &cur)) continue;
            now = cur;
            cpu_clear(&now, &mine);
            if (CPU_EQUAL(&now, &cur)) continue;
            if (!CPU_COUNT(&now)) now = rest;
            if (!sched_setaffinity(tid, sizeof now, &now)) moved = 1;
        }
        if (d) closedir(d);
    }
    plat_mutex_unlock(&cpu_lock);
    if (which && size) {
        size_t n = 0;
        for (int i = 0; i < CPU_SETSIZE && n < size; i++)
            if (CPU_ISSET(i, &mine)) n += (size_t)snprintf(which + n, size - n, "%s%d", n ? "," : "", i);
        if (n < size) snprintf(which + n, size - n, " of %s", kind);
    }
    return CPU_COUNT(&mine);
}

int plat_cpu_reserve_sweep(void) {
    plat_mutex_lock(&cpu_lock);
    if (!cpu_taker) {
        plat_mutex_unlock(&cpu_lock);
        return 0;
    }
    char path[48];
    snprintf(path, sizeof path, "/proc/self/task/%d", (int)cpu_taker);
    int ended = access(path, F_OK) != 0, moved = 0;
    cpu_set_t back;
    CPU_OR(&back, &cpu_others, &cpu_taken);
    DIR *d = opendir("/proc/self/task");
    for (struct dirent *e; d && (e = readdir(d));) {
        pid_t tid = (pid_t)atoi(e->d_name);
        cpu_set_t cur, in;
        if (tid <= 0 || tid == cpu_taker || sched_getaffinity(tid, sizeof cur, &cur)) continue;
        if (ended) {
            if (CPU_EQUAL(&cur, &cpu_others) && !sched_setaffinity(tid, sizeof back, &back)) moved++;
            continue;
        }
        CPU_AND(&in, &cur, &cpu_taken);
        if (CPU_COUNT(&cur) && CPU_EQUAL(&in, &cur) && !sched_setaffinity(tid, sizeof cpu_others, &cpu_others)) moved++;
    }
    if (d) closedir(d);
    if (ended) {
        cpu_taker = 0;
        CPU_ZERO(&cpu_taken);
    }
    plat_mutex_unlock(&cpu_lock);
    return ended ? -1 : moved;
}

uint64_t plat_thread_affinity(PlatThread *t, uint64_t mask) {
    pthread_t th = t ? t->t : pthread_self();
    cpu_set_t old, set;
    if (pthread_getaffinity_np(th, sizeof old, &old)) return 0;
    CPU_ZERO(&set);
    for (int i = 0; i < 64; i++)
        if (mask >> i & 1) CPU_SET(i, &set);
    if (pthread_setaffinity_np(th, sizeof set, &set)) return 0;
    uint64_t prev = 0;
    for (int i = 0; i < 64; i++)
        if (CPU_ISSET(i, &old)) prev |= 1ull << i;
    return prev;
}

uint32_t plat_cpu_count(void) {
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return n > 0 ? (uint32_t)n : 1;
}

uint32_t plat_cpu_usable(void) {
    cpu_set_t set;
    if (!sched_getaffinity(0, sizeof set, &set) && CPU_COUNT(&set) > 0) return (uint32_t)CPU_COUNT(&set);
    return plat_cpu_count();
}

static int nice_of(int prio) {
    return prio <= PLAT_PRIO_IDLE ? 19 : prio == PLAT_PRIO_LOWEST ? 4 : prio == PLAT_PRIO_BELOW_NORMAL ? 2
         : prio == PLAT_PRIO_NORMAL ? 0 : prio == PLAT_PRIO_ABOVE_NORMAL ? -2 : prio == PLAT_PRIO_HIGHEST ? -5 : -10;
}

static int may_renice(int nice) {
    static int lowest = 100;
    int limit = __atomic_load_n(&lowest, __ATOMIC_RELAXED);
    if (limit == 100) {
        struct rlimit r;
        int l = !getrlimit(RLIMIT_NICE, &r) && r.rlim_cur != RLIM_INFINITY ? 20 - (int)r.rlim_cur : -20;
        pid_t tid = (pid_t)syscall(SYS_gettid);
        errno = 0;
        int cur = getpriority(PRIO_PROCESS, (id_t)tid);
        if (!errno && l > cur - 1 && !setpriority(PRIO_PROCESS, (id_t)tid, cur - 1)) {
            setpriority(PRIO_PROCESS, (id_t)tid, cur);
            l = -20;
        }
        __atomic_store_n(&lowest, l, __ATOMIC_RELAXED);
        limit = __atomic_load_n(&lowest, __ATOMIC_RELAXED);
    }
    return limit <= 0 && nice >= limit;
}

static void renice(pid_t tid, int prio) {
    int nice = nice_of(prio);
    if (tid > 0 && may_renice(nice)) setpriority(PRIO_PROCESS, (id_t)tid, nice);
}

void plat_thread_priority(int prio) { renice((pid_t)syscall(SYS_gettid), prio); }

void plat_thread_set_priority(PlatThread *t, int prio) { renice(__atomic_load_n(&t->tid, __ATOMIC_ACQUIRE), prio); }

int plat_thread_priority_get(void) {
    errno = 0;
    int nice = getpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid));
    if (errno) return PLAT_PRIO_NORMAL;
    return nice >= 19 ? PLAT_PRIO_IDLE : nice >= 4 ? PLAT_PRIO_LOWEST : nice >= 2 ? PLAT_PRIO_BELOW_NORMAL
         : nice >= 0 ? PLAT_PRIO_NORMAL : nice >= -2 ? PLAT_PRIO_ABOVE_NORMAL : nice >= -5 ? PLAT_PRIO_HIGHEST
         : PLAT_PRIO_TIME_CRITICAL;
}

void plat_yield(void) { sched_yield(); }

uint64_t plat_now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

uint64_t plat_counter(void) { return plat_now_ns(); }
uint64_t plat_counter_hz(void) { return 1000000000u; }

void plat_timer_1ms(void) { prctl(PR_SET_TIMERSLACK, 1000ul, 0, 0, 0); }
int plat_power_full(void) { return 0; }

#define PLAT_SPIN_NS 100000u

void plat_sleep_ns(uint64_t ns) {
    uint64_t end = plat_now_ns() + ns;
    if (ns > PLAT_SPIN_NS) {
        uint64_t at = end - PLAT_SPIN_NS;
        struct timespec ts = {(time_t)(at / 1000000000u), (long)(at % 1000000000u)};
        while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL) == EINTR) {}
    }
    while (plat_now_ns() < end) sched_yield();
}

void plat_wait_ns(uint64_t ns) {
    struct timespec ts = {(time_t)(ns / 1000000000u), (long)(ns % 1000000000u)};
    while (nanosleep(&ts, &ts) == -1 && errno == EINTR) {}
}

void plat_sleep_ms(uint32_t ms) {
    struct timespec ts = {(time_t)(ms / 1000), (long)(ms % 1000) * 1000000};
    while (nanosleep(&ts, &ts) == -1 && errno == EINTR) {}
}

#define LK_W 0x80000000u
#define LK_S 0x40000000u
#define LK_R 0x3fffffffu
#define LK_SPINS 64

static long futex(volatile uint32_t *w, int op, uint32_t val, const struct timespec *ts) {
    return syscall(SYS_futex, w, op | FUTEX_PRIVATE_FLAG, val, ts, NULL, 0);
}

static inline volatile uint32_t *lk(PlatMutex *m) { return (volatile uint32_t *)&m->p; }

static void lk_sleep(volatile uint32_t *w, uint32_t s) {
    if (!(s & LK_S) && !__atomic_compare_exchange_n(w, &s, s | LK_S, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) return;
    futex(w, FUTEX_WAIT, s | LK_S, NULL);
}

static void lk_wake(volatile uint32_t *w) {
    __atomic_fetch_and(w, ~LK_S, __ATOMIC_RELAXED);
    futex(w, FUTEX_WAKE, INT_MAX, NULL);
}

void plat_mutex_init(PlatMutex *m) { m->p = 0; }

int plat_mutex_trylock(PlatMutex *m) {
    volatile uint32_t *w = lk(m);
    uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
    while (!(s & (LK_W | LK_R)))
        if (__atomic_compare_exchange_n(w, &s, s | LK_W, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return 1;
    return 0;
}

void plat_lock_timing(PlatLockNote fn) { (void)fn; }
void plat_mutex_lock_at(PlatMutex *m, void *site) { (void)site; plat_mutex_lock(m); }

void plat_mutex_lock(PlatMutex *m) {
    volatile uint32_t *w = lk(m);
    for (int spin = 0;; spin++) {
        uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
        if (!(s & (LK_W | LK_R))) {
            if (__atomic_compare_exchange_n(w, &s, s | LK_W, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
            continue;
        }
        if (spin < LK_SPINS) plat_pause();
        else lk_sleep(w, s);
    }
}

void plat_mutex_unlock(PlatMutex *m) {
    volatile uint32_t *w = lk(m);
    uint32_t s = __atomic_fetch_and(w, ~LK_W, __ATOMIC_RELEASE);
    if (s & LK_S) lk_wake(w);
}

int plat_mutex_trylock_shared(PlatMutex *m) {
    volatile uint32_t *w = lk(m);
    uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
    while (!(s & (LK_W | LK_S)))
        if (__atomic_compare_exchange_n(w, &s, s + 1, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return 1;
    return 0;
}

void plat_mutex_lock_shared(PlatMutex *m) {
    volatile uint32_t *w = lk(m);
    for (int spin = 0;; spin++) {
        uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
        if (!(s & (LK_W | LK_S))) {
            if (__atomic_compare_exchange_n(w, &s, s + 1, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
            continue;
        }
        if (spin < LK_SPINS) plat_pause();
        else lk_sleep(w, s);
    }
}

void plat_mutex_unlock_shared(PlatMutex *m) {
    volatile uint32_t *w = lk(m);
    uint32_t s = __atomic_sub_fetch(w, 1, __ATOMIC_RELEASE);
    if (!(s & LK_R) && (s & LK_S)) lk_wake(w);
}

static inline volatile uint32_t *cv(PlatCond *c) { return (volatile uint32_t *)&c->p; }

void plat_cond_init(PlatCond *c) { c->p = 0; }

void plat_cond_wait(PlatCond *c, PlatMutex *m) {
    uint32_t seq = __atomic_load_n(cv(c), __ATOMIC_RELAXED);
    plat_mutex_unlock(m);
    futex(cv(c), FUTEX_WAIT, seq, NULL);
    plat_mutex_lock(m);
}

int plat_cond_wait_ns(PlatCond *c, PlatMutex *m, uint64_t ns) {
    uint32_t seq = __atomic_load_n(cv(c), __ATOMIC_RELAXED);
    struct timespec ts = {(time_t)(ns / 1000000000u), (long)(ns % 1000000000u)};
    plat_mutex_unlock(m);
    long r = futex(cv(c), FUTEX_WAIT, seq, &ts);
    int timed_out = r == -1 && errno == ETIMEDOUT;
    plat_mutex_lock(m);
    return !timed_out;
}

void plat_cond_signal(PlatCond *c) {
    __atomic_add_fetch(cv(c), 1, __ATOMIC_RELEASE);
    futex(cv(c), FUTEX_WAKE, 1, NULL);
}

void plat_cond_broadcast(PlatCond *c) {
    __atomic_add_fetch(cv(c), 1, __ATOMIC_RELEASE);
    futex(cv(c), FUTEX_WAKE, INT_MAX, NULL);
}

int plat_file_exists(const char *path) {
    struct stat st;
    return !stat(path, &st) && !S_ISDIR(st.st_mode);
}

int plat_dir_exists(const char *path) {
    struct stat st;
    return !stat(path, &st) && S_ISDIR(st.st_mode);
}

int plat_full_path(const char *path, char *out, size_t cap) {
    if (path[0] == '/') return snprintf(out, cap, "%s", path) < (int)cap;
    char cwd[PATH_MAX];
    if (!getcwd(cwd, sizeof cwd)) return 0;
    return snprintf(out, cap, "%s/%s", cwd, path) < (int)cap;
}

void plat_file_mkdir_p(const char *path) {
    char tmp[PATH_MAX];
    if (snprintf(tmp, sizeof tmp, "%s", path) >= (int)sizeof tmp) return;
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/' || *p == '\\') {
            char c = *p;
            *p = 0;
            mkdir(tmp, 0755);
            *p = c;
        }
    }
    mkdir(tmp, 0755);
}

static int write_all(int fd, const void *data, size_t n) {
    const uint8_t *p = data;
    while (n) {
        ssize_t k = write(fd, p, n);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return 0;
        p += k, n -= (size_t)k;
    }
    return 1;
}

uint8_t *plat_file_read(const char *path, uint64_t *size) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NULL;
    struct stat st;
    uint8_t *buf = NULL;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size < (1ll << 30)) {
        buf = malloc((size_t)st.st_size + 1);
        size_t got = 0;
        while (buf && got < (size_t)st.st_size) {
            ssize_t k = read(fd, buf + got, (size_t)st.st_size - got);
            if (k < 0 && errno == EINTR) continue;
            if (k <= 0) break;
            got += (size_t)k;
        }
        if (buf && got != (size_t)st.st_size) {
            free(buf);
            buf = NULL;
        }
        if (buf) {
            buf[st.st_size] = 0;
            *size = (uint64_t)st.st_size;
        }
    }
    close(fd);
    return buf;
}

int plat_file_write(const char *path, const void *data, size_t n) {
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return 0;
    int ok = write_all(fd, data, n);
    return close(fd) == 0 && ok;
}

PlatAppend *plat_append_open(const char *path) {
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_APPEND | O_CLOEXEC, 0644);
    return fd < 0 ? NULL : (PlatAppend *)(intptr_t)(fd + 1);
}

int plat_append_write(PlatAppend *f, const void *data, size_t n) {
    int fd = (int)(intptr_t)f - 1;
    ssize_t k;
    do k = write(fd, data, n);
    while (k < 0 && errno == EINTR);
    return k == (ssize_t)n;
}

static void sync_dir_of(const char *path) {
    char dir[PATH_MAX];
    if (snprintf(dir, sizeof dir, "%s", path) >= (int)sizeof dir) return;
    char *slash = strrchr(dir, '/');
    if (slash == dir) slash[1] = 0;
    else if (slash) *slash = 0;
    else strcpy(dir, ".");
    int fd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd >= 0) {
        fsync(fd);
        close(fd);
    }
}

int plat_file_replace(const char *from, const char *to, int durable) {
    if (rename(from, to)) return 0;
    if (durable) sync_dir_of(to);
    return 1;
}

static char lock_held[4][1100];
static int lock_fd[4];
static int lock_n;
static PlatMutex lock_lock = PLAT_MUTEX_INIT;

int plat_lock_file(const char *path) {
    plat_mutex_lock(&lock_lock);
    int r = 1, nheld = lock_n;
    for (int i = 0; i < nheld; i++)
        if (!strcmp(lock_held[i], path)) goto done;
    int fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
    if (fd < 0) {
        r = -1;
        goto done;
    }
    if (flock(fd, LOCK_EX | LOCK_NB)) {
        r = errno == EWOULDBLOCK ? 0 : -1;
        close(fd);
        goto done;
    }
    if (nheld < 4) {
        snprintf(lock_held[nheld], sizeof lock_held[0], "%s", path);
        lock_fd[nheld] = fd;
        lock_n = nheld + 1;
    }
done:
    plat_mutex_unlock(&lock_lock);
    return r;
}

void plat_unlock_file(const char *path) {
    plat_mutex_lock(&lock_lock);
    for (int i = 0; i < lock_n; i++)
        if (!strcmp(lock_held[i], path)) {
            close(lock_fd[i]);
            lock_n--;
            memmove(&lock_held[i], &lock_held[i + 1], sizeof lock_held[0] * (size_t)(lock_n - i));
            memmove(&lock_fd[i], &lock_fd[i + 1], sizeof lock_fd[0] * (size_t)(lock_n - i));
            break;
        }
    plat_mutex_unlock(&lock_lock);
}

static int write_swap(const char *path, const void *data, size_t n, int durable) {
    if (access(path, W_OK) && errno != ENOENT) return 0;
    char tmp[PATH_MAX + 48];
    int len = snprintf(tmp, sizeof tmp, "%s.%u.%u.tmp", path, plat_process_id(), plat_thread_id());
    if (len < 0 || len >= (int)sizeof tmp) return 0;
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return 0;
    int ok = write_all(fd, data, n) && (!durable || fsync(fd) == 0);
    ok = close(fd) == 0 && ok;
    if (ok && !rename(tmp, path)) {
        if (durable) sync_dir_of(path);
        return 1;
    }
    unlink(tmp);
    return 0;
}

int plat_file_write_atomic(const char *path, const void *data, size_t n) { return write_swap(path, data, n, 1); }

int plat_file_write_cached(const char *path, const void *data, size_t n) { return write_swap(path, data, n, 0); }

struct PlatFileSwap {
    int fd;
    void *view;
    size_t n;
    char tmp[PATH_MAX + 48], path[PATH_MAX];
};

void *plat_file_swap_begin(const char *path, size_t n, PlatFileSwap **swap) {
    if (!n || (access(path, W_OK) && errno != ENOENT)) return NULL;
    PlatFileSwap *s = calloc(1, sizeof *s);
    int len = s ? snprintf(s->tmp, sizeof s->tmp, "%s.%u.%u.tmp", path, plat_process_id(), plat_thread_id()) : -1;
    if (len < 0 || len >= (int)sizeof s->tmp || strlen(path) >= sizeof s->path) {
        free(s);
        return NULL;
    }
    strcpy(s->path, path);
    s->n = n;
    s->fd = open(s->tmp, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (s->fd < 0) {
        free(s);
        return NULL;
    }
    void *v = posix_fallocate(s->fd, 0, (off_t)n) ? MAP_FAILED : mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_SHARED, s->fd, 0);
    if (v == MAP_FAILED) {
        close(s->fd);
        unlink(s->tmp);
        free(s);
        return NULL;
    }
    s->view = v;
    *swap = s;
    return v;
}

int plat_file_swap_end(PlatFileSwap *s, size_t used, int ok) {
    ok = ok && used && used <= s->n && msync(s->view, used, MS_SYNC) == 0;
    munmap(s->view, s->n);
    ok = ok && (used == s->n || ftruncate(s->fd, (off_t)used) == 0) && fsync(s->fd) == 0;
    ok = close(s->fd) == 0 && ok;
    ok = ok && rename(s->tmp, s->path) == 0;
    if (ok) sync_dir_of(s->path);
    else unlink(s->tmp);
    free(s);
    return ok;
}

int plat_file_flush(const char *path) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    int ok = fsync(fd) == 0;
    close(fd);
    return ok;
}

int plat_file_sync(FILE *f) { return !fflush(f) && !fsync(fileno(f)); }

void plat_file_delete(const char *path) { unlink(path); }

int plat_file_truncate(const char *path, uint64_t size) { return truncate(path, (off_t)size) == 0; }

int64_t plat_file_size(const char *path) {
    struct stat st;
    return stat(path, &st) ? -1 : (int64_t)st.st_size;
}

int plat_file_set_readonly(const char *path, int on) {
    struct stat st;
    if (stat(path, &st)) return 0;
    mode_t m = on ? st.st_mode & ~(mode_t)0222 : st.st_mode | S_IWUSR;
    return chmod(path, m & 07777) == 0;
}

int plat_file_private(const char *path) {
    struct stat st;
    if (stat(path, &st)) return 0;
    return chmod(path, S_ISDIR(st.st_mode) ? 0700 : 0600) == 0;
}

int plat_file_list(const char *dir, const char *ext, int (*cb)(const char *name, void *ctx), void *ctx) {
    DIR *d = opendir(dir);
    if (!d) return 0;
    size_t el = strlen(ext);
    for (struct dirent *e; (e = readdir(d));) {
        size_t n = strlen(e->d_name);
        if (n < el || strcmp(e->d_name + n - el, ext) || e->d_name[0] == '.') continue;
        if (!cb(e->d_name, ctx)) break;
    }
    closedir(d);
    return 1;
}

#define PG 4096ull
#define PS_LIMIT (1ull << 39)
enum { PS_FREE, PS_RESERVED, PS_NONE, PS_READ, PS_RW };
static uint8_t *pstate;
static int ww_fd = -1, pm_fd = -1;
static PlatMutex vm_lock = PLAT_MUTEX_INIT;

static void ps_set(uint64_t addr, uint64_t n, uint8_t v) {
    if (addr < PS_LIMIT) memset(pstate + addr / PG, v, (size_t)((n + PG - 1) / PG));
}

#if __has_include(<linux/udmabuf.h>)
#include <linux/udmabuf.h>
#else
struct udmabuf_create { __u32 memfd; __u32 flags; __u64 offset; __u64 size; };
#define UDMABUF_FLAGS_CLOEXEC 0x01
#define UDMABUF_CREATE _IOW('u', 0x42, struct udmabuf_create)
#endif
#define GM_RES_MAX 4
typedef struct { uint64_t addr, n, off; } GmRes;
typedef struct { uint64_t lo, hi; } GmPin;
static int gm_state;
static int gm_fd = -1, gm_udev = -1;
static uint64_t gm_size, gm_limit;
static GmRes gm_res[GM_RES_MAX];
static int gm_nres;
static GmPin *gm_pins;
static int gm_npins, gm_cpins;
static char gm_note[200];

static uint64_t udmabuf_limit(void) {
    uint64_t mib;
    if (!read_u64_file("/sys/module/udmabuf/parameters/size_limit_mb", &mib)) mib = 64;
    return (mib < (1ull << 40) ? mib : 1ull << 40) << 20;
}

static void gm_open(void) {
    const char *e = cfg_env("NX2SARIA_DMABUF");
    int asked = e && !strcmp(e, "1");
    gm_state = -1;
    if (e && !strcmp(e, "0")) return;
    if (!asked && !access("/sys/module/nvidia", F_OK)) {
        snprintf(gm_note, sizeof gm_note, "NVIDIA's kernel module is loaded (NX2SARIA_DMABUF=1 makes it a memfd's anyway)");
        return;
    }
    gm_udev = open("/dev/udmabuf", O_RDWR | O_CLOEXEC);
    if (gm_udev < 0) {
        snprintf(gm_note, sizeof gm_note, "/dev/udmabuf cannot be opened (%s)", strerror(errno));
        fprintf(stderr, "platform: guest memory as dma-bufs (NX2SARIA_DMABUF): %s: guest memory stays private\n", gm_note);
        return;
    }
    gm_limit = udmabuf_limit();
    if (!asked && gm_limit < (1ull << 30)) {
        snprintf(gm_note, sizeof gm_note, "udmabuf's size_limit_mb is %llu, below the 1024 a pool of the game may need "
                 "(/sys/module/udmabuf/parameters/size_limit_mb)", (unsigned long long)(gm_limit >> 20));
        close(gm_udev), gm_udev = -1;
        return;
    }
    gm_fd = (int)syscall(SYS_memfd_create, "nx2navi-guest", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (gm_fd < 0) {
        snprintf(gm_note, sizeof gm_note, "no memfd (%s)", strerror(errno));
        fprintf(stderr, "platform: guest memory as dma-bufs (NX2SARIA_DMABUF): %s: guest memory stays private\n", gm_note);
        close(gm_udev), gm_udev = -1;
        return;
    }
    gm_state = 1;
}

static int gm_find(uint64_t addr, uint64_t n) {
    for (int i = 0; i < gm_nres; i++)
        if (addr >= gm_res[i].addr && n <= gm_res[i].n && addr - gm_res[i].addr <= gm_res[i].n - n) return i;
    return -1;
}

static int gm_pinned_run(uint64_t x, uint64_t limit, uint64_t *end) {
    uint64_t cur = x;
    for (int grew = 1; grew && cur < limit;) {
        grew = 0;
        for (int i = 0; i < gm_npins; i++)
            if (gm_pins[i].lo <= cur && cur < gm_pins[i].hi) cur = gm_pins[i].hi, grew = 1;
    }
    if (cur > x) {
        *end = cur < limit ? cur : limit;
        return 1;
    }
    uint64_t next = limit;
    for (int i = 0; i < gm_npins; i++)
        if (gm_pins[i].lo > x && gm_pins[i].lo < next) next = gm_pins[i].lo;
    *end = next;
    return 0;
}

static int gm_punch(int gi, uint64_t addr, uint64_t n) {
    return !fallocate(gm_fd, FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE, (off_t)(gm_res[gi].off + addr - gm_res[gi].addr),
                      (off_t)n);
}

static int gm_decommit(int gi, uint64_t addr, uint64_t n) {
    uint64_t end = addr + n;
    for (uint64_t x = addr, y; x < end; x = y) {
        if (!gm_pinned_run(x, end, &y)) {
            if (!gm_punch(gi, x, y - x)) return 0;
            continue;
        }
        for (uint64_t a = x, b; a < y; a = b) {
            uint8_t v = pstate[a / PG];
            for (b = a + PG; b < y && pstate[b / PG] == v; b += PG) {}
            if (v < PS_NONE) continue;
            if (v != PS_RW && mprotect((void *)(uintptr_t)a, b - a, PROT_READ | PROT_WRITE)) return 0;
            memset((void *)(uintptr_t)a, 0, b - a);
        }
    }
    if (mprotect((void *)(uintptr_t)addr, n, PROT_NONE)) return 0;
    ps_set(addr, n, PS_RESERVED);
    return 1;
}

int plat_mem_dmabuf_ok(uint64_t *limit, uint64_t *any, const char **why) {
    plat_mutex_lock(&vm_lock);
    int ok = gm_state > 0 && gm_nres > 0;
    *limit = gm_limit;
    *any = gm_nres ? gm_res[0].addr : 0;
    *why = ok ? "" : gm_state > 0 ? "the memfd could not back a reservation" : gm_note;
    plat_mutex_unlock(&vm_lock);
    return ok;
}

int plat_mem_dmabuf(uint64_t addr, uint64_t n) {
    if (!n || ((addr | n) & (PG - 1))) return -1;
    plat_mutex_lock(&vm_lock);
    int gi = gm_state > 0 && n <= gm_limit ? gm_find(addr, n) : -1, fd = -1, err = EINVAL;
    if (gi >= 0 && gm_npins == gm_cpins) {
        int c = gm_cpins ? gm_cpins * 2 : 64;
        GmPin *p = realloc(gm_pins, (size_t)c * sizeof *p);
        if (p) gm_pins = p, gm_cpins = c;
    }
    if (gi >= 0 && gm_npins < gm_cpins) {
        struct udmabuf_create c = {.memfd = (__u32)gm_fd, .flags = UDMABUF_FLAGS_CLOEXEC,
                                   .offset = gm_res[gi].off + addr - gm_res[gi].addr, .size = n};
        fd = ioctl(gm_udev, UDMABUF_CREATE, &c);
        err = errno;
        if (fd >= 0) gm_pins[gm_npins++] = (GmPin){addr, addr + n};
    }
    plat_mutex_unlock(&vm_lock);
    if (fd < 0) errno = err;
    return fd;
}

void plat_mem_dmabuf_done(uint64_t addr, uint64_t n) {
    plat_mutex_lock(&vm_lock);
    for (int i = 0; i < gm_npins; i++)
        if (gm_pins[i].lo == addr && gm_pins[i].hi == addr + n) {
            gm_pins[i] = gm_pins[--gm_npins];
            break;
        }
    int gi = gm_find(addr, n);
    uint64_t end = addr + n;
    for (uint64_t x = addr, y; gi >= 0 && x < end; x = y) {
        if (gm_pinned_run(x, end, &y)) continue;
        for (uint64_t a = x, b; a < y; a = b) {
            uint8_t v = pstate[a / PG];
            for (b = a + PG; b < y && pstate[b / PG] == v; b += PG) {}
            if (v < PS_NONE) gm_punch(gi, a, b - a);
        }
    }
    plat_mutex_unlock(&vm_lock);
}

static int ww_tried, ww_result = -1, ww_err;
static char ww_release[65], ww_why[160];

static void ww_open(void) {
    ww_tried = 1;
    struct utsname u;
    snprintf(ww_release, sizeof ww_release, "%s", uname(&u) ? "" : u.release);
    const char *forced = cfg_env("NX2SARIA_TEST_NO_UFFD");
    if (forced && *forced && strcmp(forced, "0")) {
        ww_err = strcmp(forced, "1") ? EINVAL : ENOSYS;
        if (ww_err == EINVAL) snprintf(ww_release, sizeof ww_release, "%s", forced);
        snprintf(ww_why, sizeof ww_why, "%s; forced by NX2SARIA_TEST_NO_UFFD=%s", strerror(ww_err), forced);
        ww_result = ww_verdict(ww_release, ww_err);
        return;
    }
    int fd = (int)syscall(SYS_userfaultfd, O_CLOEXEC | O_NONBLOCK | UFFD_USER_MODE_ONLY);
    struct uffdio_api api = {.api = UFFD_API,
                             .features = UFFD_FEATURE_WP_ASYNC | UFFD_FEATURE_WP_UNPOPULATED};
    if (fd < 0 || ioctl(fd, UFFDIO_API, &api)) {
        ww_err = errno ? errno : EINVAL;
        snprintf(ww_why, sizeof ww_why, "%s", strerror(ww_err));
        ww_result = ww_verdict(ww_release, ww_err);
        if (fd >= 0) close(fd);
        return;
    }
    pm_fd = open("/proc/self/pagemap", O_RDONLY | O_CLOEXEC);
    if (pm_fd < 0) {
        ww_err = errno ? errno : EINVAL;
        snprintf(ww_why, sizeof ww_why, "/proc/self/pagemap: %s", strerror(ww_err));
        ww_result = WW_REFUSED;
        close(fd);
        return;
    }
    ww_fd = fd;
    ww_result = WW_ON;
}

int plat_write_watch_state(char *release, size_t cap) {
    plat_mutex_lock(&vm_lock);
    int r = ww_result;
    if (cap) snprintf(release, cap, "%s", ww_release[0] ? ww_release : "(version unknown)");
    plat_mutex_unlock(&vm_lock);
    return r;
}

int plat_write_watch_note(char *out, size_t cap) {
    plat_mutex_lock(&vm_lock);
    int r = ww_result;
    if (r >= 0) ww_note(r, ww_release, ww_why, out, cap);
    plat_mutex_unlock(&vm_lock);
    return r >= 0;
}

int plat_mem_reserve(uint64_t addr, uint64_t n, int watch) {
    plat_mutex_lock(&vm_lock);
    if (!pstate) {
        void *p = mmap(NULL, PS_LIMIT / PG, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
        pstate = p == MAP_FAILED ? NULL : p;
    }
    if (watch && !ww_tried) ww_open();
    if (watch && !gm_state) gm_open();
    int shared = watch && gm_state > 0 && gm_nres < GM_RES_MAX;
    void *p = pstate && addr + n <= PS_LIMIT
                  ? mmap((void *)(uintptr_t)addr, n, PROT_NONE,
                         (shared ? MAP_SHARED : MAP_PRIVATE | MAP_ANONYMOUS) | MAP_NORESERVE | MAP_FIXED_NOREPLACE,
                         shared ? gm_fd : -1, shared ? (off_t)gm_size : 0)
                  : MAP_FAILED;
    int ok = p == (void *)(uintptr_t)addr;
    if (p != MAP_FAILED && !ok) munmap(p, n);
    if (ok && shared) {
        if (ftruncate(gm_fd, (off_t)(gm_size + n)) || (!gm_nres && fcntl(gm_fd, F_ADD_SEALS, F_SEAL_SHRINK))) {
            fprintf(stderr, "platform: the memfd for %#llx+%#llx failed (%s): private memory there\n",
                    (unsigned long long)addr, (unsigned long long)n, strerror(errno));
            munmap(p, n);
            p = mmap((void *)(uintptr_t)addr, n, PROT_NONE,
                     MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_FIXED_NOREPLACE, -1, 0);
            ok = p == (void *)(uintptr_t)addr;
            if (p != MAP_FAILED && !ok) munmap(p, n);
        } else {
            gm_res[gm_nres++] = (GmRes){addr, n, gm_size};
            gm_size += n;
        }
    }
    if (ok) {
        ps_set(addr, n, PS_RESERVED);
        if (watch) madvise(p, n, MADV_NOHUGEPAGE);
        struct uffdio_register reg = {.range = {addr, n}, .mode = UFFDIO_REGISTER_MODE_WP};
        if (watch && ww_fd >= 0 && ioctl(ww_fd, UFFDIO_REGISTER, &reg))
            fprintf(stderr, "platform: write watch over %#llx+%#llx failed (%s)\n", (unsigned long long)addr,
                    (unsigned long long)n, strerror(errno));
    }
    plat_mutex_unlock(&vm_lock);
    return ok;
}

void *plat_mem_alloc(size_t n) {
    void *p = mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    return p == MAP_FAILED ? NULL : p;
}

int plat_mem_commit(uint64_t addr, size_t n, uint32_t *error) {
    int locked = gm_nres > 0 && gm_find(addr, n) >= 0;
    if (locked) plat_mutex_lock(&vm_lock);
    int ok = !mprotect((void *)(uintptr_t)addr, n, PROT_READ | PROT_WRITE);
    if (ok) ps_set(addr, n, PS_RW);
    else if (error) *error = (uint32_t)errno;
    if (locked) plat_mutex_unlock(&vm_lock);
    return ok;
}

void plat_mem_commit_error(uint32_t error, char *out, size_t cap) {
    const char *name;
    char message[96];
    switch (error) {
    case ENOMEM: name = "ENOMEM"; break;
    case EACCES: name = "EACCES"; break;
    case EINVAL: name = "EINVAL"; break;
    default: name = strerror_r((int)error, message, sizeof message); break;
    }
    snprintf(out, cap, "Linux could not commit the requested memory: errno %u (%s)", error, name);
}

int plat_mem_decommit(uint64_t addr, uint64_t n) {
    if (gm_nres > 0) {
        plat_mutex_lock(&vm_lock);
        int gi = gm_find(addr, n), ok = gi >= 0 && gm_decommit(gi, addr, n);
        plat_mutex_unlock(&vm_lock);
        if (gi >= 0) return ok;
    }
    if (madvise((void *)(uintptr_t)addr, n, MADV_DONTNEED) || mprotect((void *)(uintptr_t)addr, n, PROT_NONE)) return 0;
    ps_set(addr, n, PS_RESERVED);
    return 1;
}

int plat_mem_protect(uint64_t addr, uint64_t n, int prot) {
    int p = prot == PLAT_PROT_RW ? PROT_READ | PROT_WRITE : prot == PLAT_PROT_READ ? PROT_READ : PROT_NONE;
    if (mprotect((void *)(uintptr_t)addr, n, p)) return 0;
    ps_set(addr, n, (uint8_t)(PS_NONE + prot));
    return 1;
}

int plat_mem_state(uint64_t addr, uint64_t limit, uint64_t *end) {
    if (!pstate || addr >= PS_LIMIT) {
        *end = limit;
        return PLAT_MEM_FREE;
    }
    uint64_t lim = limit < PS_LIMIT ? limit : PS_LIMIT, i = addr / PG;
    uint8_t v = pstate[i];
    while ((i + 1) * PG < lim && pstate[i + 1] == v) i++;
    *end = (i + 1) * PG < lim ? (i + 1) * PG : lim;
    return v == PS_FREE ? PLAT_MEM_FREE : v == PS_RESERVED ? PLAT_MEM_RESERVED : v - PS_NONE;
}

int plat_mem_census(uint64_t *priv, uint64_t *wc, uint64_t *wc_allocs) {
    *priv = *wc = *wc_allocs = 0;
    return 0;
}

int plat_mem_prepare_write(uint64_t addr, uint64_t n) {
    if (ww_fd < 0 || !n || addr >= PS_LIMIT || n > PS_LIMIT - addr) return 0;
    uint64_t lo = addr & ~(PG - 1), hi = (addr + n + PG - 1) & ~(PG - 1);
    struct uffdio_writeprotect wp = {.range = {lo, hi - lo}, .mode = 0};
    return ioctl(ww_fd, UFFDIO_WRITEPROTECT, &wp) == 0;
}

uint64_t plat_mem_written(uint64_t addr, uint64_t n, uint64_t *pages, uint64_t max, int reset) {
    if (!max || !n) return 0;
    if (ww_fd < 0) return UINT64_MAX;
    struct page_region r[256];
    uint64_t got = 0;
    for (uint64_t at = addr, end = addr + n; at < end && got < max;) {
        struct pm_scan_arg arg = {.size = sizeof arg,
                                  .flags = reset ? PM_SCAN_WP_MATCHING | PM_SCAN_CHECK_WPASYNC : 0,
                                  .start = at, .end = end, .vec = (uint64_t)(uintptr_t)r, .vec_len = 256,
                                  .max_pages = max - got,
                                  .category_inverted = PAGE_IS_PFNZERO,
                                  .category_mask = PAGE_IS_WRITTEN | PAGE_IS_PFNZERO,
                                  .category_anyof_mask = PAGE_IS_PRESENT | PAGE_IS_SWAPPED,
                                  .return_mask = PAGE_IS_WRITTEN};
        long k = ioctl(pm_fd, PAGEMAP_SCAN, &arg);
        if (k < 0) return UINT64_MAX;
        for (long i = 0; i < k; i++)
            for (uint64_t p = r[i].start; p < r[i].end && got < max; p += PG) pages[got++] = p;
        if (arg.walk_end <= at) break;
        at = arg.walk_end;
    }
    return got;
}

static int (*fault_hook)(uint64_t addr);
static int (*access_hook)(uint64_t addr, int write, uint64_t ip);
static void (*crash_fn)(const PlatCrash *c);

static void fault_handler(int sig, siginfo_t *si, void *uc) {
    ucontext_t *u = uc;
    long err = u->uc_mcontext.gregs[REG_ERR];
    int sent = si->si_code <= 0;
    if (!sent && sig == SIGSEGV && access_hook && !(err & 16) &&
        access_hook((uint64_t)(uintptr_t)si->si_addr, (err & 2) != 0, (uint64_t)u->uc_mcontext.gregs[REG_RIP]))
        return;
    if (!sent && sig == SIGSEGV && fault_hook && (err & 2) && fault_hook((uint64_t)(uintptr_t)si->si_addr)) return;
    uintptr_t rip = (uintptr_t)u->uc_mcontext.gregs[REG_RIP];
    Dl_info at, self;
    if (crash_fn) {
        int found = dladdr((void *)rip, &at) && at.dli_fname;
        const char *what = sent ? (sig == SIGSEGV ? "signal SIGSEGV" : sig == SIGBUS ? "signal SIGBUS"
                                   : sig == SIGILL ? "signal SIGILL" : "signal SIGFPE")
                           : sig == SIGSEGV ? "access violation" : sig == SIGBUS ? "bus error"
                           : sig == SIGILL ? "illegal instruction" : "arithmetic exception";
        PlatCrash c = {what, (uint32_t)sig, rip, found ? rip - (uintptr_t)at.dli_fbase : rip, -1, 0};
        if (!found) {
            c.module = "";
        } else if (!dladdr((void *)plat_crash_hook, &self) || at.dli_fbase != self.dli_fbase) {
            const char *n = strrchr(at.dli_fname, '/');
            c.module = n ? n + 1 : at.dli_fname;
        }
        if (sent)
            c.sent = si->si_pid == getpid() ? 2 : 1, c.sender = (int)si->si_pid;
        else if (sig == SIGSEGV || sig == SIGBUS)
            c.access = (err & 16) ? 8 : (err & 2) ? 1 : 0, c.addr = (uint64_t)(uintptr_t)si->si_addr;
        crash_fn(&c);
    }
    signal(sig, SIG_DFL);
}

static void fault_install(void) {
    static int done;
    if (done) return;
    done = 1;
    alt_stack();
    struct sigaction sa = {.sa_sigaction = fault_handler, .sa_flags = SA_SIGINFO | SA_ONSTACK | SA_NODEFER};
    sigemptyset(&sa.sa_mask);
    sigaction(SIGSEGV, &sa, NULL);
    sigaction(SIGBUS, &sa, NULL);
    sigaction(SIGILL, &sa, NULL);
    sigaction(SIGFPE, &sa, NULL);
}

void plat_mem_fault_hook(int (*fn)(uint64_t addr)) {
    fault_hook = fn;
    fault_install();
}

void plat_mem_access_hook(int (*fn)(uint64_t addr, int write, uint64_t ip)) {
    access_hook = fn;
    fault_install();
}

void plat_crash_context(const char *s) { (void)s; }
int plat_crash_filter_reassert(char *who, size_t n) { (void)who, (void)n; return 0; }
const char *plat_crash_context_get(void) { return NULL; }

_Static_assert(sizeof(PlatJmp) == 72 && __builtin_offsetof(PlatJmp, mxcsr) == 64, "plat_jmp_save layout");
__asm__(".text\n"
        ".globl plat_jmp_save\n"
        ".type plat_jmp_save, @function\n"
        ".p2align 4\n"
        "plat_jmp_save:\n"
        "    movq %rbx, 0(%rdi)\n"
        "    movq %rbp, 8(%rdi)\n"
        "    movq %r12, 16(%rdi)\n"
        "    movq %r13, 24(%rdi)\n"
        "    movq %r14, 32(%rdi)\n"
        "    movq %r15, 40(%rdi)\n"
        "    leaq 8(%rsp), %rdx\n"
        "    movq %rdx, 48(%rdi)\n"
        "    movq (%rsp), %rdx\n"
        "    movq %rdx, 56(%rdi)\n"
        "    stmxcsr 64(%rdi)\n"
        "    fnstcw 68(%rdi)\n"
        "    xorl %eax, %eax\n"
        "    ret\n"
        ".size plat_jmp_save, .-plat_jmp_save\n"
        ".globl plat_jmp_go\n"
        ".type plat_jmp_go, @function\n"
        ".p2align 4\n"
        "plat_jmp_go:\n"
        "    movq 0(%rdi), %rbx\n"
        "    movq 8(%rdi), %rbp\n"
        "    movq 16(%rdi), %r12\n"
        "    movq 24(%rdi), %r13\n"
        "    movq 32(%rdi), %r14\n"
        "    movq 40(%rdi), %r15\n"
        "    ldmxcsr 64(%rdi)\n"
        "    fldcw 68(%rdi)\n"
        "    movq 48(%rdi), %rsp\n"
        "    movl $1, %eax\n"
        "    jmpq *56(%rdi)\n"
        ".size plat_jmp_go, .-plat_jmp_go\n");

typedef struct {
    PlatJmp *out;
    int (*want)(uintptr_t rip, void *arg);
    void *arg;
    int n, found;
} FrameWalk;

static _Unwind_Reason_Code frame_step(struct _Unwind_Context *ctx, void *p) {
    FrameWalk *w = p;
    uintptr_t ip = _Unwind_GetIP(ctx), sp = _Unwind_GetCFA(ctx);
    if (w->n++ == 0) return _URC_NO_REASON;
    if (!ip || w->n > 256) return _URC_END_OF_STACK;
    if (!w->want(ip, w->arg)) return _URC_NO_REASON;
    PlatJmp *o = w->out;
    o->gpr[0] = _Unwind_GetGR(ctx, 3), o->gpr[1] = _Unwind_GetGR(ctx, 6);
    for (int r = 12; r <= 15; r++) o->gpr[2 + r - 12] = _Unwind_GetGR(ctx, r);
    o->gpr[6] = sp, o->gpr[7] = ip;
    __asm__ volatile("stmxcsr %0\n\tfnstcw %1" : "=m"(o->mxcsr), "=m"(o->fpcw));
    w->found = 1;
    return _URC_END_OF_STACK;
}

__attribute__((noinline)) int plat_frame_capture(PlatJmp *out, int (*want)(uintptr_t rip, void *arg), void *arg) {
    FrameWalk w = {out, want, arg, 0, 0};
    _Unwind_Backtrace(frame_step, &w);
    return w.found;
}

void plat_crash_hook(void (*fn)(const PlatCrash *c)) {
    crash_fn = fn;
    fault_install();
}

void plat_reexec(void) {
    static char args[16384];
    char *argv[256];
    int argc = 0;
    FILE *f = fopen("/proc/self/cmdline", "rb");
    size_t n = f ? fread(args, 1, sizeof args - 1, f) : 0;
    if (f) fclose(f);
    args[n] = 0;
    for (size_t i = 0; i < n && argc < 255; i += strlen(args + i) + 1) argv[argc++] = args + i;
    argv[argc] = NULL;
    fflush(stdout);
    fflush(stderr);
    execv("/proc/self/exe", argv);
    fprintf(stderr, "FATAL: re-running the process failed (%s)\n", strerror(errno));
    _exit(70);
}

int plat_mem_read(uint64_t addr, void *out, size_t n) {
    struct iovec local = {out, n}, remote = {(void *)(uintptr_t)addr, n};
    return process_vm_readv(getpid(), &local, 1, &remote, 1, 0) == (ssize_t)n;
}

int plat_mem_resident(uint64_t addr, uint64_t n, uint8_t *vec) {
    uint64_t lo = addr & ~(uint64_t)(PG - 1), hi = (addr + n + PG - 1) & ~(uint64_t)(PG - 1);
    unsigned char v[256];
    size_t pages = (size_t)((hi - lo) / PG);
    if (!n || pages > sizeof v || mincore((void *)(uintptr_t)lo, (size_t)(hi - lo), v) != 0) return 0;
    for (size_t i = 0; i < pages; i++) vec[i] = v[i] & 1;
    return 1;
}

int plat_mem_readable(uint64_t addr, uint64_t n) {
    uint8_t b;
    uint64_t end = addr + (n ? n : 1);
    for (uint64_t a = addr; a < end; a = (a | 4095) + 1)
        if (!plat_mem_read(a, &b, 1)) return 0;
    return 1;
}

void *plat_aligned_alloc(size_t size, size_t align) {
    void *p = NULL;
    return posix_memalign(&p, align < sizeof(void *) ? sizeof(void *) : align, size) ? NULL : p;
}

void plat_aligned_free(void *p) { free(p); }

PlatFile *plat_file_open(const char *path) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    return fd < 0 ? NULL : (PlatFile *)(intptr_t)(fd + 1);
}

PlatFile *plat_file_open_unbuffered(const char *path) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_DIRECT);
    return fd < 0 ? NULL : (PlatFile *)(intptr_t)(fd + 1);
}

static int fd_of(PlatFile *f) { return (int)(intptr_t)f - 1; }

void plat_file_close(PlatFile *f) {
    if (f) close(fd_of(f));
}

int64_t plat_file_pread(PlatFile *f, void *buf, uint32_t n, uint64_t off) {
    ssize_t k;
    do k = pread(fd_of(f), buf, n, (off_t)off);
    while (k < 0 && errno == EINTR);
    return k >= 0 ? k : errno == EFAULT ? -2 : -1;
}

int plat_file_id(PlatFile *f, PlatFileId *out) {
    struct stat st;
    if (fstat(fd_of(f), &st)) return 0;
    *out = (PlatFileId){(uint64_t)st.st_dev, (uint64_t)st.st_ino, (uint64_t)st.st_size,
                        (uint64_t)st.st_mtim.tv_sec * 1000000000u + (uint64_t)st.st_mtim.tv_nsec,
                        (uint64_t)st.st_ctim.tv_sec * 1000000000u + (uint64_t)st.st_ctim.tv_nsec};
    return 1;
}

const void *plat_file_map(PlatFile *f) {
    struct stat st;
    if (fstat(fd_of(f), &st) || !st.st_size) return NULL;
    void *v = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_SHARED, fd_of(f), 0);
    return v == MAP_FAILED ? NULL : v;
}

int plat_fs_os_error(void) { return errno; }

static int fs_err(int e) {
    switch (e) {
    case ENOENT: case ENOTDIR: return PLAT_FS_NOT_FOUND;
    case EEXIST: return PLAT_FS_EXISTS;
    case ENOTEMPTY: return PLAT_FS_NOT_EMPTY;
    case EBUSY: case ETXTBSY: return PLAT_FS_BUSY;
    default: return PLAT_FS_ERROR;
    }
}

int plat_fs_kind(const char *path) {
    struct stat st;
    if (lstat(path, &st)) return PLAT_FS_MISSING;
    return S_ISLNK(st.st_mode) ? PLAT_FS_LINK : S_ISDIR(st.st_mode) ? PLAT_FS_DIR : PLAT_FS_FILE;
}

int plat_fs_mkdir(const char *path) { return mkdir(path, 0755) ? fs_err(errno) : PLAT_FS_OK; }

int plat_fs_rmdir(const char *path) {
    struct stat st;
    if (!lstat(path, &st) && S_ISLNK(st.st_mode)) return unlink(path) ? fs_err(errno) : PLAT_FS_OK;
    return rmdir(path) ? fs_err(errno) : PLAT_FS_OK;
}

int plat_fs_unlink(const char *path) { return unlink(path) ? fs_err(errno) : PLAT_FS_OK; }

int plat_fs_rename(const char *from, const char *to, int durable) {
    if (syscall(SYS_renameat2, AT_FDCWD, from, AT_FDCWD, to, RENAME_NOREPLACE)) {
        if (errno != EINVAL && errno != ENOSYS) return fs_err(errno);
        if (plat_fs_kind(to) != PLAT_FS_MISSING) return PLAT_FS_EXISTS;
        if (rename(from, to)) return fs_err(errno);
    }
    if (durable) {
        sync_dir_of(from);
        sync_dir_of(to);
    }
    return PLAT_FS_OK;
}

int plat_fs_link(const char *existing, const char *path) { return link(existing, path) ? fs_err(errno) : PLAT_FS_OK; }

int plat_fs_links(const char *path) {
    struct stat st;
    return stat(path, &st) ? 0 : (int)st.st_nlink;
}

void plat_fs_sync_dir(const char *path) {
    int fd = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd >= 0) {
        fsync(fd);
        close(fd);
    }
}

void plat_fs_busy_reason(const char *dir, char *out, size_t cap) {
    (void)dir;
    if (cap) *out = 0;
}

int plat_fs_list(const char *dir, int (*cb)(const char *name, int kind, uint64_t size, void *ctx), void *ctx) {
    DIR *d = opendir(dir);
    if (!d) return fs_err(errno);
    for (struct dirent *e; (e = readdir(d));) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        struct stat st;
        if (fstatat(dirfd(d), e->d_name, &st, AT_SYMLINK_NOFOLLOW)) continue;
        int kind = S_ISLNK(st.st_mode) ? PLAT_FS_LINK : S_ISDIR(st.st_mode) ? PLAT_FS_DIR : PLAT_FS_FILE;
        if (!cb(e->d_name, kind, kind == PLAT_FS_FILE ? (uint64_t)st.st_size : 0, ctx)) break;
    }
    closedir(d);
    return PLAT_FS_OK;
}

PlatFile *plat_fs_open(const char *path, int write, int *err) {
    struct stat st;
    int fd = open(path, (write ? O_RDWR : O_RDONLY) | O_CLOEXEC);
    if (fd >= 0 && (fstat(fd, &st) || !S_ISREG(st.st_mode))) {
        close(fd);
        fd = -1, errno = ENOENT;
    }
    if (fd < 0 && err) *err = fs_err(errno);
    return fd < 0 ? NULL : (PlatFile *)(intptr_t)(fd + 1);
}

PlatFile *plat_fs_create(const char *path, int *err) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
    if (fd < 0 && err) *err = fs_err(errno);
    return fd < 0 ? NULL : (PlatFile *)(intptr_t)(fd + 1);
}

int64_t plat_file_pwrite(PlatFile *f, const void *buf, uint32_t n, uint64_t off) {
    ssize_t k;
    do k = pwrite(fd_of(f), buf, n, (off_t)off);
    while (k < 0 && errno == EINTR);
    return k;
}

int plat_file_set_size(PlatFile *f, uint64_t size) { return ftruncate(fd_of(f), (off_t)size) ? fs_err(errno) : 0; }

int plat_file_fsync(PlatFile *f) { return fsync(fd_of(f)) == 0; }

int plat_temp_dir(char *out, size_t cap) {
    const char *t = getenv("TMPDIR");
    if (!t || !*t) t = "/tmp";
    size_t n = strlen(t);
    while (n > 1 && t[n - 1] == '/') n--;
    return snprintf(out, cap, "%.*s", (int)n, t) < (int)cap;
}

uintptr_t plat_exe_base(void) {
    Dl_info d;
    return dladdr((void *)plat_exe_base, &d) ? (uintptr_t)d.dli_fbase : 0;
}

int plat_module_of(uintptr_t addr, char *name, size_t cap, uintptr_t *base) {
    Dl_info d;
    if (!dladdr((void *)addr, &d) || !d.dli_fname) return 0;
    const char *n = strrchr(d.dli_fname, '/');
    *base = (uintptr_t)d.dli_fbase;
    return snprintf(name, cap, "%s", n ? n + 1 : d.dli_fname) < (int)cap;
}

int plat_library_path(const char *name, char *out, size_t cap) {
    void *h = dlopen(name, RTLD_NOLOAD | RTLD_LAZY);
    if (!h) return 0;
    struct link_map *lm = NULL;
    char opened[PATH_MAX];
    int ok = !dlinfo(h, RTLD_DI_LINKMAP, &lm) && lm && lm->l_name && *lm->l_name &&
             snprintf(opened, sizeof opened, "%s", lm->l_name) < (int)sizeof opened;
    dlclose(h);
    if (!ok) return 0;
    char *slash = strrchr(opened, '/'), dir[PATH_MAX];
    const char *file = slash ? slash + 1 : opened;
    if (slash == opened) snprintf(dir, sizeof dir, "/");
    else if (slash) *slash = 0, snprintf(dir, sizeof dir, "%s", opened);
    else snprintf(dir, sizeof dir, ".");
    char real[PATH_MAX];
    if (!realpath(dir, real)) snprintf(real, sizeof real, "%s", dir);
    return snprintf(out, cap, "%s%s%s", real, strcmp(real, "/") ? "/" : "", file) < (int)cap;
}

int plat_exe_path(char *out, size_t cap) {
    ssize_t n = readlink("/proc/self/exe", out, cap - 1);
    if (n <= 0 || (size_t)n >= cap - 1) return 0;
    out[n] = 0;
    return 1;
}

size_t plat_getenv(const char *name, char *out, size_t cap) {
    const char *v = getenv(name);
    size_t n = v ? strlen(v) : 0;
    if (!n || n >= cap) return 0;
    memcpy(out, v, n + 1);
    return n;
}

__attribute__((noinline)) uint32_t plat_thread_id(void) {
    static __thread uint32_t tid;
    if (!tid) tid = (uint32_t)syscall(SYS_gettid);
    return tid;
}

static void locale_tag(const char *const *names, int n, char *tag, size_t cap) {
    const char *v = NULL;
    for (int i = 0; i < n && !(v && *v); i++) v = getenv(names[i]);
    size_t k = 0;
    if (v && strcmp(v, "C") && strncmp(v, "C.", 2) && strcmp(v, "POSIX"))
        for (; v[k] && v[k] != '.' && v[k] != '@' && k < cap - 1; k++) tag[k] = v[k] == '_' ? '-' : v[k];
    tag[k] = 0;
}

const char *plat_ui_language(void) {
    static char tag[32];
    static const char *const names[] = {"LC_ALL", "LC_MESSAGES", "LANG"};
    if (!tag[0]) locale_tag(names, 3, tag, sizeof tag);
    return tag;
}

const char *plat_user_locale(void) {
    static char tag[32];
    static const char *const names[] = {"LC_ALL", "LC_TIME", "LANG"};
    if (!tag[0]) locale_tag(names, 3, tag, sizeof tag);
    return tag;
}

int plat_font_path(const char *lang, char *out, size_t cap) {
    static const char *files[] = {
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    };
    if (strcmp(lang, "ja") && strcmp(lang, "ko") && strcmp(lang, "zh-Hans") && strcmp(lang, "zh-Hant")) return 0;
    for (size_t i = 0; i < sizeof files / sizeof *files; i++)
        if (plat_file_exists(files[i])) return snprintf(out, cap, "%s", files[i]) < (int)cap;
    return 0;
}

int plat_os_version(char *out, size_t cap) {
    char name[128] = "Linux";
    FILE *f = fopen("/etc/os-release", "r");
    if (f) {
        char line[256];
        while (fgets(line, sizeof line, f))
            if (!strncmp(line, "PRETTY_NAME=", 12)) {
                char *v = line + 12, *e;
                if (*v == '"') v++;
                if ((e = strpbrk(v, "\"\n"))) *e = 0;
                snprintf(name, sizeof name, "%s", v);
                break;
            }
        fclose(f);
    }
    struct utsname u;
    if (uname(&u)) return snprintf(out, cap, "%s", name) < (int)cap;
    return snprintf(out, cap, "%s (Linux %s)", name, u.release) < (int)cap;
}

int plat_is_wine(void) { return 0; }

int plat_stderr_path(char *out, size_t cap) {
    struct stat st;
    if (fstat(2, &st) || !S_ISREG(st.st_mode)) return 0;
    ssize_t n = readlink("/proc/self/fd/2", out, cap - 1);
    if (n <= 0 || (size_t)n >= cap - 1) return 0;
    out[n] = 0;
    return 1;
}

static int err_out = 2;

void plat_stderr_keep(int fd) { __atomic_store_n(&err_out, fd, __ATOMIC_RELEASE); }

int plat_stderr_write(const void *p, size_t n) {
    for (const char *c = p; n;) {
        ssize_t k = write(__atomic_load_n(&err_out, __ATOMIC_ACQUIRE), c, n);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return 0;
        c += k, n -= (size_t)k;
    }
    return 1;
}

int plat_console_setup(void (*on_close)(const char *what)) {
    (void)on_close;
    return 0;
}

#if defined(NX2SARIA_PGO_GEN) || defined(NX2NAVI_PGO_GEN)
int __llvm_profile_dump(void);
#endif

void (*plat_exit_hook)(void);

void plat_exit(int code) {
    if (plat_exit_hook) plat_exit_hook();
#if defined(NX2SARIA_PGO_GEN) || defined(NX2NAVI_PGO_GEN)
    __llvm_profile_dump();
#endif
    fflush(stdout);
    fflush(stderr);
    _exit(code);
}

void plat_terminate(int code) { _exit(code); }

void plat_exit_note_setup(PlatAppend *log, void (*queued)(const char **p, size_t *n)) { (void)log, (void)queued; }
void plat_exit_note_modules(void) {}
void plat_exit_orderly(void) {}

void plat_stack_guarantee(void) {}

int plat_setenv(const char *name, const char *value) {
    return (value ? setenv(name, value, 1) : unsetenv(name)) == 0;
}

uint32_t plat_process_id(void) { return (uint32_t)getpid(); }

uint64_t plat_process_cpu_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t)) return 0;
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

uint64_t plat_process_uptime_ns(void) {
    FILE *f = fopen("/proc/self/stat", "r");
    if (!f) return 0;
    char buf[1024];
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    char *p = strrchr(buf, ')');
    unsigned long long start = 0;
    if (!p || sscanf(p + 2, "%*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %*u %*u %*d %*d %*d %*d %*d %*d %llu",
                     &start) != 1)
        return 0;
    struct timespec t;
    clock_gettime(CLOCK_BOOTTIME, &t);
    uint64_t now = (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
    uint64_t at = start * (1000000000u / (uint64_t)sysconf(_SC_CLK_TCK));
    return now > at ? now - at : 0;
}

uint64_t plat_suspended_ns(const char **clocks) {
    struct timespec b, m;
    if (clocks) *clocks = "CLOCK_BOOTTIME - CLOCK_MONOTONIC";
    if (clock_gettime(CLOCK_BOOTTIME, &b) || clock_gettime(CLOCK_MONOTONIC, &m)) return PLAT_SUSPENDED_NONE;
    uint64_t bt = (uint64_t)b.tv_sec * 1000000000u + (uint64_t)b.tv_nsec;
    uint64_t mt = (uint64_t)m.tv_sec * 1000000000u + (uint64_t)m.tv_nsec;
    return bt >= mt ? bt - mt : 0;
}

uint64_t plat_unix_time_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

void plat_local_time(struct tm *out) {
    time_t t = time(NULL);
    localtime_r(&t, out);
}

#define PLAT_TIME_MAX 32535215999ll

int plat_localtime(int64_t unix_s, struct tm *out) {
    time_t t = (time_t)unix_s;
    return unix_s >= 0 && unix_s <= PLAT_TIME_MAX && localtime_r(&t, out) != NULL;
}

int plat_gmtime(int64_t unix_s, struct tm *out) {
    time_t t = (time_t)unix_s;
    return unix_s >= 0 && unix_s <= PLAT_TIME_MAX && gmtime_r(&t, out) != NULL;
}

long plat_tz_west(void) {
    tzset();
    return timezone;
}

int plat_run_self(const char *env_name, const char *env_value, char *out, size_t cap, uint32_t timeout_ms) {
    static char args[16384];
    char *argv[256];
    int argc = 0;
    FILE *f = fopen("/proc/self/cmdline", "rb");
    size_t n = f ? fread(args, 1, sizeof args - 1, f) : 0;
    if (f) fclose(f);
    args[n] = 0;
    for (size_t i = 0; i < n && argc < 255; i += strlen(args + i) + 1) argv[argc++] = args + i;
    argv[argc] = NULL;
    char exe[PATH_MAX];
    if (!argc || !plat_exe_path(exe, sizeof exe)) return -1;
    int p[2];
    if (pipe2(p, O_CLOEXEC)) return -1;
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, p[1], 1);
    posix_spawn_file_actions_adddup2(&fa, p[1], 2);
    setenv(env_name, env_value, 1);
    pid_t pid;
    int e = posix_spawn(&pid, exe, &fa, NULL, argv, environ);
    unsetenv(env_name);
    posix_spawn_file_actions_destroy(&fa);
    close(p[1]);
    if (e) {
        close(p[0]);
        return -1;
    }
    size_t len = 0;
    char sink[512];
    ssize_t k;
    while (len + 1 < cap && (k = read(p[0], out + len, cap - 1 - len)) != 0)
        if (k > 0) len += (size_t)k;
        else if (errno != EINTR) break;
    if (cap) out[len] = 0;
    while ((k = read(p[0], sink, sizeof sink)) > 0 || (k < 0 && errno == EINTR)) {}
    close(p[0]);
    int status = 0;
    uint64_t end = plat_now_ns() + (uint64_t)timeout_ms * 1000000u;
    while (waitpid(pid, &status, timeout_ms ? WNOHANG : 0) == 0) {
        if (plat_now_ns() >= end) {
            kill(pid, SIGKILL);
            waitpid(pid, &status, 0);
            break;
        }
        plat_sleep_ms(10);
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + (WIFSIGNALED(status) ? WTERMSIG(status) : 0);
}

int plat_random(void *out, size_t n) {
    uint8_t *p = out;
    while (n) {
        ssize_t k = getrandom(p, n, 0);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return 0;
        p += k, n -= (size_t)k;
    }
    return 1;
}

int plat_clipboard_set(const char *utf8) { return SDL_SetClipboardText(utf8); }

int plat_clipboard_get(char *out, size_t cap) {
    if (!cap) return 0;
    out[0] = 0;
    char *t = SDL_GetClipboardText();
    if (!t) return 0;
    size_t n = strlen(t);
    if (n >= cap) {
        n = cap - 1;
        while (n && ((unsigned char)t[n] & 0xc0) == 0x80) n--;
    }
    memcpy(out, t, n);
    out[n] = 0;
    SDL_free(t);
    return n != 0;
}

static void reap_main(void *arg) {
    waitpid((pid_t)(intptr_t)arg, NULL, 0);
}

int plat_open_folder(const char *path) {
    struct stat st;
    if (stat(path, &st) || !S_ISDIR(st.st_mode)) return 0;
    posix_spawnattr_t a;
    posix_spawnattr_init(&a);
    posix_spawnattr_setflags(&a, POSIX_SPAWN_SETSID);
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    int err = __atomic_load_n(&err_out, __ATOMIC_ACQUIRE);
    if (err != 2) posix_spawn_file_actions_adddup2(&fa, err, 2);
    char *argv[] = {"xdg-open", (char *)path, NULL};
    pid_t pid;
    int e = posix_spawnp(&pid, "xdg-open", &fa, &a, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&a);
    if (e) return 0;
    plat_thread_spawn(reap_main, (void *)(intptr_t)pid, "reap", 64 << 10);
    return 1;
}

void *plat_lib_open(const char *name) { return dlopen(name, RTLD_NOW | RTLD_LOCAL); }
void *plat_lib_sym(void *lib, const char *name) { return lib ? dlsym(lib, name) : NULL; }

struct PlatLoad {
    uint64_t busy, total, proc;
    uint64_t proc_ns;
    char gpu[256];
    char temp[256];
};

static int read_u64_file(const char *path, uint64_t *v) {
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    unsigned long long x;
    int ok = fscanf(f, "%llu", &x) == 1;
    fclose(f);
    if (ok) *v = x;
    return ok;
}

static void find_cpu_temp(char *out, size_t cap) {
    out[0] = 0;
    DIR *d = opendir("/sys/class/hwmon");
    if (!d) return;
    for (struct dirent *e; (e = readdir(d));) {
        if (e->d_name[0] == '.') continue;
        char path[256], name[64] = "";
        snprintf(path, sizeof path, "/sys/class/hwmon/%s/name", e->d_name);
        FILE *f = fopen(path, "r");
        if (!f) continue;
        if (!fgets(name, sizeof name, f)) name[0] = 0;
        fclose(f);
        name[strcspn(name, "\n")] = 0;
        int cpu = !strcmp(name, "k10temp") || !strcmp(name, "coretemp") || !strcmp(name, "zenpower");
        snprintf(path, sizeof path, "/sys/class/hwmon/%s/temp1_input", e->d_name);
        if ((cpu || !out[0]) && plat_file_exists(path)) snprintf(out, cap, "%s", path);
        if (cpu && out[0]) break;
    }
    closedir(d);
}

static int drm_bus_is(const char *dev, int bus) {
    char real[PATH_MAX];
    unsigned dom, b;
    const char *base = realpath(dev, real) ? strrchr(real, '/') : NULL;
    return base && sscanf(base + 1, "%x:%x:", &dom, &b) == 2 && (int)b == bus;
}

static void find_gpu(char *out, size_t cap, int bus) {
    out[0] = 0;
    uint64_t best = 0;
    DIR *d = opendir("/sys/class/drm");
    if (!d) return;
    for (struct dirent *e; (e = readdir(d));) {
        if (strncmp(e->d_name, "card", 4) || strchr(e->d_name, '-')) continue;
        char dev[256], path[300];
        snprintf(dev, sizeof dev, "/sys/class/drm/%s/device", e->d_name);
        snprintf(path, sizeof path, "%s/gpu_busy_percent", dev);
        uint64_t v, used = 0;
        if (!read_u64_file(path, &v)) continue;
        if (bus >= 0 && !drm_bus_is(dev, bus)) continue;
        snprintf(path, sizeof path, "%s/mem_info_vram_used", dev);
        read_u64_file(path, &used);
        if (!out[0] || used > best) snprintf(out, cap, "%s", dev), best = used;
    }
    closedir(d);
}

int plat_gpu_gtt(int pci_bus, uint64_t *total, uint64_t *used) {
    static char dev[256];
    static int state;
    *total = *used = 0;
    if (!state) {
        state = -1;
        int found = 0;
        DIR *d = opendir("/sys/class/drm");
        for (struct dirent *e; d && (e = readdir(d));) {
            if (strncmp(e->d_name, "card", 4) || strchr(e->d_name, '-')) continue;
            char base[256], path[300];
            uint64_t v;
            snprintf(base, sizeof base, "/sys/class/drm/%s/device", e->d_name);
            snprintf(path, sizeof path, "%s/mem_info_gtt_total", base);
            if (!read_u64_file(path, &v) || !v || (pci_bus >= 0 && !drm_bus_is(base, pci_bus))) continue;
            found++;
            snprintf(dev, sizeof dev, "%s", base);
        }
        if (d) closedir(d);
        if (found == 1) state = 1;
    }
    if (state < 0) return 0;
    char path[300];
    snprintf(path, sizeof path, "%s/mem_info_gtt_total", dev);
    if (!read_u64_file(path, total) || !*total) return 0;
    snprintf(path, sizeof path, "%s/mem_info_gtt_used", dev);
    return read_u64_file(path, used) ? 3 : 1;
}

PlatLoad *plat_load_open(const uint8_t *gpu_luid, int pci_bus) {
    (void)gpu_luid;
    PlatLoad *l = calloc(1, sizeof *l);
    if (!l) return NULL;
    find_cpu_temp(l->temp, sizeof l->temp);
    find_gpu(l->gpu, sizeof l->gpu, pci_bus);
    return l;
}

void plat_load_close(PlatLoad *l) { free(l); }

void plat_cpu_load(PlatLoad *l, float *total_pct, float *proc_pct, float *temp_c) {
    *total_pct = *proc_pct = *temp_c = -1;
    if (!l) return;
    FILE *f = fopen("/proc/stat", "r");
    unsigned long long v[10] = {0};
    int n = f ? fscanf(f, "cpu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu", &v[0], &v[1], &v[2], &v[3], &v[4],
                       &v[5], &v[6], &v[7], &v[8], &v[9])
              : 0;
    if (f) fclose(f);
    uint64_t pns = plat_process_cpu_ns();
    if (n >= 8) {
        uint64_t idle = v[3] + v[4], total = 0;
        for (int i = 0; i < 8; i++) total += v[i];
        uint64_t busy = total - idle;
        if (l->total && total > l->total) {
            uint64_t dt = total - l->total;
            *total_pct = 100.0f * (float)(busy - l->busy) / (float)dt;
            double dt_ns = (double)dt * 1e9 / (double)sysconf(_SC_CLK_TCK);
            *proc_pct = (float)(100.0 * (double)(pns - l->proc_ns) / dt_ns);
        }
        l->busy = busy, l->total = total, l->proc_ns = pns;
    }
    uint64_t mc;
    if (l->temp[0] && read_u64_file(l->temp, &mc)) *temp_c = (float)mc / 1000.0f;
}

void plat_gpu_load(PlatLoad *l, float *load_pct, float *vram_used_mb) {
    *load_pct = *vram_used_mb = -1;
    if (!l || !l->gpu[0]) return;
    char path[300];
    uint64_t v;
    snprintf(path, sizeof path, "%s/gpu_busy_percent", l->gpu);
    if (read_u64_file(path, &v)) *load_pct = (float)v;
    snprintf(path, sizeof path, "%s/mem_info_vram_used", l->gpu);
    if (read_u64_file(path, &v)) *vram_used_mb = (float)(v >> 20);
}

void plat_mem_info(float *used_mb, float *total_mb, float *proc_mb) {
    *used_mb = *total_mb = *proc_mb = -1;
    FILE *f = fopen("/proc/meminfo", "r");
    if (f) {
        char line[128];
        unsigned long long total = 0, avail = 0, k;
        while (fgets(line, sizeof line, f)) {
            if (sscanf(line, "MemTotal: %llu kB", &k) == 1) total = k;
            else if (sscanf(line, "MemAvailable: %llu kB", &k) == 1) avail = k;
        }
        fclose(f);
        if (total) *total_mb = (float)(total >> 10), *used_mb = (float)((total - avail) >> 10);
    }
    f = fopen("/proc/self/statm", "r");
    unsigned long long size, resident;
    if (f && fscanf(f, "%llu %llu", &size, &resident) == 2) *proc_mb = (float)(resident * (uint64_t)sysconf(_SC_PAGESIZE) >> 20);
    if (f) fclose(f);
}

static int proc_text(const char *path, char *buf, size_t cap) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    ssize_t n;
    do n = read(fd, buf, cap - 1);
    while (n < 0 && errno == EINTR);
    close(fd);
    if (n <= 0) return 0;
    buf[n] = 0;
    return 1;
}

void plat_pressure(PlatPressure *p) {
    plat_pressure_clear(p);
    char text[4096];
    uint64_t kb;
    if (proc_text("/proc/meminfo", text, sizeof text)) {
        if (meminfo_kb(text, "MemTotal:", &kb)) p->total_mb = (double)kb / 1024.0;
        if (meminfo_kb(text, "MemAvailable:", &kb)) p->avail_mb = (double)kb / 1024.0;
        if (meminfo_kb(text, "SwapTotal:", &kb)) p->swap_total_mb = (double)kb / 1024.0;
        if (meminfo_kb(text, "SwapFree:", &kb)) p->swap_free_mb = (double)kb / 1024.0;
    }
    if (proc_text("/proc/pressure/memory", text, sizeof text)) {
        psi_line(text, "some", &p->mem_some10, &p->mem_some_us);
        psi_line(text, "full", &p->mem_full10, &p->mem_full_us);
    }
    if (proc_text("/proc/pressure/io", text, sizeof text)) {
        psi_line(text, "some", &p->io_some10, &p->io_some_us);
        psi_line(text, "full", &p->io_full10, &p->io_full_us);
    }
}

void plat_process_memory(uint64_t *resident, uint64_t *private_bytes) {
    *resident = *private_bytes = 0;
    FILE *f = fopen("/proc/self/status", "r");
    if (!f) return;
    char line[128];
    unsigned long long k;
    while (fgets(line, sizeof line, f)) {
        if (sscanf(line, "VmRSS: %llu kB", &k) == 1) *resident = (uint64_t)k << 10;
        else if (sscanf(line, "RssAnon: %llu kB", &k) == 1) *private_bytes = (uint64_t)k << 10;
    }
    fclose(f);
}

uint32_t plat_handle_count(void) {
    DIR *d = opendir("/proc/self/fd");
    if (!d) return 0;
    uint32_t n = 0;
    for (struct dirent *e; (e = readdir(d));) n += e->d_name[0] != '.';
    closedir(d);
    return n ? n - 1 : 0;
}

int plat_handle_census(PlatHandleKind *out, int max) {
    DIR *d = max > 0 ? opendir("/proc/self/fd") : NULL;
    if (!d) return -1;
    int n = 0, self = dirfd(d);
    for (struct dirent *e; (e = readdir(d));) {
        if (e->d_name[0] == '.' || atoi(e->d_name) == self) continue;
        char link[64], target[256], kind[32];
        snprintf(link, sizeof link, "/proc/self/fd/%s", e->d_name);
        ssize_t len = readlink(link, target, sizeof target - 1);
        if (len < 0) continue;
        target[len] = 0;
        if (!strncmp(target, "/dev/", 5)) {
            size_t k = strcspn(target + 5, "/");
            snprintf(kind, sizeof kind, "/dev/%.*s", (int)(k < 20 ? k : 20), target + 5);
        } else if (target[0] == '/') {
            snprintf(kind, sizeof kind, "%s", "file");
        } else if (!strncmp(target, "anon_inode:", 11)) {
            const char *k = target + 11 + (target[11] == '[');
            snprintf(kind, sizeof kind, "%.*s", (int)strcspn(k, "]"), k);
        } else {
            snprintf(kind, sizeof kind, "%.*s", (int)strcspn(target, ":"), target);
        }
        int i = 0;
        while (i < n && strcmp(out[i].name, kind)) i++;
        if (i == n) {
            if (n == max) {
                i = max - 1;
                snprintf(out[i].name, sizeof out[i].name, "%s", "(more kinds)");
            } else {
                snprintf(out[n].name, sizeof out[n].name, "%s", kind);
                out[n++].n = 0;
            }
        }
        out[i].n++;
    }
    closedir(d);
    return n;
}

void plat_heap_info(PlatHeapInfo *h) {
    memset(h, 0, sizeof *h);
#if defined(__GLIBC__) && (__GLIBC__ > 2 || (__GLIBC__ == 2 && __GLIBC_MINOR__ >= 33))
    struct mallinfo2 m = mallinfo2();
    h->committed = (uint64_t)m.arena + m.hblkhd;
    h->used = (uint64_t)m.uordblks + m.hblkhd;
#endif
}

static char cg_leaf[PATH_MAX];
static size_t cg_floor;

static void cg_locate(void) {
    char path[PATH_MAX] = "", mnt[PATH_MAX] = "", root[PATH_MAX] = "", line[2 * PATH_MAX];
    FILE *f = fopen("/proc/self/cgroup", "r");
    if (f) {
        while (fgets(line, sizeof line, f))
            if (!strncmp(line, "0::", 3)) {
                line[strcspn(line, "\n")] = 0;
                snprintf(path, sizeof path, "%s", line + 3);
            }
        fclose(f);
    }
    f = path[0] ? fopen("/proc/self/mountinfo", "r") : NULL;
    while (f && fgets(line, sizeof line, f)) {
        char r[PATH_MAX], m[PATH_MAX];
        if (!strstr(line, " - cgroup2 ") || sscanf(line, "%*d %*d %*s %4095s %4095s", r, m) != 2) continue;
        snprintf(root, sizeof root, "%s", r);
        snprintf(mnt, sizeof mnt, "%s", m);
        break;
    }
    if (f) fclose(f);
    if (!mnt[0]) return;
    size_t rl = strlen(root);
    const char *rel = path;
    if (rl > 1 && !strncmp(path, root, rl) && (!path[rl] || path[rl] == '/')) rel = path + rl;
    else if (rl > 1) rel = "";
    if (!strcmp(rel, "/")) rel = "";
    snprintf(cg_leaf, sizeof cg_leaf, "%s%s", mnt, rel);
    cg_floor = strlen(mnt);
    struct stat st;
    while (stat(cg_leaf, &st) || !S_ISDIR(st.st_mode)) {
        char *s = strrchr(cg_leaf, '/');
        if (!s || (size_t)(s - cg_leaf) < cg_floor) {
            cg_leaf[0] = 0;
            return;
        }
        *s = 0;
    }
}

static int cg_file(const char *dir, const char *name, char *buf, size_t n) {
    char p[PATH_MAX + 32];
    snprintf(p, sizeof p, "%s/%s", dir, name);
    int fd = open(p, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    ssize_t r = read(fd, buf, n - 1);
    close(fd);
    if (r <= 0) return 0;
    buf[r] = 0;
    return 1;
}

static double cg_bytes(const char *dir, const char *name) {
    char b[64];
    if (!cg_file(dir, name, b, sizeof b) || !strncmp(b, "max", 3)) return -1;
    return (double)strtoull(b, NULL, 10);
}

static double cg_stat(const char *stat, const char *key) {
    size_t kl = strlen(key);
    for (const char *p = stat; p; p = strchr(p, '\n')) {
        if (*p == '\n') p++;
        if (!strncmp(p, key, kl) && p[kl] == ' ') return (double)strtoull(p + kl + 1, NULL, 10);
    }
    return 0;
}

typedef struct {
    double proc, used, limit;
    const char *who;
    uint64_t at;
} CommitSnap;

static void commit_pick(CommitSnap *s, double limit, double used, const char *who) {
    if (s->limit < 0 || limit - used < s->limit - s->used) s->limit = limit, s->used = used, s->who = who;
}

static void note_add(char *note, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
#define NOTE_MAX 2048
static void note_add(char *note, const char *fmt, ...) {
    size_t n = strlen(note);
    if (n + 3 >= NOTE_MAX) return;
    if (n) memcpy(note + n, "; ", 3), n += 2;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(note + n, NOTE_MAX - n, fmt, ap);
    va_end(ap);
}

static void commit_cgroups(CommitSnap *s, char *note) {
    char d[PATH_MAX];
    snprintf(d, sizeof d, "%s", cg_leaf);
    while (d[0]) {
        double max = cg_bytes(d, "memory.max"), high = cg_bytes(d, "memory.high");
        int use_high = max < 0 || (high >= 0 && high < max);
        double lim = use_high ? high : max;
        double cur = lim < 0 ? -1 : cg_bytes(d, "memory.current");
        if (cur >= 0) {
            char st[4096] = "";
            cg_file(d, "memory.stat", st, sizeof st);
            double cache = cg_stat(st, "file") - cg_stat(st, "shmem");
            cache = cache < 0 ? 0 : cache > cur ? cur : cache;
            commit_pick(s, lim / 1048576.0, (cur - cache) / 1048576.0,
                        use_high ? "cgroup memory.high" : "cgroup memory.max");
            if (note)
                note_add(note, "cgroup %s %s %.0f MB (%.0f MB in use, %.0f MB of it file cache)",
                         d[cg_floor] ? d + cg_floor : "/", use_high ? "memory.high" : "memory.max", lim / 1048576.0,
                         cur / 1048576.0, cache / 1048576.0);
        }
        char *sl = strrchr(d, '/');
        if (strlen(d) <= cg_floor || !sl || (size_t)(sl - d) < cg_floor) break;
        *sl = 0;
    }
}

static void commit_machine(CommitSnap *s, char *note) {
    static int overcommit = -1;
    unsigned long long total = 0, avail = 0, cl = 0, as = 0, k;
    char line[128];
    FILE *f = fopen("/proc/meminfo", "r");
    if (f) {
        while (fgets(line, sizeof line, f)) {
            if (sscanf(line, "MemTotal: %llu kB", &k) == 1) total = k;
            else if (sscanf(line, "MemAvailable: %llu kB", &k) == 1) avail = k;
            else if (sscanf(line, "CommitLimit: %llu kB", &k) == 1) cl = k;
            else if (sscanf(line, "Committed_AS: %llu kB", &k) == 1) as = k;
        }
        fclose(f);
    }
    if (total && avail && avail <= total) {
        commit_pick(s, (double)total / 1024.0, (double)(total - avail) / 1024.0, "RAM");
        if (note) note_add(note, "RAM %.0f MB (%.0f MB available)", (double)total / 1024.0, (double)avail / 1024.0);
    }
    if (overcommit < 0) {
        FILE *o = fopen("/proc/sys/vm/overcommit_memory", "r");
        if (!o || fscanf(o, "%d", &overcommit) != 1) overcommit = 0;
        if (o) fclose(o);
    }
    if (overcommit == 2 && cl) {
        commit_pick(s, (double)cl / 1024.0, (double)as / 1024.0, "commit limit");
        if (note)
            note_add(note, "commit limit %.0f MB (%.0f MB committed, vm.overcommit_memory = 2)", (double)cl / 1024.0,
                     (double)as / 1024.0);
    }
}

static char commit_note[NOTE_MAX + 128];

static void commit_read(CommitSnap *s, int first) {
    char note[NOTE_MAX] = "";
    s->proc = s->used = s->limit = -1;
    s->who = NULL;
    if (first) cg_locate();
    commit_cgroups(s, first ? note : NULL);
    commit_machine(s, first ? note : NULL);
    uint64_t resident, private_bytes;
    plat_process_memory(&resident, &private_bytes);
    if (private_bytes) s->proc = (double)(private_bytes >> 20);
    if (first) {
        if (note[0])
            snprintf(commit_note, sizeof commit_note,
                     "memory limits: %s; the one with the least headroom counts (now: %s)", note, s->who);
        else snprintf(commit_note, sizeof commit_note, "no memory limit readable");
    }
}

void plat_commit_info(double *proc_mb, double *used_mb, double *limit_mb) {
    static PlatMutex lock = PLAT_MUTEX_INIT;
    static CommitSnap snap;
    plat_mutex_lock(&lock);
    uint64_t now = plat_now_ms();
    if (!snap.at || now - snap.at >= 250) {
        commit_read(&snap, !snap.at);
        snap.at = now ? now : 1;
    }
    *proc_mb = snap.proc, *used_mb = snap.used, *limit_mb = snap.limit;
    plat_mutex_unlock(&lock);
}

int plat_commit_enforced(void) {
    double proc, used, limit;
    plat_commit_info(&proc, &used, &limit);
    return limit > 0;
}

int plat_commit_note(char *out, size_t cap) {
    double proc, used, limit;
    plat_commit_info(&proc, &used, &limit);
    snprintf(out, cap, "%s", commit_note);
    return out[0] != 0;
}

int plat_commit_counts_vram(void) { return 0; }

int plat_page_file_managed(void) { return -1; }

struct PlatChild {
    pid_t pid;
    int in, out;
};

PlatChild *plat_child_start(const char *exe, const char *arg, uint32_t *err) {
    if (err) *err = 0;
    int in[2], out[2];
    if (pipe2(in, O_CLOEXEC)) return NULL;
    if (pipe2(out, O_CLOEXEC)) {
        close(in[0]), close(in[1]);
        return NULL;
    }
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, in[0], 0);
    posix_spawn_file_actions_adddup2(&fa, out[1], 1);
    posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0);
    char *argv[] = {(char *)exe, (char *)arg, NULL};
    pid_t pid;
    int e = posix_spawn(&pid, exe, &fa, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    close(in[0]);
    close(out[1]);
    if (e) {
        close(in[1]), close(out[0]);
        if (err) *err = (uint32_t)e;
        return NULL;
    }
    PlatChild *c = malloc(sizeof *c);
    if (!c) {
        kill(pid, SIGKILL);
        waitpid(pid, NULL, 0);
        close(in[1]), close(out[0]);
        return NULL;
    }
    c->pid = pid, c->in = in[1], c->out = out[0];
    return c;
}

void plat_child_stop(PlatChild *c) {
    if (!c) return;
    close(c->in);
    close(c->out);
    kill(c->pid, SIGKILL);
    waitpid(c->pid, NULL, 0);
    free(c);
}

void plat_child_lower(PlatChild *c) {
    if (c) setpriority(PRIO_PROCESS, (id_t)c->pid, 19);
}

int plat_child_write(PlatChild *c, const void *data, size_t n) { return write_all(c->in, data, n); }

long plat_child_read(PlatChild *c, void *buf, size_t cap) {
    struct pollfd pf = {.fd = c->out, .events = POLLIN};
    int r;
    do r = poll(&pf, 1, PLAT_CHILD_READ_MS);
    while (r < 0 && errno == EINTR);
    if (!r) return -2;
    if (r < 0) return -1;
    ssize_t k;
    do k = read(c->out, buf, cap);
    while (k < 0 && errno == EINTR);
    return (long)k;
}

struct PlatIpc { int fd; };

PlatIpc *plat_ipc_connect(const char *name) {
    const char *dirs[] = {getenv("DISCORD_IPC_PATH"), getenv("XDG_RUNTIME_DIR"), getenv("TMPDIR"), "/tmp"};
    for (size_t d = 0; d < sizeof dirs / sizeof *dirs; d++) {
        if (!dirs[d] || !*dirs[d]) continue;
        char path[sizeof ((struct sockaddr_un *)0)->sun_path];
        if ((size_t)snprintf(path, sizeof path, "%s/%s", dirs[d], name) >= sizeof path) continue;
        int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (fd < 0) return NULL;
        struct sockaddr_un sa = {0};
        sa.sun_family = AF_UNIX;
        strcpy(sa.sun_path, path);
        if (connect(fd, (struct sockaddr *)&sa, sizeof sa) == 0) {
            PlatIpc *p = malloc(sizeof *p);
            if (!p) {
                close(fd);
                return NULL;
            }
            p->fd = fd;
            return p;
        }
        close(fd);
    }
    return NULL;
}

int plat_ipc_read(PlatIpc *p, void *buf, size_t n, uint32_t ms) {
    struct pollfd pf = {.fd = p->fd, .events = POLLIN};
    int r = poll(&pf, 1, (int)ms);
    if (r <= 0) return r < 0 && errno != EINTR ? -1 : 0;
    ssize_t got = recv(p->fd, buf, n, 0);
    return got > 0 ? (int)got : -1;
}

int plat_ipc_write(PlatIpc *p, const void *buf, size_t n) {
    const uint8_t *at = buf;
    while (n) {
        ssize_t put = send(p->fd, at, n, MSG_NOSIGNAL);
        if (put <= 0) {
            if (put < 0 && errno == EINTR) continue;
            return 0;
        }
        at += put, n -= put;
    }
    return 1;
}

void plat_ipc_close(PlatIpc *p) {
    if (!p) return;
    close(p->fd);
    free(p);
}

struct PlatUdp { int fd, v6; };

static void addr_from_sockaddr(PlatAddr *out, const struct sockaddr_storage *ss) {
    uint8_t ip[16] = {0};
    if (ss->ss_family == AF_INET6) {
        const struct sockaddr_in6 *a = (const struct sockaddr_in6 *)ss;
        memcpy(ip, &a->sin6_addr, 16);
        plat_addr_set(out, ip, ntohs(a->sin6_port), a->sin6_scope_id);
    } else {
        const struct sockaddr_in *a = (const struct sockaddr_in *)ss;
        ip[10] = ip[11] = 0xff;
        memcpy(ip + 12, &a->sin_addr, 4);
        plat_addr_set(out, ip, ntohs(a->sin_port), 0);
    }
}

static int addr_to_sockaddr(const PlatAddr *a, int v6, struct sockaddr_storage *ss, socklen_t *len) {
    uint8_t ip[16];
    uint32_t scope;
    plat_addr_get(a, ip, &scope);
    memset(ss, 0, sizeof *ss);
    if (v6) {
        struct sockaddr_in6 *s = (struct sockaddr_in6 *)ss;
        s->sin6_family = AF_INET6;
        s->sin6_port = htons(plat_addr_port(a));
        s->sin6_scope_id = scope;
        memcpy(&s->sin6_addr, ip, 16);
        *len = sizeof *s;
        return 1;
    }
    static const uint8_t mapped[12] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xff};
    if (memcmp(ip, mapped, sizeof mapped)) return 0;
    struct sockaddr_in *s = (struct sockaddr_in *)ss;
    s->sin_family = AF_INET;
    s->sin_port = htons(plat_addr_port(a));
    memcpy(&s->sin_addr, ip + 12, 4);
    *len = sizeof *s;
    return 1;
}

int plat_net_resolve(const char *host, uint16_t port, PlatAddr *out) {
    struct addrinfo hints = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_DGRAM}, *res = NULL, *pick = NULL;
    if (!host || !*host || getaddrinfo(host, NULL, &hints, &res) != 0) return 0;
    for (struct addrinfo *r = res; r; r = r->ai_next) {
        if (r->ai_addrlen > sizeof(struct sockaddr_storage) || (r->ai_family != AF_INET && r->ai_family != AF_INET6)) continue;
        if (!pick || (r->ai_family == AF_INET && pick->ai_family != AF_INET)) pick = r;
    }
    int ok = pick != NULL;
    if (ok) {
        struct sockaddr_storage ss;
        memset(&ss, 0, sizeof ss);
        memcpy(&ss, pick->ai_addr, pick->ai_addrlen);
        addr_from_sockaddr(out, &ss);
        uint8_t ip[16];
        uint32_t scope;
        plat_addr_get(out, ip, &scope);
        plat_addr_set(out, ip, port, scope);
    }
    freeaddrinfo(res);
    return ok;
}

PlatUdp *plat_udp_open(uint16_t port, int dual_stack) {
    int v6 = dual_stack;
    int fd = v6 ? socket(AF_INET6, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0) : -1;
    if (fd >= 0) {
        int off = 0;
        setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, &off, sizeof off);
        struct sockaddr_in6 a = {.sin6_family = AF_INET6, .sin6_addr = in6addr_any, .sin6_port = htons(port)};
        if (bind(fd, (struct sockaddr *)&a, sizeof a) != 0) close(fd), fd = -1;
    }
    if (fd < 0) {
        v6 = 0;
        fd = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
        if (fd < 0) return NULL;
        struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
        a.sin_addr.s_addr = htonl(INADDR_ANY);
        if (bind(fd, (struct sockaddr *)&a, sizeof a) != 0) {
            close(fd);
            return NULL;
        }
    }
    PlatUdp *u = malloc(sizeof *u);
    if (!u) {
        close(fd);
        return NULL;
    }
    u->fd = fd, u->v6 = v6;
    return u;
}

uint16_t plat_udp_port(const PlatUdp *u) {
    struct sockaddr_storage ss;
    socklen_t len = sizeof ss;
    if (!u || getsockname(u->fd, (struct sockaddr *)&ss, &len) != 0) return 0;
    PlatAddr a;
    addr_from_sockaddr(&a, &ss);
    return plat_addr_port(&a);
}

int plat_udp_send(PlatUdp *u, const PlatAddr *to, const void *p, size_t n) {
    struct sockaddr_storage ss;
    socklen_t len;
    if (!u || !addr_to_sockaddr(to, u->v6, &ss, &len)) return 0;
    for (;;) {
        ssize_t k = sendto(u->fd, p, n, MSG_NOSIGNAL, (struct sockaddr *)&ss, len);
        if (k >= 0) return 1;
        if (errno == EINTR) continue;
        return errno != EMSGSIZE && errno != EBADF && errno != EINVAL && errno != EAFNOSUPPORT && errno != ENOTSOCK;
    }
}

int plat_udp_recv(PlatUdp *u, void *buf, size_t cap, PlatAddr *from, uint32_t ms) {
    if (!u) return -1;
    struct pollfd pf = {.fd = u->fd, .events = POLLIN};
    int r = poll(&pf, 1, ms > (uint32_t)INT32_MAX ? INT32_MAX : (int)ms);
    if (r < 0) return errno == EINTR ? 0 : -1;
    if (r == 0) return 0;
    struct sockaddr_storage ss;
    socklen_t len = sizeof ss;
    ssize_t k = recvfrom(u->fd, buf, cap, MSG_DONTWAIT, (struct sockaddr *)&ss, &len);
    if (k < 0) return errno == EAGAIN || errno == EINTR || errno == ECONNREFUSED || errno == EHOSTUNREACH ? 0 : -1;
    if (from) addr_from_sockaddr(from, &ss);
    return (int)k;
}

void plat_udp_close(PlatUdp *u) {
    if (!u) return;
    close(u->fd);
    free(u);
}

struct PlatTcp { int fd; };

static PlatTcp *tcp_wrap(int fd) {
    PlatTcp *t = malloc(sizeof *t);
    if (!t) {
        close(fd);
        return NULL;
    }
    t->fd = fd;
    return t;
}

PlatTcp *plat_tcp_listen_loopback(uint16_t port, int *err) {
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        if (err) *err = errno;
        return NULL;
    }
    int on = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(fd, (struct sockaddr *)&a, sizeof a) != 0 || listen(fd, 4) != 0) {
        if (err) *err = errno;
        close(fd);
        return NULL;
    }
    if (err) *err = 0;
    return tcp_wrap(fd);
}

PlatTcp *plat_tcp_accept(PlatTcp *listener, uint32_t ms, PlatAddr *peer, int *err) {
    if (err) *err = 0;
    if (!listener) return NULL;
    struct pollfd pf = {.fd = listener->fd, .events = POLLIN};
    int r = poll(&pf, 1, ms > (uint32_t)INT32_MAX ? INT32_MAX : (int)ms);
    if (r < 0 && errno != EINTR && err) *err = errno;
    if (r <= 0) return NULL;
    struct sockaddr_storage ss;
    socklen_t len = sizeof ss;
    int fd = accept4(listener->fd, (struct sockaddr *)&ss, &len, SOCK_CLOEXEC);
    if (fd < 0) {
        if (err && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR && errno != ECONNABORTED && errno != EPROTO)
            *err = errno;
        return NULL;
    }
    int on = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    if (peer) addr_from_sockaddr(peer, &ss);
    return tcp_wrap(fd);
}

int plat_tcp_recv(PlatTcp *c, void *buf, size_t cap, uint32_t ms) {
    if (!c) return -1;
    struct pollfd pf = {.fd = c->fd, .events = POLLIN};
    int r = poll(&pf, 1, ms > (uint32_t)INT32_MAX ? INT32_MAX : (int)ms);
    if (r < 0) return errno == EINTR ? 0 : -1;
    if (r == 0) return 0;
    ssize_t k = recv(c->fd, buf, cap > (size_t)INT32_MAX ? INT32_MAX : cap, MSG_DONTWAIT);
    if (k < 0) return errno == EAGAIN || errno == EINTR ? 0 : -1;
    return k > 0 ? (int)k : -1;
}

int plat_tcp_send(PlatTcp *c, const void *buf, size_t n, uint32_t ms) {
    if (!c) return 0;
    const uint8_t *at = buf;
    uint64_t deadline = plat_now_ms() + ms;
    while (n) {
        ssize_t put = send(c->fd, at, n, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (put > 0) {
            at += put, n -= (size_t)put;
            continue;
        }
        if (put < 0 && errno == EINTR) continue;
        if (put == 0 || (errno != EAGAIN && errno != EWOULDBLOCK)) return 0;
        uint64_t now = plat_now_ms();
        if (now >= deadline) return 0;
        struct pollfd pf = {.fd = c->fd, .events = POLLOUT};
        if (poll(&pf, 1, (int)(deadline - now)) < 0 && errno != EINTR) return 0;
    }
    return 1;
}

void plat_tcp_close(PlatTcp *c) {
    if (!c) return;
    close(c->fd);
    free(c);
}


#define RESTART_WAIT "NX2SARIA_RESTART_WAIT"

static unsigned long long process_start(int pid) {
    char path[64], buf[1024];
    snprintf(path, sizeof path, "/proc/%d/stat", pid);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    char *p = strrchr(buf, ')');
    unsigned long long start = 0;
    if (!p || sscanf(p + 2, "%*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %*u %*u %*d %*d %*d %*d %*d %*d %llu",
                     &start) != 1)
        return 0;
    return start;
}

extern int posix_spawn_file_actions_addclosefrom_np(posix_spawn_file_actions_t *fa, int from) __attribute__((weak));

static void spawn_close_from(posix_spawn_file_actions_t *fa, int from) {
    if (posix_spawn_file_actions_addclosefrom_np) posix_spawn_file_actions_addclosefrom_np(fa, from);
}

static int spawn_mask_whole(cpu_set_t *saved) {
    cpu_set_t whole;
    plat_mutex_lock(&cpu_lock);
    int taken = cpu_taker != 0;
    CPU_OR(&whole, &cpu_taken, &cpu_others);
    plat_mutex_unlock(&cpu_lock);
    if (!taken || sched_getaffinity(0, sizeof *saved, saved)) return 0;
    CPU_OR(&whole, &whole, saved);
    return !CPU_EQUAL(&whole, saved) && !sched_setaffinity(0, sizeof whole, &whole);
}

int plat_restart(void) {
    static char args[16384];
    char *argv[256];
    int argc = 0;
    FILE *f = fopen("/proc/self/cmdline", "rb");
    size_t n = f ? fread(args, 1, sizeof args - 1, f) : 0;
    if (f) fclose(f);
    args[n] = 0;
    for (size_t i = 0; i < n && argc < 255; i += strlen(args + i) + 1) argv[argc++] = args + i;
    argv[argc] = NULL;
    char exe[PATH_MAX], wait[64];
    if (!argc || !plat_exe_path(exe, sizeof exe)) return 0;
    snprintf(wait, sizeof wait, "%d.%llu", (int)getpid(), process_start((int)getpid()));
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    int err = __atomic_load_n(&err_out, __ATOMIC_ACQUIRE);
    if (err != 2) posix_spawn_file_actions_adddup2(&fa, err, 2);
    spawn_close_from(&fa, 3);
    posix_spawnattr_t at;
    posix_spawnattr_init(&at);
    sigset_t none, all;
    sigemptyset(&none);
    sigfillset(&all);
    posix_spawnattr_setsigmask(&at, &none);
    posix_spawnattr_setsigdefault(&at, &all);
    posix_spawnattr_setflags(&at, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF);
    setenv(RESTART_WAIT, wait, 1);
    cpu_set_t mask;
    int whole = spawn_mask_whole(&mask);
    pid_t pid;
    int e = posix_spawn(&pid, exe, &fa, &at, argv, environ);
    if (whole) sched_setaffinity(0, sizeof mask, &mask);
    unsetenv(RESTART_WAIT);
    posix_spawnattr_destroy(&at);
    posix_spawn_file_actions_destroy(&fa);
    return e == 0;
}

int plat_restart_wait(uint32_t timeout_ms) {
    const char *v = cfg_env(RESTART_WAIT);
    if (!v) return 0;
    int pid = 0;
    unsigned long long start = 0;
    int ok = sscanf(v, "%d.%llu", &pid, &start) == 2 && pid > 0 && start;
    unsetenv(RESTART_WAIT);
    if (!ok) return 0;
    int fd = (int)syscall(SYS_pidfd_open, pid, 0);
    if (fd < 0) return 0;
    int r = 0;
    if (process_start(pid) == start) {
        struct pollfd p = {fd, POLLIN, 0};
        do r = poll(&p, 1, (int)timeout_ms);
        while (r < 0 && errno == EINTR);
        r = r > 0 ? 1 : -1;
    }
    close(fd);
    return r;
}
