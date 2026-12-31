// Device checkpoints are process-local. Only the UI loop uses this store.
// Keep the lock on a separate inode so it survives replacement of the JSON.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#define MAX_CHECKPOINT (16 * 1024 * 1024)
static int directory = -1, owner = -1, source = -1;
static char state_path[PATH_MAX], checkpoint[32], temporary[32], lock[32];
// The caller's buffers expire on return. Keep only the last read or saved bytes.
static uint8_t *baseline;
static size_t baseline_size;
static struct stat expected;

void bos_device_recovery_close(void) {
    if (source >= 0) close(source);
    if (owner >= 0) close(owner);
    if (directory >= 0) close(directory);
    source = owner = directory = -1;
    free(baseline);
    baseline = NULL;
    baseline_size = 0;
}

static int state_dir(int create) {
    char path[PATH_MAX];
    strcpy(path, state_path);
    int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
    int fd = open("/", flags);
    if (fd < 0) return -1;
    // Do not follow a checkout symlink or change modes on existing paths.
    char *cursor = NULL;
    for (char *p = strtok_r(path, "/", &cursor); p; p = strtok_r(NULL, "/", &cursor)) {
        if (!strcmp(p, "..") || !strcmp(p, ".")) goto fail;
        if (create && mkdirat(fd, p, 0700) && errno != EEXIST) goto fail;
        int next = openat(fd, p, flags);
        if (next < 0) goto fail;
        close(fd);
        fd = next;
    }
    struct stat st;
    if (fstat(fd, &st)) goto fail;
    if (st.st_uid != geteuid() || (st.st_mode & 0077)) {
        errno = EPERM;
        goto fail;
    }
    return fd;
fail: {
    int error = errno;
    close(fd);
    errno = error;
    return -1;
}
}

static int private_file(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_uid == geteuid() &&
        st->st_nlink == 1 && !(st->st_mode & 0077);
}

static int same_inode(const struct stat *st, const struct stat *ref) {
    return st->st_dev == ref->st_dev && st->st_ino == ref->st_ino;
}

// Open descriptors survive a move. A future desktop must still find this
// directory and coordinate through the same lock at the configured path.
static int check_store(void) {
    struct stat held, named;
    int fd = state_dir(0);
    if (fd < 0)
        return errno == ENOENT || errno == ENOTDIR || errno == ELOOP || errno == EPERM ? -1 : 0;
    int ok = !fstat(fd, &named);
    if (close(fd) || !ok || fstat(directory, &held)) return 0;
    if (!same_inode(&held, &named)) return -1;
    if (fstat(owner, &held)) return 0;
    if (fstatat(directory, lock, &named, AT_SYMLINK_NOFOLLOW))
        return errno == ENOENT ? -1 : 0;
    return private_file(&named) && same_inode(&held, &named) ? 1 : -1;
}

static int same_file(const struct stat *st, const struct stat *ref, int check_ctime) {
    // Compare ctime only during a scan. Moving the original away and back
    // between attempts changes ctime even when the file is unchanged.
    return private_file(st) && same_inode(st, ref) &&
        st->st_size == ref->st_size && st->st_mtim.tv_sec == ref->st_mtim.tv_sec &&
        st->st_mtim.tv_nsec == ref->st_mtim.tv_nsec &&
        (!check_ctime || (st->st_ctim.tv_sec == ref->st_ctim.tv_sec &&
                          st->st_ctim.tv_nsec == ref->st_ctim.tv_nsec));
}

// Returns saved bytes, 0 for a new workspace, -2 for a concurrent desktop,
// -3 for an invalid checkpoint and -1 for other filesystem errors.
int32_t bos_device_recovery_open(const uint8_t *base, size_t n, const uint8_t *key, size_t len) {
    if (directory >= 0 || !len) return -1;
    if (!n || n >= sizeof(state_path) || base[0] != '/' || memchr(base, 0, n)) return -1;
    memcpy(state_path, base, n);
    state_path[n] = 0;
    directory = state_dir(1);
    if (directory < 0) return -1;
    // This hash only names the file. The decoder compares the full scope
    // inside it and refuses to read or replace a different workspace.
    uint64_t hash = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < len; ++i) hash = (hash ^ key[i]) * UINT64_C(1099511628211);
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
    if (check_store() != 1) goto fail;
    // A crash before rename can leave a partial staging file. Never read it.
    if (unlinkat(directory, temporary, 0) && errno != ENOENT) goto fail;
    source = openat(directory, checkpoint, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (source < 0 && errno == ENOENT) return 0;
    status = -3;
    if (source < 0 || fstat(source, &expected) || !private_file(&expected) ||
        expected.st_size <= 0 || expected.st_size > MAX_CHECKPOINT) goto fail;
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
    if (off != n || fstat(source, &st) || !same_file(&st, &expected, 1)) return 0;
    baseline = malloc(n);
    if (!baseline) return 0;
    memcpy(baseline, dst, n);
    baseline_size = n;
    close(source);
    source = -1;
    return 1;
}

static int compare_contents(int fd, const struct stat *scan) {
    struct stat st;
    if (fstat(fd, &st)) return 0;
    if (!same_file(&st, scan, 1)) return -1;
    uint8_t chunk[16 * 1024];
    size_t off = 0;
    while (off < baseline_size) {
        size_t remaining = baseline_size - off;
        ssize_t got = read(fd, chunk, remaining < sizeof(chunk) ? remaining : sizeof(chunk));
        if (got < 0 && errno == EINTR) continue;
        if (got < 0) return 0;
        if (!got || memcmp(chunk, baseline + off, (size_t)got)) return -1;
        off += (size_t)got;
    }
    if (fstat(fd, &st)) return 0;
    return same_file(&st, scan, 1) ? 1 : -1;
}

// The lock coordinates desktops. When replacing an existing checkpoint,
// another program can still change it between the final check and rename.
static int publish_checkpoint(const struct stat *staged) {
    struct stat scan, current;
    if (baseline) {
        if (fstatat(directory, checkpoint, &scan, AT_SYMLINK_NOFOLLOW))
            return errno == ENOENT ? -1 : 0;
        if (!same_file(&scan, &expected, 0)) return -1;
        int fd = openat(directory, checkpoint, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        if (fd < 0) return errno == ENOENT || errno == ELOOP ? -1 : 0;
        int result = compare_contents(fd, &scan);
        if (close(fd) && result == 1) return 0;
        if (result != 1) return result;
    }
    int store = check_store();
    if (store != 1) return store;
    if (fstatat(directory, temporary, &current, AT_SYMLINK_NOFOLLOW) ||
        !same_file(&current, staged, 1)) return 0;
    if (fstatat(directory, checkpoint, &current, AT_SYMLINK_NOFOLLOW)) {
        if (errno != ENOENT) return 0;
        if (baseline) return -1;
        // A first save must never replace a file created after this check.
        if (renameat2(directory, temporary, directory, checkpoint, RENAME_NOREPLACE))
            return errno == EEXIST ? -1 : 0;
        return 1;
    }
    if (!baseline || !same_file(&current, &scan, 1)) return -1;
    return renameat(directory, temporary, directory, checkpoint) == 0;
}

// Returns 1 for success, -1 if the destination changed and 0 for I/O errors.
int32_t bos_device_recovery_write(const uint8_t *data, size_t n) {
    if (owner < 0 || source >= 0 || !n || n > MAX_CHECKPOINT) return 0;
    int store = check_store();
    if (store != 1) return store;
    int fd = openat(directory, temporary, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return 0;
    size_t off = 0;
    while (off < n) {
        ssize_t put = write(fd, data + off, n - off);
        if (put < 0 && errno == EINTR) continue;
        if (put <= 0) break;
        off += (size_t)put;
    }
    struct stat staged;
    int synced = off == n && fsync(fd) == 0;
    int known = !fstat(fd, &staged);
    int ok = synced && known && private_file(&staged) && staged.st_size == (off_t)n;
    if (close(fd)) ok = 0;
    // Reserve space before committing so allocation failure remains retryable.
    uint8_t *next = baseline;
    if (ok && n != baseline_size) next = malloc(n);
    int result = ok && next ? publish_checkpoint(&staged) : 0;
    if (result != 1) {
        if (next != baseline) free(next);
        // A new lock holder may have staged a different checkpoint.
        struct stat current;
        if (known && !fstatat(directory, temporary, &current, AT_SYMLINK_NOFOLLOW) &&
            same_file(&current, &staged, 1)) unlinkat(directory, temporary, 0);
        return result;
    }
    // The name has already changed even if directory sync needs a retry.
    if (next != baseline) free(baseline);
    baseline = next;
    baseline_size = n;
    memcpy(baseline, data, n);
    expected = staged;
    return fsync(directory) == 0;
}
