#include "common.h"
#include <stdarg.h>
#include <stdlib.h>
#include "stub_logic.h"

#define STARTUP_FAILED 86
#define QUICK_MS 6000
#define CONFIRM_MS 45000
#define POLL_MS 250
#define KILL_WAIT_MS 10000
#define LOCK_AFTER_KILL_MS 3000
#define RELAUNCH_LOCK_MS 20000
#define STUB_REVISION 4
#define CMDN 32768

enum { JOURNAL_NONE, JOURNAL_OK, JOURNAL_BAD, JOURNAL_UNREADABLE };
enum { SWAP_DONE = 0, SWAP_NOTHING = 3, SWAP_LOCK_HELD = 4, SWAP_IN_USE = 5, SWAP_BLOCKED = 6, SWAP_NOT_RECORDED = 7 };

typedef struct {
    int up;
    int busy;
    char reason[32];
    unsigned long ms;
} electron_result;

static void message(const wchar_t *text)
{
    MessageBoxW(NULL, text, APP_NAME, MB_OK | MB_ICONERROR);
}

static int release_ok(const wchar_t *root, const wchar_t *ver)
{
    wchar_t p[PATHN];
    swprintf(p, PATHN, L"%ls\\app\\%ls\\launcher\\start.pyw", root, ver);
    return ver[0] && path_exists(p);
}

static void to_utf8(const wchar_t *wide, char *out, int cap)
{
    if (!WideCharToMultiByte(CP_UTF8, 0, wide, -1, out, cap, NULL, NULL)) out[0] = 0;
}

static void under(wchar_t *out, const wchar_t *root, const char *relative)
{
    wchar_t wide[PATHN];
    if (!MultiByteToWideChar(CP_UTF8, 0, relative, -1, wide, PATHN)) wide[0] = 0;
    for (wchar_t *p = wide; *p; p++)
        if (*p == L'/') *p = L'\\';
    swprintf(out, PATHN, L"%ls\\%ls", root, wide);
}

static void make_dir(const wchar_t *root, const char *relative)
{
    wchar_t p[PATHN];
    under(p, root, relative);
    CreateDirectoryW(p, NULL);
}

static void append_log(const wchar_t *root, const char *format, ...)
{
    char line[1024];
    wchar_t path[PATHN];
    SYSTEMTIME now;
    GetLocalTime(&now);
    int n = snprintf(line, sizeof line, "%02u:%02u:%02u stub: ", now.wHour, now.wMinute, now.wSecond);
    va_list ap;
    va_start(ap, format);
    vsnprintf(line + n, sizeof line - n - 2, format, ap);
    va_end(ap);
    strcat(line, "\r\n");
    make_dir(root, "data");
    make_dir(root, "data/logs");
    under(path, root, "data/logs/launcher.log");
    HANDLE f = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    DWORD put = 0;
    WriteFile(f, line, (DWORD)strlen(line), &put, NULL);
    CloseHandle(f);
}

static int read_file(const wchar_t *path, char *out, size_t cap)
{
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_EXISTING, 0, NULL);
    out[0] = 0;
    if (f == INVALID_HANDLE_VALUE) {
        DWORD error = GetLastError();
        return error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND ? -1 : -2;
    }
    size_t used = 0;
    DWORD got = 0;
    BOOL ok = TRUE;
    while (used < cap - 1 && (ok = ReadFile(f, out + used, (DWORD)(cap - 1 - used), &got, NULL)) && got) used += got;
    CloseHandle(f);
    out[used] = 0;
    return !ok || used >= cap - 1 ? -2 : (int)used;
}

static int read_relative(void *context, const char *relative, char *out, size_t cap)
{
    wchar_t p[PATHN];
    under(p, context, relative);
    int n = read_file(p, out, cap);
    return n < 0 ? -1 : n;
}

static int write_atomic(const wchar_t *root, const char *relative, const char *data, size_t len)
{
    wchar_t path[PATHN], tmp[PATHN];
    under(path, root, relative);
    swprintf(tmp, PATHN, L"%ls.%lu.tmp", path, GetCurrentProcessId());
    HANDLE f = CreateFileW(tmp, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return 0;
    DWORD put = 0;
    BOOL ok = WriteFile(f, data, (DWORD)len, &put, NULL) && put == (DWORD)len && FlushFileBuffers(f);
    CloseHandle(f);
    for (int attempt = 0; ok && attempt < 20; attempt++) {
        if (MoveFileExW(tmp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) return 1;
        Sleep(50);
    }
    DeleteFileW(tmp);
    return 0;
}

static int write_pointer(const wchar_t *root, const char *relative, const char *value)
{
    char text[NX_VALUE + 2];
    int n = snprintf(text, sizeof text, "%s\n", value);
    return n > 0 && (size_t)n < sizeof text && write_atomic(root, relative, text, (size_t)n);
}

static int remove_file(const wchar_t *root, const char *relative)
{
    wchar_t p[PATHN];
    under(p, root, relative);
    if (DeleteFileW(p)) return 1;
    DWORD error = GetLastError();
    return error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND;
}

static int remove_tree(const wchar_t *path)
{
    DWORD a = GetFileAttributesW(path);
    if (a == INVALID_FILE_ATTRIBUTES) return 1;
    if (a & FILE_ATTRIBUTE_READONLY) SetFileAttributesW(path, a & ~FILE_ATTRIBUTE_READONLY);
    if (!(a & FILE_ATTRIBUTE_DIRECTORY)) return DeleteFileW(path) != 0;
    if (!(a & FILE_ATTRIBUTE_REPARSE_POINT)) {
        wchar_t *child = malloc(CMDN * sizeof *child);
        if (!child) return 0;
        swprintf(child, CMDN, L"%ls\\*", path);
        WIN32_FIND_DATAW found;
        HANDLE find = FindFirstFileW(child, &found);
        if (find != INVALID_HANDLE_VALUE) {
            do {
                if (!wcscmp(found.cFileName, L".") || !wcscmp(found.cFileName, L"..")) continue;
                swprintf(child, CMDN, L"%ls\\%ls", path, found.cFileName);
                remove_tree(child);
            } while (FindNextFileW(find, &found));
            FindClose(find);
        }
        free(child);
    }
    return RemoveDirectoryW(path) != 0;
}

static int lock_take(const wchar_t *root, DWORD wait_ms, HANDLE *out)
{
    wchar_t path[PATHN];
    make_dir(root, "data");
    under(path, root, "data/launcher.lock");
    ULONGLONG start = GetTickCount64();
    *out = INVALID_HANDLE_VALUE;
    for (;;) {
        HANDLE f = CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                               OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (f == INVALID_HANDLE_VALUE) {
            if (GetLastError() != ERROR_SHARING_VIOLATION) return 1;
        } else {
            OVERLAPPED at = {0};
            if (LockFileEx(f, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &at)) {
                *out = f;
                return 1;
            }
            CloseHandle(f);
        }
        if (GetTickCount64() - start >= wait_ms) return 0;
        Sleep(100);
    }
}

static void lock_release(HANDLE f)
{
    if (f == INVALID_HANDLE_VALUE) return;
    OVERLAPPED at = {0};
    UnlockFileEx(f, 0, 1, 0, &at);
    CloseHandle(f);
}

static int journal_load(const wchar_t *root, nx_journal *j, const char **why)
{
    static char text[NX_JOURNAL_TEXT];
    wchar_t p[PATHN];
    const char *problem = NULL;
    under(p, root, "data/update-trial.txt");
    int n = read_file(p, text, sizeof text);
    if (why) *why = "";
    if (n == -1) return JOURNAL_NONE;
    if (n < 0) problem = "cannot be read";
    else problem = nx_journal_parse(text, (size_t)n, j);
    if (!problem) return JOURNAL_OK;
    if (why) *why = problem;
    return n < 0 || !strcmp(problem, NX_TOO_MANY_KEYS) ? JOURNAL_UNREADABLE : JOURNAL_BAD;
}

static int journal_write(const wchar_t *root, const nx_journal *j)
{
    static char text[NX_JOURNAL_TEXT];
    int n = nx_journal_format(j, text, sizeof text);
    return n > 0 && write_atomic(root, "data/update-trial.txt", text, (size_t)n);
}

static void set_aside_journal(const wchar_t *root, const char *why)
{
    wchar_t from[PATHN], to[PATHN];
    under(from, root, "data/update-trial.txt");
    under(to, root, "data/update-trial.txt.bad");
    int moved = MoveFileExW(from, to, MOVEFILE_REPLACE_EXISTING);
    append_log(root, "update-trial.txt is invalid (%s); %s", why,
               moved ? "set aside as update-trial.txt.bad" : "it could not be set aside");
}

static int add_failed_shell(const wchar_t *root, const char *id)
{
    static char known[NX_FILE_MAX], next[NX_FILE_MAX];
    wchar_t p[PATHN];
    under(p, root, "shell/failed.txt");
    if (read_file(p, known, sizeof known) == -2) return 0;
    int added = nx_failed_add(known, id, next, sizeof next);
    if (!added) return 1;
    make_dir(root, "shell");
    return added > 0 && write_atomic(root, "shell/failed.txt", next, strlen(next));
}

static const char *revert_app(const wchar_t *root, const nx_journal *j)
{
    wchar_t from[NX_VALUE];
    if (!strcmp(j->from_app, j->to_app)) return "kept";
    MultiByteToWideChar(CP_UTF8, 0, j->from_app, -1, from, NX_VALUE);
    if (!release_ok(root, from)) return "missing";
    if (!write_pointer(root, "app/current.txt", j->from_app) || !remove_file(root, "app/previous.txt")) return "failed";
    return "restored";
}

static const char *revert_python(const wchar_t *root, const nx_journal *j)
{
    wchar_t old[PATHN], live[PATHN], failed[PATHN], next[PATHN];
    const char *result = "unchanged";
    if (!strcmp(j->python, "same")) return "kept";
    under(old, root, j->python);
    under(live, root, "python");
    if (strcmp(j->python, "next") && is_dir(old)) {
        if (path_exists(live)) {
            under(failed, root, "python.failed");
            remove_tree(failed);
            if (path_exists(failed)) swprintf(failed, PATHN, L"%ls\\python.failed-%llu", root, GetTickCount64());
            if (!MoveFileExW(live, failed, 0)) return "failed";
        }
        if (!MoveFileExW(old, live, 0)) return "failed";
        result = "restored";
    }
    under(next, root, "python.next");
    if (path_exists(next)) {
        if (!remove_tree(next)) return "failed";
        if (!strcmp(result, "unchanged")) result = "dropped";
    }
    return result;
}

static const char *revert_shell(const wchar_t *root, const nx_journal *j)
{
    if (!strcmp(j->from_shell, j->to_shell)) return "kept";
    if (j->from_shell[0] ? !write_pointer(root, "shell/current.txt", j->from_shell)
                         : !remove_file(root, "shell/current.txt")) return "failed";
    return remove_file(root, "shell/previous.txt") ? "restored" : "failed";
}

static const wchar_t *const stub_names[2] = {L"NX2Saria.exe", L"NX2navi.exe"};

static const char *revert_stub(const wchar_t *root, const nx_journal *j)
{
    wchar_t live[PATHN], old[PATHN], aside[PATHN];
    const char *result = "unchanged";
    if (!j->stub[0]) return "kept";
    const wchar_t *suffix = !strcmp(j->state, "applied") && nx_stub_only(j) ? L".failed" : L".new";
    for (int i = 0; i < 2; i++) {
        swprintf(live, PATHN, L"%ls\\%ls", root, stub_names[i]);
        swprintf(old, PATHN, L"%ls\\%ls.old", root, stub_names[i]);
        swprintf(aside, PATHN, L"%ls\\%ls%ls", root, stub_names[i], suffix);
        if (!path_exists(old)) continue;
        if (path_exists(live) && !MoveFileExW(live, aside, MOVEFILE_REPLACE_EXISTING)) return "failed";
        if (!MoveFileExW(old, live, 0)) {
            MoveFileExW(aside, live, 0);
            return "failed";
        }
        result = "restored";
    }
    return result;
}

static void stub_confirmed(const wchar_t *root, const char *nonce)
{
    wchar_t old[PATHN];
    int removed = 0, kept = 0;
    for (int i = 0; i < 2; i++) {
        swprintf(old, PATHN, L"%ls\\%ls.old", root, stub_names[i]);
        if (!path_exists(old)) continue;
        if (DeleteFileW(old)) removed++;
        else kept++;
    }
    append_log(root, "stub bridge confirmed revision=%d old removed=%d kept=%d trial=%s", STUB_REVISION, removed, kept,
               nonce);
}

static void confirm_core(const wchar_t *root, const nx_journal *trial)
{
    static nx_journal now;
    wchar_t next[PATHN];
    char kept[NX_VALUE * 4], shell[NX_VALUE * 2];
    if (!trial || !nx_core_pending(trial)) return;
    if (journal_load(root, &now, NULL) != JOURNAL_OK || strcmp(now.nonce, trial->nonce) || strcmp(now.state, "applied")) {
        append_log(root, "trial %s not confirmed by Tk: update-trial.txt changed or stayed", trial->nonce);
        return;
    }
    if (!nx_core_pending(&now)) return;
    under(next, root, "python.next");
    if (is_dir(next)) {
        append_log(root, "trial %s not confirmed by Tk: python.next is waiting", trial->nonce);
        return;
    }
    int stub = now.stub[0] != 0;
    snprintf(kept, sizeof kept, "app=%s->%s python=%s%s", now.from_app, now.to_app, now.python,
             stub ? " stub=old" : "");
    snprintf(shell, sizeof shell, "%s->%s", now.from_shell[0] ? now.from_shell : "none", now.to_shell);
    int result = nx_confirm_core(&now);
    int ok = result == NX_CONFIRM_DONE ? remove_file(root, "data/update-trial.txt") : journal_write(root, &now);
    if (!ok)
        append_log(root, "trial %s not confirmed by Tk: update-trial.txt could not be written", trial->nonce);
    else if (result == NX_CONFIRM_DONE)
        append_log(root, "trial %s confirmed by Tk, nothing pending %s", trial->nonce, kept);
    else
        append_log(root, "trial %s app confirmed by Tk, shell pending %s shell=%s", trial->nonce, kept, shell);
    if (ok && stub) stub_confirmed(root, trial->nonce);
}

static void revert(const wchar_t *root, const nx_journal *journal, const char *reason)
{
    int problems = 0;
    const char *failed = "none";
    if (!strcmp(journal->state, "applied")) {
        if (journal->to_shell[0] && strcmp(journal->to_shell, journal->from_shell)) {
            failed = journal->to_shell;
            problems += !add_failed_shell(root, journal->to_shell);
        }
        nx_journal applying = *journal;
        strcpy(applying.state, "applying");
        problems += !journal_write(root, &applying);
    }
    const char *app = revert_app(root, journal);
    const char *python = revert_python(root, journal);
    const char *shell = revert_shell(root, journal);
    const char *stub = revert_stub(root, journal);
    problems += !strcmp(app, "failed") + !strcmp(python, "failed") + !strcmp(shell, "failed") + !strcmp(stub, "failed");
    if (!problems) problems += !remove_file(root, "data/update-trial.txt");
    append_log(root, "rolled back reason=%s app %s<-%s:%s shell %s<-%s:%s python %s failed=%s trial=%s%s%s", reason,
               journal->from_app, journal->to_app, app, journal->from_shell[0] ? journal->from_shell : "none",
               journal->to_shell[0] ? journal->to_shell : "none", shell, python, failed, journal->nonce,
               journal->stub[0] ? " stub=" : "", journal->stub[0] ? stub : "");
    if (problems)
        append_log(root, "rollback incomplete (%d steps), journal kept for the next start trial=%s", problems,
                   journal->nonce);
}

static int swap_runtime(const wchar_t *root)
{
    static nx_journal journal;
    wchar_t next[PATHN], live[PATHN], old[PATHN] = {0};
    char name[NX_VALUE] = "none";
    const char *why;
    under(next, root, "python.next");
    if (!is_dir(next)) return SWAP_NOTHING;
    int state = journal_load(root, &journal, &why);
    int applying = state == JOURNAL_OK && !strcmp(journal.state, "applying");
    if (state == JOURNAL_BAD || state == JOURNAL_UNREADABLE || applying) {
        append_log(root, "swap runtime skipped: update-trial.txt %s", *why ? why : "is applying");
        return SWAP_BLOCKED;
    }
    under(live, root, "python");
    int moving = is_dir(live);
    if (moving) {
        int recorded = state == JOURNAL_OK && !strncmp(journal.python, "python.old", 10);
        if (recorded) {
            under(old, root, journal.python);
            recorded = !path_exists(old);
            if (recorded) memcpy(name, journal.python, sizeof name);
        }
        for (ULONGLONG n = GetTickCount64(); !recorded; n++) {
            snprintf(name, sizeof name, "python.old-%llu", n);
            under(old, root, name);
            recorded = !path_exists(old);
        }
        if (state == JOURNAL_OK && !strcmp(journal.python, "next")) {
            memcpy(journal.python, name, sizeof journal.python);
            if (!journal_write(root, &journal)) {
                append_log(root, "swap runtime skipped: %s could not be recorded in update-trial.txt", name);
                return SWAP_NOT_RECORDED;
            }
        }
        if (!MoveFileExW(live, old, 0)) {
            append_log(root, "swap runtime skipped: python is in use, error=%lu", GetLastError());
            return SWAP_IN_USE;
        }
    }
    if (!MoveFileExW(next, live, 0)) {
        DWORD error = GetLastError();
        if (moving) MoveFileExW(old, live, 0);
        append_log(root, "swap runtime failed: python.next could not move, error=%lu", error);
        return SWAP_IN_USE;
    }
    append_log(root, "swap runtime done old=%s trial=%s", name, state == JOURNAL_OK ? journal.nonce : "none");
    return SWAP_DONE;
}

static int record_health(const wchar_t *root, const char *shell, int confirmed)
{
    char text[512], known[17], line[96];
    int streak = 0;
    wchar_t p[PATHN];
    under(p, root, "shell/health.json");
    int n = read_file(p, text, sizeof text);
    if (!nx_health_read(text, known, &streak) && n != -1)
        append_log(root, "health.json is invalid; the streak starts again");
    streak = nx_health_next(known, streak, shell, confirmed);
    int len = nx_health_format(shell, streak, line, sizeof line);
    if (!write_atomic(root, "shell/health.json", line, (size_t)len))
        append_log(root, "health.json could not be written");
    return streak;
}

static void new_nonce(char out[33])
{
    GUID id;
    if (FAILED(CoCreateGuid(&id))) {
        memset(&id, 0, sizeof id);
        id.Data1 = GetCurrentProcessId();
        ULONGLONG tick = GetTickCount64();
        memcpy(id.Data4, &tick, sizeof tick);
    }
    const unsigned char *bytes = (const unsigned char *)&id;
    for (int i = 0; i < 16; i++) snprintf(out + 2 * i, 3, "%02x", bytes[i]);
}

static void append_text(wchar_t *out, size_t cap, const wchar_t *text, size_t count)
{
    size_t used = wcslen(out);
    for (size_t i = 0; i < count && used + 1 < cap; i++) out[used++] = text[i];
    out[used] = 0;
}

static void append_argument(wchar_t *out, size_t cap, const wchar_t *arg)
{
    if (out[0]) append_text(out, cap, L" ", 1);
    if (arg[0] && !wcspbrk(arg, L" \t\"")) {
        append_text(out, cap, arg, wcslen(arg));
        return;
    }
    append_text(out, cap, L"\"", 1);
    size_t slashes = 0;
    for (; *arg; arg++) {
        if (*arg == L'\\') {
            slashes++;
        } else {
            if (*arg == L'"') {
                for (size_t i = 0; i <= slashes; i++) append_text(out, cap, L"\\", 1);
            }
            slashes = 0;
        }
        append_text(out, cap, arg, 1);
    }
    for (size_t i = 0; i < slashes; i++) append_text(out, cap, L"\\", 1);
    append_text(out, cap, L"\"", 1);
}

static long start_release(const wchar_t *root, const wchar_t *ver, const wchar_t *args, const wchar_t *extra)
{
    static wchar_t cmd[CMDN];
    wchar_t python[PATHN];
    swprintf(python, PATHN, L"%ls\\python\\pythonw.exe", root);
    if (!path_exists(python)) {
        message(L"The launcher's Python is missing. Run NX2Saria-Setup.exe again to repair the installation.");
        return 1;
    }
    swprintf(cmd, CMDN, L"\"%ls\" \"%ls\\app\\%ls\\launcher\\start.pyw\" %ls %ls", python, root, ver, args, extra);
    SetEnvironmentVariableW(L"NX2SARIA_LAUNCHER_ROOT", root);
    SetEnvironmentVariableW(L"NX2SARIA_READY_FILE", NULL);
    SetEnvironmentVariableW(L"NX2SARIA_ENTRY", NULL);
    STARTUPINFOW si = {.cb = sizeof si};
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(python, cmd, NULL, NULL, FALSE, 0, NULL, root, &si, &pi)) {
        message(L"The launcher could not be started. Run NX2Saria-Setup.exe again to repair the installation.");
        return 1;
    }
    CloseHandle(pi.hThread);
    DWORD code = 0;
    long result = -1;
    if (WaitForSingleObject(pi.hProcess, QUICK_MS) == WAIT_OBJECT_0 && GetExitCodeProcess(pi.hProcess, &code))
        result = (long)code;
    CloseHandle(pi.hProcess);
    return result;
}

static int current_release(const wchar_t *root, wchar_t *ver, size_t n)
{
    wchar_t file[PATHN];
    swprintf(file, PATHN, L"%ls\\app\\current.txt", root);
    if (read_line(file, ver, n) && release_ok(root, ver)) return 1;
    swprintf(file, PATHN, L"%ls\\app\\previous.txt", root);
    return read_line(file, ver, n) && release_ok(root, ver);
}

static int run_tk(const wchar_t *root, const wchar_t *ver, const wchar_t *args, const wchar_t *extra,
                  const nx_journal *trial, int may_roll_back)
{
    wchar_t file[PATHN], prev[128], back[160];
    char from[NX_VALUE], to[NX_VALUE], reason[32];
    long code = start_release(root, ver, args, extra);
    if (code == -1 || code == 0) {
        confirm_core(root, trial);
        return 0;
    }
    int failed = may_roll_back && (code == STARTUP_FAILED || code > 0);
    if (failed && trial && nx_core_pending(trial)) {
        static nx_journal now;
        HANDLE lock;
        if (!lock_take(root, LOCK_AFTER_KILL_MS, &lock)) {
            append_log(root, "revert skipped, lock held reason=exit:%ld", code);
            failed = 0;
        } else {
            int pending = journal_load(root, &now, NULL) == JOURNAL_OK && !strcmp(now.nonce, trial->nonce);
            int stub_alone = pending && nx_stub_only(&now);
            if (pending) {
                snprintf(reason, sizeof reason, "exit:%ld", code);
                revert(root, &now, reason);
            }
            lock_release(lock);
            wchar_t restored[128];
            if (pending && !stub_alone && current_release(root, restored, 128)) {
                swprintf(back, 160, L"--rolled-back %hs", now.to_app);
                start_release(root, restored, args, back);
                return 0;
            }
        }
    }
    swprintf(file, PATHN, L"%ls\\app\\previous.txt", root);
    if (failed && read_line(file, prev, 128) && wcscmp(prev, ver) && release_ok(root, prev)) {
        swprintf(file, PATHN, L"%ls\\app\\current.txt", root);
        write_line(file, prev);
        swprintf(file, PATHN, L"%ls\\app\\previous.txt", root);
        DeleteFileW(file);
        to_utf8(ver, from, sizeof from);
        to_utf8(prev, to, sizeof to);
        append_log(root, "rolled back reason=exit:%ld app %s<-%s:restored", code, to, from);
        swprintf(back, 160, L"--rolled-back %ls", ver);
        start_release(root, prev, args, back);
        return 0;
    }
    if (code == STARTUP_FAILED) message(L"NX2Saria could not start. data\\logs\\crash.log in its folder says why.");
    return (int)code;
}

static void end_job(HANDLE job, HANDLE process)
{
    if (!job || !TerminateJobObject(job, 1)) TerminateProcess(process, 1);
    WaitForSingleObject(process, KILL_WAIT_MS);
    for (ULONGLONG start = GetTickCount64(); job && GetTickCount64() - start < KILL_WAIT_MS; Sleep(50)) {
        JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info;
        if (!QueryInformationJobObject(job, JobObjectBasicAccountingInformation, &info, sizeof info, NULL) ||
            !info.ActiveProcesses)
            break;
    }
}

static void run_electron(const wchar_t *root, const char *shell, const wchar_t *args, const wchar_t *extra,
                         const char *nonce, int owned, electron_result *result)
{
    static wchar_t cmd[CMDN];
    wchar_t exe[PATHN], ready[PATHN], entry[PATHN];
    char relative[NX_PATH], setting[16], text[16];
    memset(result, 0, sizeof *result);
    snprintf(relative, sizeof relative, "shell/%s/NX2Saria-Electron.exe", shell);
    under(exe, root, relative);
    snprintf(relative, sizeof relative, "data/ready/%s", nonce);
    under(ready, root, relative);
    make_dir(root, "data");
    make_dir(root, "data/ready");
    if (owned) DeleteFileW(ready);
    DWORD got = GetEnvironmentVariableA("NX2SARIA_CONFIRM_MS", setting, sizeof setting);
    unsigned long limit = nx_confirm_ms(got && got < sizeof setting ? setting : NULL, CONFIRM_MS);
    GetModuleFileNameW(NULL, entry, PATHN);
    SetEnvironmentVariableW(L"NX2SARIA_LAUNCHER_ROOT", root);
    SetEnvironmentVariableW(L"NX2SARIA_READY_FILE", ready);
    SetEnvironmentVariableW(L"NX2SARIA_ENTRY", entry);
    swprintf(cmd, CMDN, L"\"%ls\" %ls %ls", exe, args, extra);
    STARTUPINFOW si = {.cb = sizeof si};
    PROCESS_INFORMATION pi;
    ULONGLONG start = GetTickCount64();
    if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, CREATE_SUSPENDED, NULL, root, &si, &pi)) {
        snprintf(result->reason, sizeof result->reason, "spawn:%lu", GetLastError());
        return;
    }
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job && !AssignProcessToJobObject(job, pi.hProcess)) {
        append_log(root, "electron runs outside a job, error=%lu", GetLastError());
        CloseHandle(job);
        job = NULL;
    }
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    for (;;) {
        DWORD waited = WaitForSingleObject(pi.hProcess, POLL_MS);
        result->ms = (unsigned long)(GetTickCount64() - start);
        if (path_exists(ready)) {
            result->up = 1;
            result->busy = read_file(ready, text, sizeof text) >= 4 && !strncmp(text, "busy", 4);
            break;
        }
        if (waited == WAIT_OBJECT_0) {
            DWORD code = 0;
            GetExitCodeProcess(pi.hProcess, &code);
            snprintf(result->reason, sizeof result->reason, "exit:%lu", code);
            break;
        }
        if (result->ms >= limit) {
            snprintf(result->reason, sizeof result->reason, "timeout");
            break;
        }
        if (waited == WAIT_FAILED) Sleep(POLL_MS);
    }
    if (!result->up) end_job(job, pi.hProcess);
    if (job) CloseHandle(job);
    CloseHandle(pi.hProcess);
}

static void electron_up(const wchar_t *root, const char *shell, const char *nonce, const nx_journal *trial, int owned,
                        const electron_result *result)
{
    static nx_journal now;
    char relative[NX_PATH];
    if (!owned || result->busy) {
        append_log(root, "electron up in %lu ms but another launcher holds the lock: nothing committed", result->ms);
    } else {
        if (trial) {
            if (journal_load(root, &now, NULL) == JOURNAL_OK && !strcmp(now.nonce, nonce) &&
                !strcmp(now.state, "applied") && remove_file(root, "data/update-trial.txt")) {
                append_log(root, "trial %s confirmed in %lu ms", nonce, result->ms);
                if (now.stub[0]) stub_confirmed(root, nonce);
            } else
                append_log(root, "trial %s up in %lu ms but not committed: update-trial.txt changed or stayed", nonce,
                           result->ms);
        } else {
            append_log(root, "electron confirmed in %lu ms", result->ms);
        }
        int streak = record_health(root, shell, 1);
        append_log(root, "shell %s start confirmed=yes streak=%d/%d", shell, streak, NX_HEALTHY);
    }
    if (!trial) {
        snprintf(relative, sizeof relative, "data/ready/%s", nonce);
        remove_file(root, relative);
    }
}

static void log_start(const wchar_t *root, const nx_selection *s, const char *app, const nx_journal *trial, int held)
{
    append_log(root, "start ui=%s reason=%s setting=%s app=%s shell=%s interface=%ld trial=%s lock=%s", s->ui,
               s->reason, s->setting, app, s->shell[0] ? s->shell : "none", s->iface,
               trial ? trial->nonce : "none", held ? "held" : "free");
}

static void join_arguments(wchar_t *out, size_t cap, int argc, wchar_t **argv, const wchar_t *drop, int valued)
{
    size_t name = wcslen(drop);
    out[0] = 0;
    for (int i = 1; i < argc; i++) {
        if (!wcscmp(argv[i], drop)) {
            i += valued;
            continue;
        }
        if (valued && !wcsncmp(argv[i], drop, name) && argv[i][name] == L'=') continue;
        append_argument(out, cap, argv[i]);
    }
}

static char **utf8_arguments(int argc, wchar_t **argv, const char *rolled_back, int *count)
{
    char **out = calloc((size_t)argc + 2, sizeof *out);
    *count = 0;
    if (!out) return NULL;
    for (int i = 1; i < argc; i++) {
        if (rolled_back && !wcscmp(argv[i], L"--continue-update")) {
            i++;
            continue;
        }
        if (rolled_back && !wcsncmp(argv[i], L"--continue-update=", 18)) continue;
        int n = WideCharToMultiByte(CP_UTF8, 0, argv[i], -1, NULL, 0, NULL, NULL);
        char *arg = n > 0 ? malloc((size_t)n) : NULL;
        if (!arg) return NULL;
        to_utf8(argv[i], arg, n);
        out[(*count)++] = arg;
    }
    if (rolled_back) {
        out[(*count)++] = _strdup("--rolled-back");
        out[(*count)++] = _strdup(rolled_back);
    }
    return out;
}

static int after_rollback(const wchar_t *root, int argc, wchar_t **argv, const nx_journal *journal)
{
    static wchar_t args[CMDN];
    wchar_t ver[128], back[160];
    char app[NX_VALUE * 2], nonce[33];
    nx_selection s;
    electron_result result;
    if (!current_release(root, ver, 128)) {
        message(L"NX2Saria's files are incomplete. Run NX2Saria-Setup.exe again to repair the installation.");
        return 1;
    }
    join_arguments(args, CMDN, argc, argv, L"--continue-update", 1);
    swprintf(back, 160, L"--rolled-back %hs", journal->to_app);
    to_utf8(ver, app, sizeof app);
    int count = 0;
    char **list = utf8_arguments(argc, argv, journal->to_app, &count);
    if (list && !strcmp(journal->from_ui, "electron")) {
        nx_choose(read_relative, (void *)root, app, count, list, &s);
        if (!strcmp(s.ui, "electron")) {
            log_start(root, &s, app, NULL, 0);
            new_nonce(nonce);
            run_electron(root, s.shell, args, back, nonce, 1, &result);
            if (result.up) {
                electron_up(root, s.shell, nonce, NULL, 1, &result);
                return 0;
            }
            record_health(root, s.shell, 0);
            append_log(root, "electron failed reason=%s after %lu ms on the previous version too; opening Tk",
                       result.reason, result.ms);
        }
    }
    append_log(root, "start ui=tk reason=rolled_back app=%s", app);
    return run_tk(root, ver, args, back, NULL, 1);
}

static int electron_failed(const wchar_t *root, int argc, wchar_t **argv, const wchar_t *ver, const wchar_t *args,
                           const char *shell, const nx_journal *trial, int held_at_start,
                           const electron_result *result)
{
    static nx_journal now;
    HANDLE lock;
    int ours = lock_take(root, LOCK_AFTER_KILL_MS, &lock);
    int state = journal_load(root, &now, NULL);
    append_log(root, "electron failed reason=%s after %lu ms", result->reason, result->ms);
    if (!ours) {
        if (state != JOURNAL_NONE) append_log(root, "revert skipped, lock held reason=%s", result->reason);
        append_log(root, "start ui=tk reason=electron_failed lock=held");
        return run_tk(root, ver, args, L"", NULL, 0);
    }
    if (!held_at_start) record_health(root, shell, 0);
    int undo = state == JOURNAL_OK &&
               (!strcmp(now.state, "applying") || (trial && !strcmp(now.nonce, trial->nonce)));
    if (undo) revert(root, &now, result->reason);
    lock_release(lock);
    if (undo && !nx_stub_only(&now)) return after_rollback(root, argc, argv, &now);
    append_log(root, "start ui=tk reason=electron_failed %s, this once",
               undo ? "only the stub was on trial" : "no trial of this start is pending");
    return run_tk(root, ver, args, L"", NULL, 1);
}

static int relaunched_after_update(int argc, wchar_t **argv)
{
    for (int i = 1; i < argc; i++)
        if (!wcscmp(argv[i], L"--continue-update") || !wcsncmp(argv[i], L"--continue-update=", 18)) return 1;
    return 0;
}

static int launch(const wchar_t *root, int argc, wchar_t **argv, const wchar_t *raw)
{
    static nx_journal journal;
    static wchar_t filtered[CMDN];
    wchar_t ver[128];
    char app[NX_VALUE * 2], nonce[33];
    const char *why;
    HANDLE lock;
    int ours = lock_take(root, 0, &lock);
    int state = journal_load(root, &journal, &why);
    if (!ours && state == JOURNAL_OK && !strcmp(journal.state, "applied") && relaunched_after_update(argc, argv)) {
        ULONGLONG start = GetTickCount64();
        ours = lock_take(root, RELAUNCH_LOCK_MS, &lock);
        append_log(root, "relaunch after an update waited %lu ms for the lock: %s",
                   (unsigned long)(GetTickCount64() - start), ours ? "free" : "still held");
        state = journal_load(root, &journal, &why);
    }
    if (ours) {
        if (state == JOURNAL_BAD) set_aside_journal(root, why);
        if (state == JOURNAL_UNREADABLE) append_log(root, "update-trial.txt %s; left alone", why);
        if (state == JOURNAL_OK && !strcmp(journal.state, "applying")) revert(root, &journal, "applying");
        swap_runtime(root);
        state = journal_load(root, &journal, NULL);
        lock_release(lock);
    } else {
        wchar_t next[PATHN];
        if (state == JOURNAL_OK && !strcmp(journal.state, "applying"))
            append_log(root, "revert skipped, lock held reason=applying");
        under(next, root, "python.next");
        if (is_dir(next)) append_log(root, "swap runtime skipped: lock held");
    }
    const nx_journal *trial = ours && state == JOURNAL_OK && !strcmp(journal.state, "applied") ? &journal : NULL;
    if (!current_release(root, ver, 128)) {
        message(L"NX2Saria's files are incomplete. Run NX2Saria-Setup.exe again to repair the installation.");
        return 1;
    }
    to_utf8(ver, app, sizeof app);
    nx_selection s;
    int count = 0;
    char **list = utf8_arguments(argc, argv, NULL, &count);
    if (!list) return 1;
    nx_choose(read_relative, (void *)root, app, count, list, &s);
    log_start(root, &s, app, trial, !ours);
    const wchar_t *args = raw;
    if (!strcmp(s.reason, "flag_tk")) {
        join_arguments(filtered, CMDN, argc, argv, L"--tk", 0);
        args = filtered;
    }
    if (strcmp(s.ui, "electron")) {
        const wchar_t *offer = !strcmp(s.ui, "ask") ? L"--offer-electron" : L"";
        return run_tk(root, ver, args, offer, trial, ours || state == JOURNAL_NONE);
    }
    electron_result result;
    if (trial) memcpy(nonce, trial->nonce, sizeof nonce);
    else new_nonce(nonce);
    run_electron(root, s.shell, args, L"", nonce, ours, &result);
    if (result.up) {
        electron_up(root, s.shell, nonce, trial, ours, &result);
        return 0;
    }
    return electron_failed(root, argc, argv, ver, args, s.shell, trial, !ours, &result);
}

static void print_stub_info(void)
{
    char text[256];
    int n = snprintf(text, sizeof text,
                     "name=NX2Saria-stub\nrevision=%d\n"
                     "capabilities=electron ready-marker journal-revert swap-runtime stub-bridge\n",
                     STUB_REVISION);
    DWORD put = 0;
    HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
    if (out && out != INVALID_HANDLE_VALUE) WriteFile(out, text, (DWORD)n, &put, NULL);
}

static int shortcut_command(const wchar_t *root, int argc, wchar_t **argv)
{
    for (int i = 1; i + 1 < argc; i++) {
        int on = !wcscmp(argv[i + 1], L"on");
        if (!wcscmp(argv[i], L"--desktop-shortcut")) return set_shortcut(root, 1, on) ? 0 : 1;
        if (!wcscmp(argv[i], L"--shortcuts")) {
            int a = set_shortcut(root, 1, on), b = set_shortcut(root, 0, on);
            return a && b ? 0 : 1;
        }
    }
    return -1;
}

static int own_command(const wchar_t *root, int argc, wchar_t **argv)
{
    if (argc == 2 && !wcscmp(argv[1], L"--stub-info")) {
        print_stub_info();
        return 0;
    }
    if (argc == 2 && !wcscmp(argv[1], L"--swap-runtime")) {
        HANDLE lock;
        if (!lock_take(root, 0, &lock)) {
            append_log(root, "swap runtime skipped: lock held");
            return SWAP_LOCK_HELD;
        }
        int result = swap_runtime(root);
        lock_release(lock);
        return result;
    }
    return shortcut_command(root, argc, argv);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    wchar_t root[PATHN];
    (void)instance; (void)previous; (void)show;
    exe_dir(root, PATHN);
    if (!root[0]) return 1;
    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return 1;
    int result = own_command(root, argc, argv);
    if (result < 0) result = launch(root, argc, argv, args ? args : L"");
    LocalFree(argv);
    return result;
}
