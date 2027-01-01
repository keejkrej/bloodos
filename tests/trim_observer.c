// Test-only glibc probe for trim_latency.py. The release executable is unchanged.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <malloc.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static int (*real_trim)(size_t);
static int observer;
static pid_t main_tid;

__attribute__((constructor)) static void prepare(void) {
    const char *value = getenv("BLOODOS_TEST_TRIM_FD");
    if (!value) _exit(125);
    char *end;
    long fd = strtol(value, &end, 10);
    if (*end || fd < 3 || fd > INT_MAX) _exit(125);
    observer = (int)fd;
    struct sockaddr_storage peer;
    socklen_t len = sizeof(peer);
    int type;
    socklen_t size = sizeof(type);
    if (getpeername(observer, (struct sockaddr *)&peer, &len) || peer.ss_family != AF_UNIX ||
        getsockopt(observer, SOL_SOCKET, SO_TYPE, &type, &size) || type != SOCK_DGRAM ||
        fcntl(observer, F_SETFD, FD_CLOEXEC) ||
        unsetenv("LD_PRELOAD") || unsetenv("BLOODOS_TEST_TRIM_FD")) _exit(125);

    real_trim = dlsym(RTLD_NEXT, "malloc_trim");
    if (!real_trim) _exit(125);
    main_tid = getpid();
}

static uint64_t monotonic_ns(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) _exit(125);
    return (uint64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int malloc_trim(size_t pad) {
    if (!real_trim) _exit(125);
    if (pad || gettid() != main_tid) return real_trim(pad);

    // Signal the driver before timing. A full socket must never stall the UI.
    int saved = errno;
    send(observer, "T", 1, MSG_DONTWAIT | MSG_NOSIGNAL);
    errno = saved;
    uint64_t times[2];
    times[0] = monotonic_ns();
    int result = real_trim(pad);
    saved = errno;
    times[1] = monotonic_ns();
    send(observer, times, sizeof(times), MSG_DONTWAIT | MSG_NOSIGNAL);
    errno = saved;
    return result;
}
