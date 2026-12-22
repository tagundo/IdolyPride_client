/* SPDX-License-Identifier: AGPL-3.0-or-later
 * Keeps the Go runtime from changing process-wide state of the game app.
 *
 * The iOS engine shares one process with Unity, CPython and their SDKs. Loading
 * a Go c-archive replaces the SIGPIPE and SIGURG dispositions, changes the
 * working directory to the app bundle and raises the open-file limit. The Go
 * objects reach libSystem through ordinary undefined symbols, so these private
 * definitions, linked into the same image, answer those calls instead. They are
 * never exported: every other image keeps using libSystem directly.
 *
 * Reasons and Go 1.27.3 source references: ../README.md, "iOS 프로세스 안전".
 */
#include <dlfcn.h>
#include <signal.h>
#include <stddef.h>
#include <sys/resource.h>
#include <unistd.h>

#define PRIVATE __attribute__((visibility("hidden")))

typedef int (*SignalAction)(int, const struct sigaction *, struct sigaction *);

/* The runtime needs its own handler only for the faults that it turns into a
 * recoverable Go panic; it forwards the same faults raised by other code. It
 * may also restore the default SIGABRT action while it is already crashing. */
static int allowed(int number, const struct sigaction *action) {
    return number == SIGSEGV || number == SIGBUS || number == SIGFPE
        || (number == SIGABRT && action->sa_handler == SIG_DFL);
}

PRIVATE int sigaction(int number, const struct sigaction *restrict action,
                      struct sigaction *restrict previous) {
    /* First called by the runtime's load-time constructor, before any of its
     * signal handlers exists; the handlers only ever read the stored value. */
    static SignalAction system_action;
    SignalAction call = __atomic_load_n(&system_action, __ATOMIC_ACQUIRE);
    if (call == NULL) {
        call = (SignalAction)dlsym(RTLD_NEXT, "sigaction");
        if (call == NULL) return -1;
        __atomic_store_n(&system_action, call, __ATOMIC_RELEASE);
    }
    if (action != NULL && !allowed(number, action)) action = NULL;
    return action == NULL && previous == NULL ? 0 : call(number, action, previous);
}

PRIVATE int chdir(const char *path) {
    (void)path;
    return 0;
}

PRIVATE int setrlimit(int resource, const struct rlimit *limit) {
    (void)resource;
    (void)limit;
    return 0;
}
