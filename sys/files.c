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

/* Fills in size, mtime, uid, gid and mode. */
static int report(int rc, const struct stat *sb, int64_t *out, size_t n) {
    if (rc < 0) return -1;
    if (n < 5) {
        errno = EINVAL;
        return -1;
    }
    out[0] = (int64_t)sb->st_size;
    out[1] = (int64_t)sb->st_mtime;
    out[2] = (int64_t)sb->st_uid;
    out[3] = (int64_t)sb->st_gid;
    out[4] = (int64_t)sb->st_mode;
    return 0;
}

int bzsys_stat(const char *path, int follow, int64_t *out, size_t n) {
    struct stat sb;
    int rc = follow ? stat(path, &sb) : lstat(path, &sb);
    return report(rc, &sb, out, n);
}

int bzsys_fstat(int fd, int64_t *out, size_t n) {
    struct stat sb;
    int rc = fstat(fd, &sb);
    return report(rc, &sb, out, n);
}

int bzsys_give_owner(int fd, int64_t uid, int64_t gid, int64_t mode) {
    int a = fchown(fd, (uid_t)uid, (gid_t)gid);
    int b = fchmod(fd, (mode_t)mode & 07777);
    return a < 0 || b < 0 ? -1 : 0;
}

/* Locks the whole file for writing without waiting. */
int bzsys_try_lock(int fd) {
    struct flock l;
    memset(&l, 0, sizeof l);
    l.l_type = F_WRLCK;
    l.l_whence = SEEK_SET;
    return fcntl(fd, F_SETLK, &l) < 0 ? -1 : 0;
}

/* Reads what comes next in a regular file without moving in it. Fails with ESPIPE on anything else. */
int64_t bzsys_look_ahead(int fd, uint8_t *out, size_t n) {
    struct stat sb;
    if (fstat(fd, &sb) != 0) return -1;
    off_t at = S_ISREG(sb.st_mode) ? lseek(fd, 0, SEEK_CUR) : -1;
    if (at < 0) {
        errno = ESPIPE;
        return -1;
    }
    ssize_t got;
    do {
        got = pread(fd, out, n, at);
    } while (got < 0 && errno == EINTR);
    return got;
}

int bzsys_skip(int fd, int64_t n) { return lseek(fd, (off_t)n, SEEK_CUR) < 0 ? -1 : 0; }

int bzsys_seek(int fd, int64_t to) { return lseek(fd, (off_t)to, SEEK_SET) < 0 ? -1 : 0; }

int64_t bzsys_now(void) { return (int64_t)time(NULL); }

/* Sleeps for a random part of `ms`, so that two shells don't keep colliding. */
void bzsys_nap(int64_t ms) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    int64_t us = ms * 500 + (t.tv_nsec / 1000 + (int64_t)getpid() * 7919) % (ms * 500 + 1);
    t.tv_sec = (time_t)(us / 1000000);
    t.tv_nsec = (long)(us % 1000000) * 1000;
    nanosleep(&t, NULL);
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
