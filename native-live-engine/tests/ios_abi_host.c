/* SPDX-License-Identifier: AGPL-3.0-or-later
 * Runs the iOS framework inside a booted Simulator (simctl spawn).
 *
 * The process imitates the unified app: SIGPIPE is ignored, crash handlers are
 * already installed, and the framework is loaded late from a small worker
 * stack. It checks the C ABI and that loading Go left the process as it was.
 * It does not simulate a live and is not a device test.
 */
#include <CoreFoundation/CoreFoundation.h>
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <unistd.h>
#include "idoly_live.h"

#define CHECK(value) do { if (!(value)) { \
    fprintf(stderr, "FAILED line %d: %s (errno %d)\n", __LINE__, #value, errno); exit(1); } } while (0)
enum { WORKERS = 8, CALLS = 200, INPUT_LIMIT = 16 * 1024 * 1024 };

static uint32_t (*abi_version)(void);
static int (*simulate)(const void *, size_t, void **, size_t *, void **, size_t *);
static void (*release)(void *);
static atomic_int urgent, faults, refused;
static char *fault_page;

static void on_urgent(int number) { (void)number; atomic_fetch_add(&urgent, 1); }
static void on_crash(int number) { (void)number; _exit(70); }
static void on_fault(int number, siginfo_t *info, void *context) {
    (void)number; (void)context;
    if (info->si_addr != fault_page || mprotect(fault_page, (size_t)getpagesize(), PROT_READ | PROT_WRITE))
        _exit(71);
    atomic_fetch_add(&faults, 1);  /* The interrupted store now succeeds. */
}

/* Darwin refuses even to report these two. */
static int fixed(int number) { return number == SIGKILL || number == SIGSTOP; }

static void install(int number, void (*handler)(int), int flags) {
    struct sigaction action = {0};
    action.sa_handler = handler;
    action.sa_flags = flags;
    CHECK(sigaction(number, &action, NULL) == 0);
}

static void refuse(const void *input, size_t length) {
    void *result = NULL, *failure = NULL;
    size_t result_length = 0, failure_length = 0;
    CHECK(simulate(input, length, &result, &result_length, &failure, &failure_length) == 1);
    CHECK(result == NULL && result_length == 0);
    CHECK(failure != NULL && failure_length > 0 && failure_length < 4096);
    release(failure);
    atomic_fetch_add(&refused, 1);
}

static void *worker(void *unused) {
    const char input[] = "{\"input_version\":1,\"music_id\":\"x\"}";
    for (int call = 0; call < CALLS; ++call) refuse(input, sizeof input - 1);
    return unused;
}

/* A fault outside Go must still reach the handler that the app installed. */
static void *raise_fault(void *unused) {
    CHECK(mprotect(fault_page, (size_t)getpagesize(), PROT_NONE) == 0);
    *(volatile char *)fault_page = 1;
    return unused;
}

static void run(void *(*body)(void *), size_t count) {
    pthread_t threads[WORKERS];
    pthread_attr_t attributes;
    CHECK(pthread_attr_init(&attributes) == 0 && pthread_attr_setstacksize(&attributes, 512 * 1024) == 0);
    for (size_t index = 0; index < count; ++index)
        CHECK(pthread_create(threads + index, &attributes, body, NULL) == 0);
    for (size_t index = 0; index < count; ++index) CHECK(pthread_join(threads[index], NULL) == 0);
    pthread_attr_destroy(&attributes);
}

static const char *framework;
static void *load(void *unused) {
    void *library = dlopen(framework, RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) fprintf(stderr, "%s\n", dlerror());
    CHECK(library != NULL);
    abi_version = (uint32_t (*)(void))dlsym(library, "IdolyLiveABIVersion");
    simulate = (int (*)(const void *, size_t, void **, size_t *, void **, size_t *))dlsym(library, "IdolyLiveSimulate");
    release = (void (*)(void *))dlsym(library, "IdolyLiveFree");
    CHECK(abi_version && simulate && release);
    CHECK(abi_version() == 1);  /* Returns only after the Go runtime has started. */
    return unused;
}

int main(int argc, char **argv) {
    struct sigaction before[NSIG], after;
    struct rlimit limit, observed_limit;
    char directory[4096];
    CHECK(argc == 2);
    framework = argv[1];
    /* Go would change to this bundle's directory; a bare executable would hide that. */
    CFURLRef info = CFBundleCopyResourceURL(CFBundleGetMainBundle(), CFSTR("Info"), CFSTR("plist"), NULL);
    CHECK(info != NULL);
    CFRelease(info);
    CHECK(chdir("/") == 0);
    CHECK(getrlimit(RLIMIT_NOFILE, &limit) == 0);
    limit.rlim_cur = 200;
    CHECK(setrlimit(RLIMIT_NOFILE, &limit) == 0);
    fault_page = mmap(NULL, (size_t)getpagesize(), PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    CHECK(fault_page != MAP_FAILED);

    install(SIGPIPE, SIG_IGN, 0);
    install(SIGURG, on_urgent, SA_RESTART);
    install(SIGABRT, on_crash, 0);  /* Deliberately without SA_ONSTACK. */
    install(SIGILL, on_crash, 0);
    struct sigaction fault = {0};
    fault.sa_sigaction = on_fault;
    fault.sa_flags = SA_SIGINFO;
    CHECK(sigaction(SIGSEGV, &fault, NULL) == 0 && sigaction(SIGBUS, &fault, NULL) == 0);
    for (int number = 1; number < NSIG; ++number)
        CHECK(fixed(number) || sigaction(number, NULL, before + number) == 0);

    run(load, 1);
    int replaced = 0;
    for (int number = 1; number < NSIG; ++number) {
        if (fixed(number)) continue;
        CHECK(sigaction(number, NULL, &after) == 0);
        if (number == SIGSEGV || number == SIGBUS || number == SIGFPE) {
            replaced += after.sa_sigaction != before[number].sa_sigaction;
            continue;
        }
        if (after.sa_sigaction != before[number].sa_sigaction || after.sa_flags != before[number].sa_flags)
            fprintf(stderr, "signal %d changed\n", number);
        CHECK(after.sa_sigaction == before[number].sa_sigaction && after.sa_flags == before[number].sa_flags);
    }
    CHECK(replaced == 3);
    CHECK(getcwd(directory, sizeof directory) != NULL && strcmp(directory, "/") == 0);
    CHECK(getrlimit(RLIMIT_NOFILE, &observed_limit) == 0 && observed_limit.rlim_cur == limit.rlim_cur);

    const char *invalid[] = {"{}", "{", "\xff", "[]", "{\"input_version\":9}",
        "{\"input_version\":1,\"unknown_field\":true}", "{\"input_version\":1}{}"};
    for (size_t index = 0; index < sizeof invalid / sizeof *invalid; ++index)
        refuse(invalid[index], strlen(invalid[index]));
    refuse(NULL, 0);
    refuse(NULL, 1);
    char *oversized = malloc(INPUT_LIMIT + 1);
    CHECK(oversized != NULL);
    memset(oversized, ' ', INPUT_LIMIT + 1);
    refuse(oversized, INPUT_LIMIT + 1);
    free(oversized);
    release(NULL);
    void *slot = NULL;
    size_t length = 0;
    CHECK(simulate("{}", 2, NULL, &length, &slot, &length) == 1 && slot == NULL);

    run(worker, WORKERS);
    CHECK(atomic_load(&urgent) == 0);

    int pair[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, pair) == 0 && close(pair[1]) == 0);
    errno = 0;
    CHECK(write(pair[0], "x", 1) == -1 && errno == EPIPE);
    run(raise_fault, 1);
    raise_fault(NULL);  /* This thread has called Go before. */
    CHECK(atomic_load(&faults) == 2);
    refuse("{}", 2);

    printf("{\"schema\":1,\"ok\":true,\"abi_version\":%u,\"invalid_calls\":%d,\"concurrent_calls\":%d,"
           "\"concurrent_threads\":%d,\"signals_unchanged_except\":[%d,%d,%d],\"sigpipe_still_ignored\":true,"
           "\"preemption_signals\":0,\"faults_forwarded_to_app\":%d,\"working_directory_unchanged\":true,"
           "\"open_file_limit_unchanged\":true,\"full_simulation_tested\":false,\"device_tested\":false}\n",
           abi_version(), atomic_load(&refused), WORKERS * CALLS, WORKERS, SIGFPE, SIGBUS, SIGSEGV, atomic_load(&faults));
    return 0;
}
