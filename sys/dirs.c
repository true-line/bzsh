/* C half of bzsys/dirs.blood: directories, file status, users and sorting order. Paths are relative
 * to the directory `at`, or to the current one when that is negative. Functions return 0 or a value
 * on success, -1 with errno on failure. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <locale.h>
#include <pwd.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <iconv.h>
#endif

static int base_fd(int at) {
    return at < 0 ? AT_FDCWD : at;
}

/* ---- directories ---- */

/* Makes `path` the current directory if no part of it is a symbolic link. Each part is opened from
 * the one before, so nothing can be swapped in on the way, and we only move once all of it is fine. */
int bzsys_chdir_strict(const char *path) {
#if defined(O_PATH)
    const int how = O_PATH | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
#elif defined(O_SEARCH)
    const int how = O_SEARCH | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
#else
    const int how = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
#endif
    int at = open(*path == '/' ? "/" : ".", how);
    char part[1024];
    while (at >= 0) {
        while (*path == '/') path++;
        if (!*path) break;
        size_t n = strcspn(path, "/");
        int next = -1;
        if (n >= sizeof part) {
            errno = ENAMETOOLONG;
        } else {
            memcpy(part, path, n);
            part[n] = 0;
            next = openat(at, part, how);
            if (next < 0 && errno == ELOOP) errno = ENOTDIR;
        }
        int e = errno;
        close(at);
        errno = e;
        at = next;
        path += n;
    }
    if (at < 0) return -1;
    int r = fchdir(at), e = errno;
    close(at);
    errno = e;
    return r;
}

struct bz_dir {
    DIR *dir;
#ifdef __APPLE__
    iconv_t to_composed;
#endif
};

int64_t bzsys_dir_open(int at, const char *path) {
    int fd = openat(base_fd(at), path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return -1;
    struct bz_dir *d = malloc(sizeof *d);
    DIR *dir = d == NULL ? NULL : fdopendir(fd);
    if (dir == NULL) {
        int saved = errno;
        free(d);
        close(fd);
        errno = saved;
        return -1;
    }
    d->dir = dir;
#ifdef __APPLE__
    d->to_composed = (iconv_t)-1;
#endif
    return (int64_t)(intptr_t)d;
}

/* The letter `Kind` in dirs.blood knows a file type by. */
static uint8_t kind_of(const struct dirent *e) {
    switch (e->d_type) {
    case DT_REG: return 'f';
    case DT_DIR: return 'd';
    case DT_LNK: return 'l';
    case DT_FIFO: return 'p';
    case DT_SOCK: return 's';
    case DT_CHR: return 'c';
    case DT_BLK: return 'b';
    default: return '?';
    }
}

/* Copies a name to `out`, which has room for it and a NUL. macOS may store accents as separate
 * characters, and zsh joins them again so that they match what people type. */
static size_t copy_name(struct bz_dir *d, const char *name, char *out) {
    size_t len = strlen(name);
#ifdef __APPLE__
    size_t i = 0;
    while (i < len && (unsigned char)name[i] < 128) ++i;
    if (i < len && d->to_composed == (iconv_t)-1) d->to_composed = iconv_open("UTF-8", "UTF-8-MAC");
    if (i < len && d->to_composed != (iconv_t)-1) {
        char *in = (char *)(uintptr_t)name, *to = out;
        size_t in_left = len, out_left = len;
        iconv(d->to_composed, NULL, NULL, NULL, NULL);
        if (iconv(d->to_composed, &in, &in_left, &to, &out_left) != (size_t)-1 && in_left == 0) {
            *to = 0;
            return (size_t)(to - out);
        }
    }
#else
    (void)d;
#endif
    memcpy(out, name, len + 1);
    return len;
}

/* Fills `buf` with entries, each a kind letter, the name and a NUL, leaving out `.` and `..`.
 * Returns the bytes used, 0 at the end. */
int64_t bzsys_dir_read(int64_t handle, uint8_t *buf, size_t len) {
    struct bz_dir *d = (struct bz_dir *)(intptr_t)handle;
    const size_t most = sizeof((struct dirent *)0)->d_name + 2;
    size_t used = 0;
    if (len < most) {
        errno = EINVAL;
        return -1;
    }
    while (len - used >= most) {
        errno = 0;
        struct dirent *e = readdir(d->dir);
        if (e == NULL) {
            if (errno != 0 && used == 0) return -1;
            break;
        }
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0) continue;
        buf[used] = kind_of(e);
        used += copy_name(d, e->d_name, (char *)buf + used + 1) + 2;
    }
    return (int64_t)used;
}

int bzsys_dir_close(int64_t handle) {
    struct bz_dir *d = (struct bz_dir *)(intptr_t)handle;
    int rc = closedir(d->dir);
#ifdef __APPLE__
    if (d->to_composed != (iconv_t)-1) iconv_close(d->to_composed);
#endif
    free(d);
    return rc;
}

/* A descriptor to use as `at`. It needs permission to search the directory, not to read it. */
int bzsys_dir_enter(int at, const char *path) {
#if defined(O_PATH)
    int how = O_PATH;
#elif defined(O_SEARCH)
    int how = O_SEARCH;
#else
    int how = O_RDONLY;
#endif
    return openat(base_fd(at), path, how | O_DIRECTORY | O_CLOEXEC);
}

/* ---- file status ---- */

/* Laid out as `Status` in dirs.blood. */
struct bz_status {
    int64_t dev, ino, mode, links, uid, gid, size;
    int64_t atime, atime_ns, mtime, mtime_ns, ctime, ctime_ns;
};

int bzsys_status(int at, const char *path, int follow, struct bz_status *out) {
    struct stat st;
    if (fstatat(base_fd(at), path, &st, follow ? 0 : AT_SYMLINK_NOFOLLOW) != 0) return -1;
    out->dev = (int64_t)st.st_dev;
    out->ino = (int64_t)st.st_ino;
    out->mode = (int64_t)st.st_mode;
    out->links = (int64_t)st.st_nlink;
    out->uid = (int64_t)st.st_uid;
    out->gid = (int64_t)st.st_gid;
    out->size = (int64_t)st.st_size;
#ifdef __APPLE__
    const struct timespec a = st.st_atimespec, m = st.st_mtimespec, c = st.st_ctimespec;
#else
    const struct timespec a = st.st_atim, m = st.st_mtim, c = st.st_ctim;
#endif
    out->atime = (int64_t)a.tv_sec;
    out->atime_ns = (int64_t)a.tv_nsec;
    out->mtime = (int64_t)m.tv_sec;
    out->mtime_ns = (int64_t)m.tv_nsec;
    out->ctime = (int64_t)c.tv_sec;
    out->ctime_ns = (int64_t)c.tv_nsec;
    return 0;
}

int64_t bzsys_clock(void) {
    return (int64_t)time(NULL);
}

/* ---- users ---- */

/* The id of a user, or of a group; -1 if there is none. */
int64_t bzsys_id_of(const char *name, int group) {
    if (group) {
        const struct group *g = getgrnam(name);
        return g == NULL ? -1 : (int64_t)g->gr_gid;
    }
    const struct passwd *p = getpwnam(name);
    return p == NULL ? -1 : (int64_t)p->pw_uid;
}

int64_t bzsys_own_id(int group) {
    return group ? (int64_t)getegid() : (int64_t)geteuid();
}

/* ---- sorting ---- */

/* `setlocale` reads several files, which most scripts have no use for, so it waits for the first
 * function that depends on the locale. */
static int locale_due;

void bzsys_need_locale(void) {
    if (!locale_due) return;
    locale_due = 0;
    setlocale(LC_ALL, "");
}

int bzsys_collate(const char *a, const char *b) {
    bzsys_need_locale();
    int c = strcoll(a, b);
    return (c > 0) - (c < 0);
}

/* Whether `bzsys_collate` only compares bytes, so there is no need to call it. */
int bzsys_collates_bytes(void) {
    bzsys_need_locale();
    const char *name = setlocale(LC_COLLATE, NULL);
    return name == NULL || strcmp(name, "C") == 0 || strcmp(name, "POSIX") == 0;
}

/* Takes the locale from the environment, as a shell does when it starts. */
int bzsys_use_locale(void) {
    locale_due = 1;
    return 0;
}

/* Changes how strings sort and what counts as a letter. A name the system doesn't know changes nothing. */
int bzsys_set_locale(const char *sorting, const char *letters) {
    bzsys_need_locale(); /* so that it can't undo this later */
    const char *a = setlocale(LC_COLLATE, sorting);
    const char *b = setlocale(LC_CTYPE, letters);
    return a == NULL || b == NULL ? -1 : 0;
}
