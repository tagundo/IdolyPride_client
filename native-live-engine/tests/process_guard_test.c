/* SPDX-License-Identifier: AGPL-3.0-or-later
 * Linked with ios/process_guard.c, so these calls take the path that the Go
 * runtime takes inside the iOS framework. signal(), getcwd() and getrlimit()
 * are not guarded and report what really happened to the process.
 */
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <unistd.h>

#define CHECK(value) do { if (!(value)) { fprintf(stderr, "line %d: %s\n", __LINE__, #value); exit(1); } } while (0)

static void app(int number) { (void)number; }
static void runtime(int number) { (void)number; }

static int install(int number, void (*handler)(int), struct sigaction *previous) {
    struct sigaction action;
    memset(&action, 0, sizeof action);
    action.sa_handler = handler;
    return sigaction(number, &action, previous);
}

int main(void) {
    const int faults[] = {SIGSEGV, SIGBUS, SIGFPE};
    const int kept[] = {SIGPIPE, SIGURG, SIGILL, SIGTRAP, SIGABRT, SIGTERM, SIGUSR1};
    struct sigaction observed;
    char before[4096], after[4096];
    struct rlimit limit, lowered;
    size_t index;

    for (index = 0; index < sizeof faults / sizeof *faults; ++index) {
        CHECK(signal(faults[index], app) != SIG_ERR);
        CHECK(install(faults[index], runtime, &observed) == 0 && observed.sa_handler == app);
        CHECK(sigaction(faults[index], NULL, &observed) == 0 && observed.sa_handler == runtime);
        CHECK(signal(faults[index], SIG_DFL) == runtime);
    }
    for (index = 0; index < sizeof kept / sizeof *kept; ++index) {
        CHECK(signal(kept[index], app) != SIG_ERR);
        CHECK(install(kept[index], runtime, NULL) == 0);
        CHECK(install(kept[index], runtime, &observed) == 0 && observed.sa_handler == app);
        CHECK(signal(kept[index], SIG_DFL) == app);
    }
    /* The host requires this exact disposition before it starts any server. */
    CHECK(signal(SIGPIPE, SIG_IGN) != SIG_ERR && install(SIGPIPE, runtime, NULL) == 0);
    CHECK(signal(SIGPIPE, SIG_IGN) == SIG_IGN);
    /* A crashing runtime may still end the process through SIGABRT. */
    CHECK(signal(SIGABRT, app) != SIG_ERR && install(SIGABRT, SIG_DFL, NULL) == 0);
    CHECK(signal(SIGABRT, SIG_DFL) == SIG_DFL);

    CHECK(getcwd(before, sizeof before) != NULL && strcmp(before, "/") != 0);
    CHECK(chdir("/") == 0 && getcwd(after, sizeof after) != NULL && strcmp(before, after) == 0);
    CHECK(getrlimit(RLIMIT_NOFILE, &limit) == 0);
    lowered = limit;
    lowered.rlim_cur = 64;
    CHECK(setrlimit(RLIMIT_NOFILE, &lowered) == 0 && getrlimit(RLIMIT_NOFILE, &lowered) == 0);
    CHECK(lowered.rlim_cur == limit.rlim_cur);
    return 0;
}
