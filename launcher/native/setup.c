#include "common.h"
#include <bcrypt.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <zlib.h>
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#include "stub_logic.h"
#pragma GCC diagnostic pop

#define TRAILER 48
#define WM_DONE (WM_APP + 1)
#define SEED_PREFIX "shell-seed/"
#define SEED_INFO "shell-seed/shell.txt"
#define SEED_ARCHIVE "shell-seed/shell.zip"
#define DAMAGED L"The setup is damaged. Download it again."
#define NOT_WRITTEN L"%ls could not be written. Close NX2Saria if it is open, then run the setup again."
#define LOCK_HELD L"NX2Saria is open. Close it, then run the setup again."
#define LOCK_WAIT_MS 3000

typedef struct {
    wchar_t exe[PATHN], dest[PATHN], src_dir[PATHN];
    uint64_t off, size;
    wchar_t version[32];
    int shortcuts, launch, quiet;
    int result;
    wchar_t error[512];
    uint64_t written;
    unsigned long files;
    char seed[17];
    const char *shell;
} Setup;

static Setup S;
static HWND g_wnd;

static void draw_sprig(HDC dc)
{
    POINT leaves[3][6] = {
        {{60, 60}, {42, 42}, {39, 20}, {48, 8}, {63, 22}, {66, 43}},
        {{56, 59}, {34, 57}, {17, 43}, {17, 29}, {37, 29}, {55, 43}},
        {{64, 62}, {61, 41}, {72, 23}, {88, 22}, {89, 39}, {75, 55}},
    };
    HBRUSH fill[3] = {CreateSolidBrush(RGB(169, 203, 160)), CreateSolidBrush(RGB(120, 173, 138)),
                      CreateSolidBrush(RGB(79, 145, 121))};
    HPEN outline = CreatePen(PS_SOLID, 1, RGB(220, 228, 190));
    HGDIOBJ old_pen = SelectObject(dc, outline), old_brush = SelectObject(dc, fill[0]);
    for (int i = 0; i < 3; i++) {
        SelectObject(dc, fill[i]);
        for (int j = 0; j < 6; j++) leaves[i][j].x += 16, leaves[i][j].y += 17;
        Polygon(dc, leaves[i], 6);
    }
    HPEN stem = CreatePen(PS_SOLID, 3, RGB(35, 79, 59));
    SelectObject(dc, stem);
    MoveToEx(dc, 60, 92, NULL); LineTo(dc, 58, 61);
    MoveToEx(dc, 58, 73, NULL); LineTo(dc, 34, 47);
    MoveToEx(dc, 61, 78, NULL); LineTo(dc, 84, 50);
    HPEN gold = CreatePen(PS_SOLID, 3, RGB(217, 189, 122));
    SelectObject(dc, gold);
    MoveToEx(dc, 60, 92, NULL); LineTo(dc, 58, 72);
    SelectObject(dc, old_pen); SelectObject(dc, old_brush);
    DeleteObject(gold); DeleteObject(stem); DeleteObject(outline);
    for (int i = 0; i < 3; i++) DeleteObject(fill[i]);
}

static void fail_msg(const wchar_t *fmt, const wchar_t *arg)
{
    swprintf(S.error, 512, fmt, arg ? arg : L"");
    S.result = 1;
}

typedef struct { HANDLE f; uint64_t base, size; } Src;

typedef struct {
    char name[PATHN];
    uint64_t local;
    uint32_t csize, usize, crc;
    uint16_t method;
} Entry;

typedef struct {
    unsigned char *data;
    uint32_t size, count, at, index;
} Dir;

typedef struct {
    char id[17], sha256[65];
    uint64_t size;
} Seed;

static int src_read(Src *s, uint64_t at, void *buf, DWORD n)
{
    LARGE_INTEGER li;
    DWORD got = 0;
    if (at + n > s->size) return 0;
    li.QuadPart = (LONGLONG)(s->base + at);
    if (!SetFilePointerEx(s->f, li, NULL, FILE_BEGIN)) return 0;
    return ReadFile(s->f, buf, n, &got, NULL) && got == n;
}

static uint16_t le16(const unsigned char *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t le32(const unsigned char *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint64_t le64(const unsigned char *p) { return (uint64_t)le32(p) | (uint64_t)le32(p + 4) << 32; }

static int read_trailer(void)
{
    unsigned char t[TRAILER];
    HANDLE f = CreateFileW(S.exe, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (f == INVALID_HANDLE_VALUE) return 0;
    LARGE_INTEGER size, li;
    DWORD got = 0;
    int ok = GetFileSizeEx(f, &size) && size.QuadPart > TRAILER;
    if (ok) {
        li.QuadPart = size.QuadPart - TRAILER;
        ok = SetFilePointerEx(f, li, NULL, FILE_BEGIN) && ReadFile(f, t, TRAILER, &got, NULL) && got == TRAILER &&
             !memcmp(t, "NX2NSET1", 8);
    }
    CloseHandle(f);
    if (!ok) return 0;
    S.off = le64(t + 8);
    S.size = le64(t + 16);
    char v[25];
    memcpy(v, t + 24, 24);
    v[24] = 0;
    MultiByteToWideChar(CP_UTF8, 0, v, -1, S.version, 32);
    return S.off + S.size <= (uint64_t)size.QuadPart;
}

static int make_dirs(wchar_t *path)
{
    for (wchar_t *p = path + 3; *p; p++) {
        if (*p == L'\\') {
            *p = 0;
            if (!is_dir(path) && !CreateDirectoryW(path, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) {
                *p = L'\\';
                return 0;
            }
            *p = L'\\';
        }
    }
    return 1;
}

static int safe_name(const char *name)
{
    if (!name[0] || name[0] == '/' || name[0] == '\\' || strchr(name, ':')) return 0;
    for (const char *p = name; *p; p++)
        if ((p == name || p[-1] == '/' || p[-1] == '\\') && p[0] == '.' && p[1] == '.' &&
            (p[2] == '/' || p[2] == '\\' || !p[2]))
            return 0;
    return 1;
}

static int extract_entry(Src *z, uint64_t local, uint32_t csize, uint32_t usize, uint16_t method, uint32_t crc,
                         const wchar_t *target)
{
    unsigned char lh[30];
    if (!src_read(z, local, lh, 30) || le32(lh) != 0x04034b50) return 0;
    uint64_t data = local + 30 + le16(lh + 26) + le16(lh + 28);
    HANDLE out = CreateFileW(target, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (out == INVALID_HANDLE_VALUE) return 0;
    static unsigned char in[1 << 16], buf[1 << 17];
    uLong check = crc32(0L, Z_NULL, 0);
    int ok = 1;
    uint64_t left = csize, pos = data, total = 0;
    z_stream st;
    memset(&st, 0, sizeof st);
    if (method == 8 && inflateInit2(&st, -MAX_WBITS) != Z_OK) ok = 0;
    while (ok && (left || (method == 8 && st.avail_in))) {
        DWORD n = (DWORD)(left < sizeof in ? left : sizeof in);
        if (n && !src_read(z, pos, in, n)) { ok = 0; break; }
        pos += n;
        left -= n;
        if (method == 0) {
            DWORD put;
            check = crc32(check, in, n);
            ok = WriteFile(out, in, n, &put, NULL) && put == n;
            total += n;
            continue;
        }
        st.next_in = in;
        st.avail_in = n;
        do {
            st.next_out = buf;
            st.avail_out = sizeof buf;
            int r = inflate(&st, Z_NO_FLUSH);
            if (r != Z_OK && r != Z_STREAM_END && !(r == Z_BUF_ERROR && st.avail_in == 0)) { ok = 0; break; }
            DWORD have = (DWORD)(sizeof buf - st.avail_out), put;
            if (have) {
                check = crc32(check, buf, have);
                if (!WriteFile(out, buf, have, &put, NULL) || put != have) { ok = 0; break; }
                total += have;
            }
            if (r == Z_STREAM_END) { left = 0; st.avail_in = 0; break; }
        } while (st.avail_out == 0);
    }
    if (method == 8) inflateEnd(&st);
    CloseHandle(out);
    S.written += total;
    return ok && total == usize && check == crc;
}

static int dir_open(Src *z, Dir *d)
{
    unsigned char eocd[22];
    memset(d, 0, sizeof *d);
    if (z->size < 22 || !src_read(z, z->size - 22, eocd, 22) || le32(eocd) != 0x06054b50) return 0;
    d->count = le16(eocd + 10);
    d->size = le32(eocd + 12);
    d->data = malloc(d->size ? d->size : 1);
    if (d->data && src_read(z, le32(eocd + 16), d->data, d->size)) return 1;
    free(d->data);
    d->data = NULL;
    return 0;
}

static int dir_next(Dir *d, Entry *e)
{
    if (d->index == d->count) return 0;
    const unsigned char *c = d->data + d->at;
    if (d->at + 46 > d->size || le32(c) != 0x02014b50) return -1;
    uint16_t nlen = le16(c + 28), xlen = le16(c + 30), clen = le16(c + 32);
    e->method = le16(c + 10);
    e->crc = le32(c + 16);
    e->csize = le32(c + 20);
    e->usize = le32(c + 24);
    e->local = le32(c + 42);
    if (nlen >= PATHN || d->at + 46 + nlen > d->size || (e->method != 0 && e->method != 8)) return -1;
    memcpy(e->name, c + 46, nlen);
    e->name[nlen] = 0;
    d->at += 46 + nlen + xlen + clen;
    d->index++;
    return 1;
}

static void dir_close(Dir *d) { free(d->data); }

static int seed_name(const char *name) { return !strncmp(name, SEED_PREFIX, sizeof SEED_PREFIX - 1); }

static int unpack(Src *z, const wchar_t *dest)
{
    Dir d;
    Entry e;
    if (!dir_open(z, &d)) { fail_msg(DAMAGED, NULL); return 0; }
    wchar_t target[PATHN], wname[PATHN];
    int ok = 1, more = 0;
    for (uint32_t i = 0; ok && (more = dir_next(&d, &e)) > 0; i++) {
        if (seed_name(e.name)) continue;
        if (!safe_name(e.name)) { ok = 0; break; }
        MultiByteToWideChar(CP_UTF8, 0, e.name, -1, wname, PATHN);
        for (wchar_t *p = wname; *p; p++)
            if (*p == L'/') *p = L'\\';
        swprintf(target, PATHN, L"%ls\\%ls", dest, wname);
        size_t tl = wcslen(target);
        if (tl && target[tl - 1] == L'\\') {
            target[tl - 1] = 0;
            ok = make_dirs(wcscat(target, L"\\")) && (is_dir(target) || CreateDirectoryW(target, NULL));
            continue;
        }
        if (!make_dirs(target)) { ok = 0; break; }
        if (!extract_entry(z, e.local, e.csize, e.usize, e.method, e.crc, target)) {
            fail_msg(NOT_WRITTEN, target);
            dir_close(&d);
            return 0;
        }
        S.files++;
        if (g_wnd && (i & 31) == 0) InvalidateRect(g_wnd, NULL, FALSE);
    }
    dir_close(&d);
    if (!ok || more < 0) { fail_msg(DAMAGED, NULL); return 0; }
    return 1;
}

static int find_entry(Src *z, const char *name, Entry *out)
{
    Dir d;
    int more, found = 0;
    if (!dir_open(z, &d)) return -1;
    while (!found && (more = dir_next(&d, out)) > 0) found = !strcmp(out->name, name);
    dir_close(&d);
    return found ? 1 : more < 0 ? -1 : 0;
}

static int unpacked_size(Src *z, uint64_t *out)
{
    Dir d;
    Entry e;
    int more;
    if (!dir_open(z, &d)) return 0;
    while ((more = dir_next(&d, &e)) > 0)
        if (!seed_name(e.name)) *out += e.usize;
    dir_close(&d);
    return !more;
}

static int stored_window(Src *z, const Entry *e, Src *out)
{
    unsigned char lh[30];
    if (e->method != 0 || e->csize != e->usize) return 0;
    if (!src_read(z, e->local, lh, 30) || le32(lh) != 0x04034b50) return 0;
    uint64_t data = e->local + 30 + le16(lh + 26) + le16(lh + 28);
    if (data + e->csize > z->size) return 0;
    out->f = z->f;
    out->base = z->base + data;
    out->size = e->csize;
    return 1;
}

static int sha256_hex(Src *s, char hex[65])
{
    static unsigned char buf[1 << 16];
    unsigned char digest[32];
    BCRYPT_ALG_HANDLE alg = NULL;
    BCRYPT_HASH_HANDLE hash = NULL;
    int ok = !BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) &&
             !BCryptCreateHash(alg, &hash, NULL, 0, NULL, 0, 0);
    for (uint64_t at = 0; ok && at < s->size;) {
        DWORD n = (DWORD)(s->size - at < sizeof buf ? s->size - at : sizeof buf);
        ok = src_read(s, at, buf, n) && !BCryptHashData(hash, buf, n, 0);
        at += n;
    }
    ok = ok && !BCryptFinishHash(hash, digest, sizeof digest, 0);
    if (hash) BCryptDestroyHash(hash);
    if (alg) BCryptCloseAlgorithmProvider(alg, 0);
    for (int i = 0; ok && i < 32; i++) snprintf(hex + 2 * i, 3, "%02x", digest[i]);
    return ok;
}

static int lower_hex(const char *s, size_t want)
{
    return strlen(s) == want && strspn(s, "0123456789abcdef") == want;
}

static int seed_value(const char *text, const char *key, char *out, size_t cap)
{
    size_t k = strlen(key);
    for (const char *at = text; *at;) {
        size_t len = strcspn(at, "\n");
        if (len > k && !strncmp(at, key, k) && at[k] == '=' && len - k - 1 < cap) {
            memcpy(out, at + k + 1, len - k - 1);
            out[len - k - 1] = 0;
            return 1;
        }
        at += len + (at[len] == '\n');
    }
    return 0;
}

static int seed_parse(Src *s, Seed *seed)
{
    char text[512], size[24], *end;
    if (!s->size || s->size >= sizeof text || !src_read(s, 0, text, (DWORD)s->size)) return 0;
    text[s->size] = 0;
    if (!seed_value(text, "id", seed->id, sizeof seed->id) ||
        !seed_value(text, "sha256", seed->sha256, sizeof seed->sha256) ||
        !seed_value(text, "size", size, sizeof size))
        return 0;
    seed->size = strtoull(size, &end, 10);
    return end != size && !*end && lower_hex(seed->id, 16) && lower_hex(seed->sha256, 64) &&
           !strncmp(seed->id, seed->sha256, 16);
}

static void setup_log(const char *format, ...)
{
    char line[512];
    wchar_t path[PATHN];
    SYSTEMTIME now;
    GetLocalTime(&now);
    int n = snprintf(line, sizeof line, "%02u:%02u:%02u setup: ", now.wHour, now.wMinute, now.wSecond);
    va_list ap;
    va_start(ap, format);
    vsnprintf(line + n, sizeof line - n - 2, format, ap);
    va_end(ap);
    line[sizeof line - 3] = 0;
    strcat(line, "\r\n");
    swprintf(path, PATHN, L"%ls\\data\\logs\\launcher.log", S.dest);
    if (!make_dirs(path)) return;
    HANDLE f = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    DWORD put = 0;
    WriteFile(f, line, (DWORD)strlen(line), &put, NULL);
    CloseHandle(f);
}

static int under_dest(wchar_t *out, const wchar_t *relative)
{
    int n = swprintf(out, PATHN, L"%ls\\%ls", S.dest, relative);
    return n > 0 && n < PATHN;
}

static int dest_has(const wchar_t *relative)
{
    wchar_t p[PATHN];
    return under_dest(p, relative) && path_exists(p);
}

static int fresh_install(void)
{
    return !dest_has(L"app\\current.txt") && !dest_has(L"shell\\current.txt") &&
           !dest_has(L"data\\launcher-ui.json") && !dest_has(L"data\\update-trial.txt");
}

static void drop_tree(const wchar_t *path)
{
    DWORD a = GetFileAttributesW(path);
    if (a == INVALID_FILE_ATTRIBUTES) return;
    if (a & FILE_ATTRIBUTE_READONLY) SetFileAttributesW(path, a & ~FILE_ATTRIBUTE_READONLY);
    if (!(a & FILE_ATTRIBUTE_DIRECTORY)) {
        DeleteFileW(path);
        return;
    }
    if (!(a & FILE_ATTRIBUTE_REPARSE_POINT)) {
        wchar_t *child = malloc(PATHN * sizeof *child);
        WIN32_FIND_DATAW found;
        if (!child) return;
        swprintf(child, PATHN, L"%ls\\*", path);
        HANDLE find = FindFirstFileW(child, &found);
        if (find != INVALID_HANDLE_VALUE) {
            do {
                if (!wcscmp(found.cFileName, L".") || !wcscmp(found.cFileName, L"..")) continue;
                int n = swprintf(child, PATHN, L"%ls\\%ls", path, found.cFileName);
                if (n > 0 && n < PATHN) drop_tree(child);
            } while (FindNextFileW(find, &found));
            FindClose(find);
        }
        free(child);
    }
    RemoveDirectoryW(path);
}

static int move_into_place(const wchar_t *from, const wchar_t *to)
{
    for (int attempt = 0; attempt < 100; attempt++) {
        if (MoveFileExW(from, to, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) return 1;
        Sleep(50);
    }
    return 0;
}

static int write_whole(const wchar_t *relative, const char *text)
{
    wchar_t path[PATHN], tmp[PATHN];
    if (!under_dest(path, relative) || !make_dirs(path)) return 0;
    int n = swprintf(tmp, PATHN, L"%ls.tmp", path);
    if (n <= 0 || n >= PATHN) return 0;
    HANDLE f = CreateFileW(tmp, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return 0;
    DWORD put = 0, len = (DWORD)strlen(text);
    BOOL ok = WriteFile(f, text, len, &put, NULL) && put == len && FlushFileBuffers(f);
    CloseHandle(f);
    if (ok && move_into_place(tmp, path)) return 1;
    DeleteFileW(tmp);
    return 0;
}

static int read_dest(void *context, const char *relative, char *out, size_t cap)
{
    wchar_t wide[PATHN], path[PATHN];
    (void)context;
    if (!MultiByteToWideChar(CP_UTF8, 0, relative, -1, wide, PATHN)) return -1;
    for (wchar_t *p = wide; *p; p++)
        if (*p == L'/') *p = L'\\';
    return under_dest(path, wide) && read_file(path, out, cap) >= 0 ? 0 : -1;
}

static int remove_dest_file(const wchar_t *relative)
{
    wchar_t path[PATHN];
    if (!under_dest(path, relative)) return 0;
    if (DeleteFileW(path)) return 1;
    DWORD error = GetLastError();
    return error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND;
}

static int revert_shell_pointers(const nx_journal *j)
{
    char pointer[NX_VALUE + 2];
    snprintf(pointer, sizeof pointer, "%s\n", j->from_shell);
    return (j->from_shell[0] ? write_whole(L"shell\\current.txt", pointer) : remove_dest_file(L"shell\\current.txt")) &&
           remove_dest_file(L"shell\\previous.txt");
}

static void settle_trial(const char *version)
{
    static char text[NX_JOURNAL_TEXT], out[NX_JOURNAL_TEXT];
    static nx_journal journal;
    nx_settlement settled;
    char shell[17];
    wchar_t path[PATHN];
    if (!under_dest(path, L"data\\update-trial.txt")) return;
    int n = read_file(path, text, sizeof text);
    if (n == -1) return;
    const char *problem = n < 0 ? "cannot be read" : nx_journal_parse(text, (size_t)n, &journal);
    if (problem) {
        setup_log("settled trial unknown action=kept_invalid");
        return;
    }
    nx_current_shell(read_dest, NULL, shell);
    nx_settle(&journal, version, shell, &settled);
    int done = 1;
    if (settled.revert_shell) done = revert_shell_pointers(&journal);
    if (done && settled.remove) done = remove_dest_file(L"data\\update-trial.txt");
    if (done && settled.write) {
        int len = nx_journal_format(&journal, out, sizeof out);
        done = len > 0 && write_whole(L"data\\update-trial.txt", out);
    }
    if (done) setup_log("settled trial %s action=%s", journal.nonce, settled.action);
    else setup_log("trial %s not settled: its files could not be changed", journal.nonce);
}

static void settle_install(const char *version)
{
    wchar_t waiting[PATHN];
    if (under_dest(waiting, L"python.next") && path_exists(waiting)) {
        drop_tree(waiting);
        setup_log("python.next removed");
    }
    settle_trial(version);
}

static uint64_t free_bytes(void)
{
    ULARGE_INTEGER avail;
    uint64_t have = GetDiskFreeSpaceExW(S.dest, &avail, NULL, NULL) ? avail.QuadPart : UINT64_MAX;
    wchar_t text[32];
    DWORD got = GetEnvironmentVariableW(L"NX2SARIA_SETUP_FREE_BYTES", text, 32);
    if (got && got < 32) {
        uint64_t cap = wcstoull(text, NULL, 10);
        if (cap < have) have = cap;
    }
    return have;
}

static int enough_space(Src *payload, Src *archive)
{
    uint64_t need = 0;
    if (!unpacked_size(payload, &need) || !unpacked_size(archive, &need)) {
        fail_msg(DAMAGED, NULL);
        return 0;
    }
    uint64_t have = free_bytes();
    if (have >= need) return 1;
    swprintf(S.error, 512, L"Not enough free space: NX2Saria needs %llu MB and the drive has %llu MB free. "
             L"Free some space, then run the setup again.", (unsigned long long)((need + 0xfffff) >> 20),
             (unsigned long long)(have >> 20));
    S.error[511] = 0;
    S.result = 1;
    setup_log("not enough free space: need %llu B, free %llu B", (unsigned long long)need, (unsigned long long)have);
    return 0;
}

static int shell_trial_journal(const Seed *seed)
{
    static char text[NX_JOURNAL_TEXT];
    unsigned char random[16];
    char version[NX_VALUE];
    nx_journal j;
    memset(&j, 0, sizeof j);
    if (BCryptGenRandom(NULL, random, sizeof random, BCRYPT_USE_SYSTEM_PREFERRED_RNG)) {
        setup_log("shell trial journal not written: no random bytes for its nonce");
        return 0;
    }
    if (!WideCharToMultiByte(CP_UTF8, 0, S.version, -1, version, sizeof version, NULL, NULL)) version[0] = 0;
    strcpy(j.state, "applied");
    strcpy(j.from_app, version);
    strcpy(j.to_app, version);
    strcpy(j.to_shell, seed->id);
    strcpy(j.python, "same");
    strcpy(j.from_ui, "tk");
    for (int i = 0; i < 16; i++) snprintf(j.nonce + 2 * i, 3, "%02x", random[i]);
    int n = nx_journal_format(&j, text, sizeof text);
    if (n <= 0) {
        setup_log("shell trial journal not written: version %s is not one the journal can name", version);
        return 0;
    }
    if (!write_whole(L"data\\update-trial.txt", text)) {
        setup_log("shell trial journal not written: data/update-trial.txt could not be written");
        return 0;
    }
    setup_log("shell trial journal written nonce=%s", j.nonce);
    return 1;
}

static int install_shell(Src *archive, const Seed *seed)
{
    wchar_t id[17], relative[64], part[PATHN], final[PATHN];
    char digest[65], pointer[24];
    ULONGLONG began = GetTickCount64();
    unsigned long files = S.files;
    uint64_t written = S.written;
    if (archive->size != seed->size || !sha256_hex(archive, digest) || strcmp(digest, seed->sha256)) {
        setup_log("shell %s not installed: size or sha256 differ from the setup's entry", seed->id);
        fail_msg(DAMAGED, NULL);
        return 0;
    }
    MultiByteToWideChar(CP_UTF8, 0, seed->id, -1, id, 17);
    swprintf(relative, 64, L"shell\\%ls.part", id);
    int fits = under_dest(part, relative);
    swprintf(relative, 64, L"shell\\%ls", id);
    if (!fits || !under_dest(final, relative)) {
        setup_log("shell %s not installed: the folder's path is too long", seed->id);
        fail_msg(L"The folder %ls cannot be created.", S.dest);
        return 0;
    }
    drop_tree(part);
    if (!unpack(archive, part)) {
        drop_tree(part);
        setup_log("shell %s not installed: it could not be unpacked", seed->id);
        return 0;
    }
    drop_tree(final);
    snprintf(pointer, sizeof pointer, "%s\n", seed->id);
    if (!move_into_place(part, final)) {
        drop_tree(part);
        setup_log("shell %s not installed: its folder could not be renamed", seed->id);
        fail_msg(NOT_WRITTEN, final);
        return 0;
    }
    if (!write_whole(L"shell\\current.txt", pointer) || !shell_trial_journal(seed) ||
        !write_whole(L"data\\launcher-ui.json", "{\n \"ui\": \"auto\"\n}\n")) {
        setup_log("shell %s unpacked but shell/current.txt, its trial journal or launcher-ui.json could not be "
                  "written", seed->id);
        fail_msg(NOT_WRITTEN, final);
        return 0;
    }
    setup_log("shell %s installed: sha256 ok, %lu files, %llu B in %llu ms; launcher-ui.json ui=auto", seed->id,
              S.files - files, (unsigned long long)(S.written - written),
              (unsigned long long)(GetTickCount64() - began));
    return 1;
}

static int seed_shell(Src *payload, int fresh)
{
    Entry info, archive;
    Src info_data, archive_data;
    Seed seed;
    int has_info = find_entry(payload, SEED_INFO, &info), has_archive = find_entry(payload, SEED_ARCHIVE, &archive);
    if (!has_info && !has_archive) return 1;
    if (has_info != 1 || has_archive != 1 || !stored_window(payload, &info, &info_data) ||
        !stored_window(payload, &archive, &archive_data) || !seed_parse(&info_data, &seed)) {
        setup_log("shell not installed: the setup's files or its shell entry are damaged");
        fail_msg(DAMAGED, NULL);
        return 0;
    }
    memcpy(S.seed, seed.id, sizeof S.seed);
    if (!fresh) {
        S.shell = "kept";
        return 1;
    }
    S.shell = "failed";
    if (!enough_space(payload, &archive_data) || !install_shell(&archive_data, &seed)) return 0;
    S.shell = "installed";
    return 1;
}

static int unzip(int fresh)
{
    Src z;
    z.f = CreateFileW(S.exe, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (z.f == INVALID_HANDLE_VALUE) { fail_msg(L"The setup cannot read itself.", NULL); return 0; }
    z.base = S.off;
    z.size = S.size;
    int ok = seed_shell(&z, fresh) && unpack(&z, S.dest);
    CloseHandle(z.f);
    return ok;
}

static int installed_ok(const wchar_t *dest, const wchar_t *ver)
{
    wchar_t p[PATHN];
    swprintf(p, PATHN, L"%ls\\app\\%ls\\launcher\\start.pyw", dest, ver);
    if (!ver[0] || !path_exists(p)) return 0;
    swprintf(p, PATHN, L"%ls\\python\\pythonw.exe", dest);
    return path_exists(p);
}

static DWORD WINAPI work(void *arg)
{
    wchar_t cur[PATHN], have[64];
    (void)arg;
    swprintf(cur, PATHN, L"%ls\\app\\current.txt", S.dest);
    int newer_installed = read_line(cur, have, 64) && version_cmp(have, S.version) > 0 && installed_ok(S.dest, have);
    int fresh = fresh_install();
    ULONGLONG began = GetTickCount64();
    wchar_t probe[PATHN];
    swprintf(probe, PATHN, L"%ls\\x", S.dest);
    S.shell = "none";
    if (!make_dirs(probe)) {
        fail_msg(L"The folder %ls cannot be created.", S.dest);
    } else {
        char version[96];
        HANDLE lock = INVALID_HANDLE_VALUE;
        int replaces = !newer_installed && !fresh;
        if (!WideCharToMultiByte(CP_UTF8, 0, S.version, -1, version, sizeof version, NULL, NULL)) version[0] = 0;
        if (replaces) {
            wchar_t lock_path[PATHN];
            if (!under_dest(lock_path, L"data\\launcher.lock") || !make_dirs(lock_path) ||
                !lock_file_take(lock_path, LOCK_WAIT_MS, &lock)) {
                fail_msg(LOCK_HELD, NULL);
                setup_log("another launcher holds the lock: nothing installed");
            }
        }
        if (!newer_installed && !S.result) unzip(fresh);
        if (replaces && !S.result) settle_install(version);
        else if (!fresh) setup_log("trial left as it was");
        lock_file_release(lock);
        setup_log("version=%s over=%s result=%s files=%lu bytes=%llu ms=%llu shell_seed=%s shell=%s", version,
                  newer_installed ? "newer" : fresh ? "fresh" : "existing", S.result ? "failed" : "ok", S.files,
                  (unsigned long long)S.written, (unsigned long long)(GetTickCount64() - began),
                  S.seed[0] ? S.seed : "none", S.shell);
    }
    if (!S.result) {
        if (S.shortcuts) {
            set_shortcut(S.dest, 0, 1);
            set_shortcut(S.dest, 1, 1);
        }
        write_uninstall_entry(S.dest, newer_installed ? have : S.version, (DWORD)(S.written / 1024 + 1));
    }
    if (g_wnd) PostMessageW(g_wnd, WM_DONE, 0, 0);
    return 0;
}

static LRESULT CALLBACK wndproc(HWND w, UINT m, WPARAM wp, LPARAM lp)
{
    switch (m) {
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(w, &ps);
        RECT r;
        GetClientRect(w, &r);
        HBRUSH bg = CreateSolidBrush(RGB(0x0c, 0x2e, 0x1b)), edge = CreateSolidBrush(RGB(0xa9, 0x87, 0x4f));
        FillRect(dc, &r, edge);
        RECT in = {r.left + 2, r.top + 2, r.right - 2, r.bottom - 2};
        FillRect(dc, &in, bg);
        draw_sprig(dc);
        HFONT big = CreateFontW(-26, 0, 0, 0, FW_SEMIBOLD, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, L"Segoe UI");
        HFONT small = CreateFontW(-16, 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, L"Segoe UI");
        SetBkMode(dc, TRANSPARENT);
        SetTextColor(dc, RGB(0xf3, 0xec, 0xdc));
        HGDIOBJ of = SelectObject(dc, big);
        TextOutW(dc, 120, 30, APP_NAME, (int)wcslen(APP_NAME));
        SelectObject(dc, small);
        SetTextColor(dc, RGB(0xe9, 0xdc, 0xc0));
        wchar_t line[96];
        swprintf(line, 96, L"Installing version %ls\x2026  %llu MB", S.version, (unsigned long long)(S.written >> 20));
        TextOutW(dc, 120, 66, line, (int)wcslen(line));
        SelectObject(dc, of);
        DeleteObject(big);
        DeleteObject(small);
        DeleteObject(bg);
        DeleteObject(edge);
        EndPaint(w, &ps);
        return 0;
    }
    case WM_TIMER:
        InvalidateRect(w, NULL, FALSE);
        return 0;
    case WM_DONE:
        DestroyWindow(w);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(w, m, wp, lp);
}

static void run_with_window(HINSTANCE inst)
{
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = wndproc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursor(NULL, IDC_WAIT);
    wc.hIcon = LoadIconW(inst, MAKEINTRESOURCEW(1));
    wc.lpszClassName = L"NX2SariaSetup";
    RegisterClassW(&wc);
    int w = 440, h = 120;
    int x = (GetSystemMetrics(SM_CXSCREEN) - w) / 2, y = (GetSystemMetrics(SM_CYSCREEN) - h) / 3;
    g_wnd = CreateWindowExW(WS_EX_APPWINDOW, wc.lpszClassName, L"NX2Saria Setup", WS_POPUP | WS_VISIBLE, x, y, w, h,
                            NULL, NULL, inst, NULL);
    SetTimer(g_wnd, 1, 200, NULL);
    HANDLE t = CreateThread(NULL, 0, work, NULL, 0, NULL);
    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    WaitForSingleObject(t, INFINITE);
    CloseHandle(t);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmdline, int show)
{
    (void)prev; (void)cmdline; (void)show;
    GetModuleFileNameW(NULL, S.exe, PATHN);
    exe_dir(S.src_dir, PATHN);
    S.shortcuts = S.launch = 1;
    S.dest[0] = 0;
    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    for (int i = 1; argv && i < argc; i++) {
        if (!wcscmp(argv[i], L"--dest") && i + 1 < argc) {
            GetFullPathNameW(argv[++i], PATHN, S.dest, NULL);
        } else if (!wcscmp(argv[i], L"--no-shortcuts")) S.shortcuts = 0;
        else if (!wcscmp(argv[i], L"--no-launch")) S.launch = 0;
        else if (!wcscmp(argv[i], L"--quiet")) S.quiet = 1;
    }
    if (argv) LocalFree(argv);
    if (!S.dest[0]) {
        wchar_t base[PATHN];
        if (!known_folder(&FOLDERID_UserProgramFiles, base, PATHN)) {
            DWORD got = GetEnvironmentVariableW(L"LOCALAPPDATA", base, PATHN);
            if (!got || got >= PATHN - 16) return 1;
            wcscat(base, L"\\Programs");
        }
        wchar_t legacy[PATHN];
        swprintf(S.dest, PATHN, L"%ls\\%ls", base, APP_NAME);
        swprintf(legacy, PATHN, L"%ls\\NX2navi", base);
        if (!is_dir(S.dest) && is_dir(legacy)) wcscpy(S.dest, legacy);
    }
    size_t dl = wcslen(S.dest);
    while (dl > 3 && (S.dest[dl - 1] == L'\\' || S.dest[dl - 1] == L'/')) S.dest[--dl] = 0;
    if (!read_trailer()) {
        MessageBoxW(NULL, L"This setup is incomplete. Download NX2Saria-Setup.exe again.", APP_NAME, MB_ICONERROR);
        return 1;
    }
    if (S.quiet) work(NULL);
    else run_with_window(inst);
    if (S.result) {
        if (!S.quiet) MessageBoxW(NULL, S.error, APP_NAME, MB_OK | MB_ICONERROR);
        return 2;
    }
    if (S.launch) {
        static wchar_t cmd[PATHN * 3];
        wchar_t exe[PATHN];
        swprintf(exe, PATHN, L"%ls\\NX2Saria.exe", S.dest);
        swprintf(cmd, PATHN * 3, L"\"%ls\" --from \"%ls\"", exe, S.src_dir);
        STARTUPINFOW si = {.cb = sizeof si};
        PROCESS_INFORMATION pi;
        if (CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, S.dest, &si, &pi)) {
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
        }
    }
    return 0;
}
