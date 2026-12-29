// The relay fixture ignores SIGTERM to exercise the bounded stop path.
#define _DEFAULT_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int32_t bos_host_start(const uint8_t *, size_t);
int32_t bos_host_fd(void);
int32_t bos_host_send(const uint8_t *, size_t);
uint64_t bos_host_next(void);
void bos_host_stop(void);

int main(void) {
    static const uint8_t oversized[8u << 20];
    for (int attempt = 0; attempt < 2; ++attempt) {
        assert(bos_host_start((const uint8_t *)"/fixture", 8));
        uint64_t size = 0;
        for (int i = 0; i < 2000 && !size; ++i) {
            usleep(1000);
            size = bos_host_next();
        }
        assert(size == 5 && bos_host_fd() >= 0);
        assert(!bos_host_send(oversized, sizeof oversized));
        struct timespec begin, end;
        clock_gettime(CLOCK_MONOTONIC, &begin);
        bos_host_stop();
        clock_gettime(CLOCK_MONOTONIC, &end);
        double ms = (end.tv_sec - begin.tv_sec) * 1e3 + (end.tv_nsec - begin.tv_nsec) * 1e-6;
        assert(ms < 1000 && bos_host_fd() == -1);
        assert(waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
    }
}
