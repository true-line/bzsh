/* C half of `files.blood`. Functions return 0 or a value on success, -1 with errno on failure. Paths
 * end in NUL. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* `how` is `bzsys.PrivateOpen`; keep the two in the same order. */
int bzsys_private_open(const char *path, int how) {
    static const int flags[] = {
        O_RDONLY, O_RDWR, O_WRONLY | O_CREAT | O_APPEND, O_WRONLY | O_CREAT | O_TRUNC,
        O_WRONLY | O_CREAT | O_EXCL,
    };
    if (how < 0 || how >= (int)(sizeof flags / sizeof flags[0])) {
        errno = EINVAL;
        return -1;
    }
    if (how != 2 && how != 3) return open(path, flags[how] | O_NOCTTY | O_CLOEXEC, 0600);
    /* Another user who put the file there first could read what is written. Root's are fine, such as
     * /dev/null, and root itself often runs with the settings of someone else. */
    struct stat st;
    int fd = open(path, (flags[how] & ~O_TRUNC) | O_NOCTTY | O_CLOEXEC | O_NONBLOCK, 0600), saved;
    if (fd < 0) return -1;
    if (fstat(fd, &st) != 0) goto fail;
    if (st.st_uid != 0 && st.st_uid != geteuid() && geteuid() != 0) {
        errno = EPERM;
        goto fail;
    }
    if (how == 3 && S_ISREG(st.st_mode) && ftruncate(fd, 0) != 0) goto fail;
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
    return fd;
fail:
    saved = errno;
    close(fd);
    errno = saved;
    return -1;
}

/* Locks the whole file for writing without waiting. */
int bzsys_try_lock(int fd) {
    struct flock l;
    memset(&l, 0, sizeof l);
    l.l_type = F_WRLCK;
    l.l_whence = SEEK_SET;
    return fcntl(fd, F_SETLK, &l) < 0 ? -1 : 0;
}

static int64_t give(const char *s, char *out, size_t n) {
    size_t len = strlen(s);
    if (len > n) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(out, s, len);
    return (int64_t)len;
}

int64_t bzsys_cwd(char *out, size_t n) {
    char *s = getcwd(NULL, 0);
    if (!s) return -1;
    int64_t len = give(s, out, n);
    free(s);
    return len;
}

int64_t bzsys_real_path(const char *path, char *out, size_t n) {
    char *s = realpath(path, NULL);
    if (!s) return -1;
    int64_t len = give(s, out, n);
    free(s);
    return len;
}
