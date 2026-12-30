// Device checkpoints are process-local. Only the UI loop uses this store.
// Keep the lock on a separate inode so it survives replacement of the JSON.
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#define MAX_CHECKPOINT (16 * 1024 * 1024)
static int directory = -1, owner = -1, source = -1;
static char checkpoint[32], temporary[32];
static int present;
static struct stat expected;

void bos_device_recovery_close(void) {
    if (source >= 0) close(source);
    if (owner >= 0) close(owner);
    if (directory >= 0) close(directory);
    source = owner = directory = -1;
    present = 0;
}

static int state_dir(const uint8_t *base, size_t n) {
    if (!n || n >= PATH_MAX || base[0] != '/' || memchr(base, 0, n)) return -1;
    char path[PATH_MAX];
    memcpy(path, base, n);
    path[n] = 0;
    int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
    int fd = open("/", flags);
    if (fd < 0) return -1;
    // Do not follow a checkout symlink or change modes on existing paths.
    char *cursor = NULL;
    for (char *p = strtok_r(path, "/", &cursor); p; p = strtok_r(NULL, "/", &cursor)) {
        if (!strcmp(p, "..") || !strcmp(p, ".")) goto fail;
        if (mkdirat(fd, p, 0700) && errno != EEXIST) goto fail;
        int next = openat(fd, p, flags);
        if (next < 0) goto fail;
        close(fd);
        fd = next;
    }
    struct stat st;
    if (fstat(fd, &st) || st.st_uid != geteuid() || (st.st_mode & 0077)) goto fail;
    return fd;
fail:
    close(fd);
    return -1;
}

static int private_file(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_uid == geteuid() &&
        st->st_nlink == 1 && !(st->st_mode & 0077);
}

static int same_checkpoint(const struct stat *st) {
    // A rename away and back changes ctime even when the file is unchanged.
    return private_file(st) && st->st_dev == expected.st_dev && st->st_ino == expected.st_ino &&
        st->st_size == expected.st_size && st->st_mtim.tv_sec == expected.st_mtim.tv_sec &&
        st->st_mtim.tv_nsec == expected.st_mtim.tv_nsec;
}

// Returns saved bytes, 0 for a new workspace, -2 for a concurrent desktop,
// -3 for an invalid checkpoint and -1 for other filesystem errors.
int32_t bos_device_recovery_open(const uint8_t *base, size_t n, const uint8_t *key, size_t len) {
    if (directory >= 0 || !len) return -1;
    directory = state_dir(base, n);
    if (directory < 0) return -1;
    // This hash only names the file. The decoder compares the full scope
    // inside it and refuses to read or replace a different workspace.
    uint64_t hash = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < len; ++i) hash = (hash ^ key[i]) * UINT64_C(1099511628211);
    char lock[32];
    snprintf(checkpoint, sizeof(checkpoint), "%016" PRIx64 ".json", hash);
    snprintf(temporary, sizeof(temporary), "%016" PRIx64 ".tmp", hash);
    snprintf(lock, sizeof(lock), "%016" PRIx64 ".lock", hash);
    int status = -1;
    struct stat st;
    owner = openat(directory, lock, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    if (owner < 0 || fstat(owner, &st) || !private_file(&st)) goto fail;
    if (flock(owner, LOCK_EX | LOCK_NB)) {
        if (errno == EWOULDBLOCK) status = -2;
        goto fail;
    }
    // A crash before rename can leave a partial staging file. Never read it.
    if (unlinkat(directory, temporary, 0) && errno != ENOENT) goto fail;
    source = openat(directory, checkpoint, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (source < 0 && errno == ENOENT) return 0;
    status = -3;
    if (source < 0 || fstat(source, &expected) || !private_file(&expected) ||
        expected.st_size <= 0 || expected.st_size > MAX_CHECKPOINT) goto fail;
    present = 1;
    return (int32_t)expected.st_size;
fail:
    bos_device_recovery_close();
    return status;
}

int32_t bos_device_recovery_read(uint8_t *dst, size_t n) {
    if (source < 0 || n != (size_t)expected.st_size) return 0;
    size_t off = 0;
    while (off < n) {
        ssize_t got = read(source, dst + off, n - off);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) break;
        off += (size_t)got;
    }
    struct stat st;
    if (off != n || fstat(source, &st) || !same_checkpoint(&st)) return 0;
    close(source);
    source = -1;
    return 1;
}

// Returns 1 for success, -1 if the destination changed and 0 for I/O errors.
int32_t bos_device_recovery_write(const uint8_t *data, size_t n) {
    if (owner < 0 || source >= 0 || !n || n > MAX_CHECKPOINT) return 0;
    int fd = openat(directory, temporary, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return 0;
    size_t off = 0;
    while (off < n) {
        ssize_t put = write(fd, data + off, n - off);
        if (put < 0 && errno == EINTR) continue;
        if (put <= 0) break;
        off += (size_t)put;
    }
    struct stat staged, current;
    int ok = off == n && fsync(fd) == 0 && !fstat(fd, &staged);
    if (close(fd)) ok = 0;
    // The lock coordinates desktops. Other programs may restore a backup
    // while we are open. Check just before rename, without following links.
    int conflict = 0;
    if (ok) {
        if (!fstatat(directory, checkpoint, &current, AT_SYMLINK_NOFOLLOW)) {
            conflict = !present || !same_checkpoint(&current);
        } else if (errno == ENOENT) {
            conflict = present;
        } else {
            ok = 0;
        }
    }
    if (!ok || conflict || renameat(directory, temporary, directory, checkpoint)) {
        unlinkat(directory, temporary, 0);
        return conflict ? -1 : 0;
    }
    // The name has already changed even if directory sync needs a retry.
    expected = staged;
    present = 1;
    return fsync(directory) == 0;
}
