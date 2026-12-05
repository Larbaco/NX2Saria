#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

#define N 4096

static void utf8(const wchar_t *wide, char *out, int cap)
{
    if (!WideCharToMultiByte(CP_UTF8, 0, wide, -1, out, cap, NULL, NULL)) out[0] = 0;
}

static void touch(const wchar_t *path, const char *text)
{
    wchar_t tmp[N];
    swprintf(tmp, N, L"%ls.tmp", path);
    FILE *f = _wfopen(tmp, L"wb");
    if (!f) return;
    fputs(text, f);
    fclose(f);
    MoveFileExW(tmp, path, MOVEFILE_REPLACE_EXISTING);
}

static int hold(const wchar_t *lock, const wchar_t *held, const wchar_t *stop)
{
    HANDLE f = CreateFileW(lock, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    OVERLAPPED at = {0};
    if (f == INVALID_HANDLE_VALUE || !LockFileEx(f, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &at))
        return 1;
    touch(held, "held");
    for (int i = 0; i < 1200 && GetFileAttributesW(stop) == INVALID_FILE_ATTRIBUTES; i++) Sleep(50);
    return 0;
}

static void first_line(const wchar_t *path, char *out, int cap)
{
    FILE *f = _wfopen(path, L"rb");
    out[0] = 0;
    if (!f) return;
    if (fgets(out, cap, f)) out[strcspn(out, "\r\n")] = 0;
    fclose(f);
}

static void record(const wchar_t *root, const wchar_t *self, const char *tag, int argc, wchar_t **argv)
{
    wchar_t path[N], ready[N] = L"", entry[N] = L"";
    char text[N];
    swprintf(path, N, L"%ls\\calls.txt", root);
    FILE *f = _wfopen(path, L"ab");
    if (!f) return;
    GetEnvironmentVariableW(L"NX2SARIA_READY_FILE", ready, N);
    GetEnvironmentVariableW(L"NX2SARIA_ENTRY", entry, N);
    utf8(wcsrchr(self, L'\\') + 1, text, N);
    fprintf(f, "%s\t%s", text, tag);
    utf8(ready, text, N);
    fprintf(f, "\t%s", text);
    utf8(entry, text, N);
    fprintf(f, "\t%s", text);
    for (int i = 1; i < argc; i++) {
        utf8(argv[i], text, N);
        fprintf(f, "\t%s", text);
    }
    fputc('\n', f);
    fclose(f);
}

static void spawn_child(const wchar_t *self, const wchar_t *root, long ms)
{
    static wchar_t cmd[N * 2];
    swprintf(cmd, N * 2, L"\"%ls\" --child %ld \"%ls\\child-done\"", self, ms, root);
    STARTUPINFOW si = {.cb = sizeof si};
    PROCESS_INFORMATION pi;
    if (CreateProcessW(self, cmd, NULL, NULL, FALSE, 0, NULL, root, &si, &pi)) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    wchar_t self[N], folder[N], path[N], root[N] = L"", ready[N] = L"";
    char tag[128], line[256];
    int argc = 0;
    (void)instance; (void)previous; (void)args; (void)show;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return 99;
    if (argc == 5 && !wcscmp(argv[1], L"--hold")) return hold(argv[2], argv[3], argv[4]);
    if (argc == 4 && !wcscmp(argv[1], L"--child")) {
        Sleep((DWORD)_wtol(argv[2]));
        touch(argv[3], "done");
        return 0;
    }
    GetModuleFileNameW(NULL, self, N);
    wcscpy(folder, self);
    *wcsrchr(folder, L'\\') = 0;
    GetEnvironmentVariableW(L"NX2SARIA_LAUNCHER_ROOT", root, N);
    GetEnvironmentVariableW(L"NX2SARIA_READY_FILE", ready, N);
    swprintf(path, N, L"%ls\\id.txt", folder);
    first_line(path, tag, sizeof tag);
    record(root, self, tag, argc, argv);
    swprintf(path, N, L"%ls\\plan.txt", folder);
    FILE *plan = _wfopen(path, L"rb");
    if (!plan) return 0;
    int code = 0;
    while (fgets(line, sizeof line, plan)) {
        line[strcspn(line, "\r\n")] = 0;
        if (!strcmp(line, "marker")) touch(ready, "");
        else if (!strcmp(line, "marker busy")) touch(ready, "busy\n");
        else if (!strncmp(line, "sleep ", 6)) Sleep((DWORD)atol(line + 6));
        else if (!strncmp(line, "child ", 6)) spawn_child(self, root, atol(line + 6));
        else if (!strncmp(line, "exit ", 5)) {
            code = atoi(line + 5);
            break;
        }
    }
    fclose(plan);
    return code;
}
