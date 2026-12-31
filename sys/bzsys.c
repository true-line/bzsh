/* C half of `bzsys.blood`: what needs C headers. Functions return 0 or a value on success, -1 with errno
 * on failure. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* A copy that closes on exec, out of the range scripts use. */
int bzsys_dup_high(int fd) {
    return fcntl(fd, F_DUPFD_CLOEXEC, 10);
}

/* Moves a new descriptor out of the range scripts use. */
static int lift(int fd) {
    if (fd < 0 || fd >= 10) return fd;
    int high = bzsys_dup_high(fd), saved = errno;
    close(fd);
    errno = saved;
    return high;
}

/* A file that has no name, holds data and is ready to read from the start. */
int bzsys_temp(const uint8_t *data, size_t len) {
    const char *dir = getenv("TMPDIR");
    char path[1024];
    int n = snprintf(path, sizeof path, "%s/zshXXXXXX", dir != NULL && *dir ? dir : "/tmp");
    if (n < 0 || (size_t)n >= sizeof path) {
        errno = ENAMETOOLONG;
        return -1;
    }
    int fd = mkstemp(path);
    if (fd < 0) return -1;
    unlink(path);
    fcntl(fd, F_SETFD, FD_CLOEXEC); /* lift only does this below 10 */
    while (len > 0) {
        ssize_t got = write(fd, data, len);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) {
            close(fd);
            return -1;
        }
        data += got;
        len -= (size_t)got;
    }
    if (lseek(fd, 0, SEEK_SET) != 0) {
        close(fd);
        return -1;
    }
    return lift(fd);
}

void bzsys_need_locale(void); /* in dirs.c */

int64_t bzsys_strerror(int code, uint8_t *buf, size_t len) {
    bzsys_need_locale();
    const char *msg = strerror(code);
    size_t n = strlen(msg);
    if (n > len) n = len;
    memcpy(buf, msg, n);
    return (int64_t)n;
}

/* How many bytes of stack this thread has left, or -1 if the system doesn't say. */
int64_t bzsys_stack_left(void) {
    static _Thread_local uintptr_t lowest;
    if (lowest == 0) {
#ifdef __APPLE__
        pthread_t self = pthread_self();
        lowest = (uintptr_t)pthread_get_stackaddr_np(self) - pthread_get_stacksize_np(self);
#else
        pthread_attr_t attr;
        void *addr = NULL;
        size_t size = 0;
        if (pthread_getattr_np(pthread_self(), &attr) != 0) return -1;
        if (pthread_attr_getstack(&attr, &addr, &size) == 0) lowest = (uintptr_t)addr;
        pthread_attr_destroy(&attr);
#endif
        if (lowest == 0) return -1;
    }
    uintptr_t here = (uintptr_t)__builtin_frame_address(0);
    return here > lowest ? (int64_t)(here - lowest) : 0;
}

/* The next two give the length, 0 if there is no answer. */
static int64_t bz_copy(char *buf, size_t len, const char *s) {
    size_t n = s ? strlen(s) : 0;
    if (n > len) n = 0;
    if (n) memcpy(buf, s, n);
    return (int64_t)n;
}

int64_t bzsys_user_name(char *buf, size_t len) {
    struct passwd *p = getpwuid(getuid());
    return bz_copy(buf, len, p ? p->pw_name : NULL);
}

int64_t bzsys_user_home(const char *name, char *buf, size_t len) {
    struct passwd *p = getpwnam(name);
    return bz_copy(buf, len, p ? p->pw_dir : NULL);
}
