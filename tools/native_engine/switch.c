// Process-exit world switch. Never call Python or recursively delete data here.
#ifndef _WIN32
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
typedef char unit;
#define EXPORT __attribute__((visibility("default")))
#define copy_path strdup
#define exists(p) (access((p), F_OK) == 0)
#define move(a,b) (renameat2(AT_FDCWD,(a),AT_FDCWD,(b),RENAME_NOREPLACE) == 0)
#include <fcntl.h>
#else
#include <windows.h>
#include <wchar.h>
typedef wchar_t unit;
#define EXPORT __declspec(dllexport)
#define copy_path _wcsdup
#define exists(p) (GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES)
#define move(a,b) MoveFileW((a),(b))
#endif
#include <stdlib.h>

static unit *live, *target, *old, *permit;
static int registered;
#ifndef _WIN32
static pid_t owner;
#endif

static void finish(void) {
#ifndef _WIN32
    if (getpid() != owner) return;
#endif
    if (!permit || !exists(permit) || !exists(target) || exists(old)) return;
#ifndef _WIN32
    if (renameat2(AT_FDCWD, live, AT_FDCWD, target, RENAME_EXCHANGE) == 0) return;
    if (errno != ENOSYS && errno != EINVAL && errno != EOPNOTSUPP) return;
#endif
    if (move(live, old) && !move(target, live)) {
        // Never overwrite a directory that appeared during the switch.
        (void)move(old, live);
    }
}

EXPORT void endkeep_disarm(void) {
    free(permit); permit = NULL;
    free(live); live = NULL;
    free(target); target = NULL;
    free(old); old = NULL;
}

EXPORT int endkeep_arm(const unit *a, const unit *b, const unit *c, const unit *d) {
    if (!registered) {
#ifdef _WIN32
        HMODULE module;
        if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
                                (LPCWSTR)&registered, &module)) return 0;
#endif
        if (atexit(finish)) return 0;
        registered = 1;
    }
    endkeep_disarm();
#ifndef _WIN32
    owner = getpid();
#endif
    live = copy_path(a);
    target = copy_path(b);
    old = copy_path(c);
    permit = copy_path(d);
    if (live && target && old && permit) return 1;
    endkeep_disarm();
    return 0;
}
