// One private, full-duplex stream connecting Blood to the RPC client.
// Only the writer touches the outgoing socket under backpressure. A large
// file save must not block a keystroke or wait for the remote host.
#define _GNU_SOURCE
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#define LIMIT (8u << 20)
typedef struct Request {
    struct Request *next;
    size_t size;
    char data[];
} Request;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t available = PTHREAD_COND_INITIALIZER;
static pthread_t writer;
static Request *first, *last;
static size_t queued;
static int closing;
static pid_t child;
static int channel = -1;
static char *buffer;
static size_t used, capacity, ready, scanned;
static const char lost[] = "{\"event\":\"disconnected\",\"error\":\"Host connection ended\"}";

static void *write_loop(void *unused) {
    (void)unused;
    pthread_mutex_lock(&lock);
    for (;;) {
        while (!first && !closing) pthread_cond_wait(&available, &lock);
        if (closing) break;
        Request *msg = first;
        pthread_mutex_unlock(&lock);
        size_t sent = 0;
        while (sent < msg->size) {
            ssize_t n = send(channel, msg->data + sent, msg->size - sent, MSG_NOSIGNAL);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) break;
            sent += n;
        }
        pthread_mutex_lock(&lock);
        if (sent != msg->size) {
            closing = 1;
            shutdown(channel, SHUT_RDWR);
        }
        first = msg->next;
        if (!first) last = NULL;
        queued -= msg->size;
        free(msg);
    }
    pthread_mutex_unlock(&lock);
    return NULL;
}

void bos_host_stop(void) {
    if (channel < 0) return;
    pthread_mutex_lock(&lock);
    closing = 1;
    pthread_cond_signal(&available);
    shutdown(channel, SHUT_RDWR);
    pthread_mutex_unlock(&lock);
    pthread_join(writer, NULL);
    close(channel);
    channel = -1;
    while (first) {
        Request *next = first->next;
        free(first);
        first = next;
    }
    last = NULL;
    queued = used = capacity = ready = scanned = 0;
    free(buffer);
    buffer = NULL;
    // The client is ours. The detached host and the PTYs belong to the user.
    pid_t exited;
    do { exited = waitpid(child, NULL, WNOHANG); } while (exited < 0 && errno == EINTR);
    if (!exited) {
        kill(child, SIGTERM);
        // A wedged relay must not freeze the UI indefinitely on Reconnect.
        // Give Node a brief chance to release any SSH tunnel gracefully.
        for (int i = 0; i < 10; ++i) {
            if (waitpid(child, NULL, WNOHANG) == child) return;
            usleep(5000);
        }
        kill(child, SIGKILL);
        while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
    }
}

int32_t bos_host_start(const uint8_t *path, size_t n) {
    char workspace[PATH_MAX], script[PATH_MAX];
    if (n >= sizeof workspace || (n && memchr(path, 0, n))) return 0;
    if (n) memcpy(workspace, path, n);
    workspace[n] = 0;
    char *file = getenv("BLOODOS_CLIENT");
    if (!file || file[0] != '/') {
        ssize_t len = readlink("/proc/self/exe", script, sizeof script - 1);
        if (len <= 0) return 0;
        script[len] = 0;
        char *slash = strrchr(script, '/');
        if (!slash || (size_t)(slash - script) + sizeof "/host/client.mjs" > sizeof script) return 0;
        strcpy(slash, "/host/client.mjs");
        file = script;
    }
    if (access(file, R_OK)) return 0;
    bos_host_stop();
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair)) return 0;
    posix_spawn_file_actions_t actions;
    char *argv[] = {"node", file, "--workspace", workspace, NULL};
    if (posix_spawn_file_actions_init(&actions)) goto fail;
    int bad = posix_spawn_file_actions_adddup2(&actions, pair[1], STDIN_FILENO)
           || posix_spawn_file_actions_adddup2(&actions, pair[1], STDOUT_FILENO)
           || posix_spawn_file_actions_addclosefrom_np(&actions, 3)
           || posix_spawnp(&child, "node", &actions, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    if (bad) goto fail;
    channel = pair[0];
    closing = 0;
    if (pthread_create(&writer, NULL, write_loop, NULL)) {
        channel = -1;
        kill(child, SIGKILL);
        waitpid(child, NULL, 0);
        goto fail;
    }
    close(pair[1]);
    return 1;
fail:
    close(pair[0]);
    close(pair[1]);
    return 0;
}

int32_t bos_host_fd(void) { return channel; }

int32_t bos_host_send(const uint8_t *data, size_t n) {
    if (channel < 0 || !n || n >= LIMIT || memchr(data, '\n', n)) return 0;
    Request *msg = malloc(sizeof *msg + n + 1);
    if (!msg) return 0;
    msg->next = NULL;
    msg->size = n + 1;
    memcpy(msg->data, data, n);
    msg->data[n] = '\n';
    pthread_mutex_lock(&lock);
    if (closing || queued + msg->size > LIMIT) {
        pthread_mutex_unlock(&lock);
        free(msg);
        return 0;
    }
    queued += msg->size;
    if (last) last->next = msg;
    else first = msg;
    last = msg;
    pthread_cond_signal(&available);
    pthread_mutex_unlock(&lock);
    return 1;
}

uint64_t bos_host_next(void) {
    if (channel < 0) return 0;
    if (ready) return ready;
    for (;;) {
        if (used > scanned) {
            char *end = memchr(buffer + scanned, '\n', used - scanned);
            if (end) {
                ready = (size_t)(end - buffer);
                if (ready) return ready;
                break;
            }
            scanned = used;
        }
        if (used == capacity) {
            if (capacity == LIMIT) break;
            size_t wanted = capacity ? 2 * capacity : 16384;
            char *buf = realloc(buffer, wanted);
            if (!buf) break;
            buffer = buf;
            capacity = wanted;
        }
        ssize_t n = recv(channel, buffer + used, capacity - used, MSG_DONTWAIT);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return 0;
        if (n <= 0) break;
        used += n;
    }
    bos_host_stop();
    return sizeof lost - 1;
}

void bos_host_take(uint8_t *dst, size_t n) {
    if (channel < 0 && n == sizeof lost - 1) {
        memcpy(dst, lost, n);
    } else if (ready && n == ready) {
        memcpy(dst, buffer, n);
        used -= n + 1;
        memmove(buffer, buffer + n + 1, used);
        scanned = ready = 0;
    }
}
