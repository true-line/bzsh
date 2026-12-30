/* What zsh/files, zsh/langinfo and zsh/mapfile need. Paths end in NUL and start at the directory `at`,
 * or at the current one if that is negative. Functions return 0 or a value, or -1 with errno. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <langinfo.h>
#include <locale.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <xlocale.h>
#endif

#if defined(O_PATH)
#define O_WALK O_PATH
#elif defined(O_SEARCH)
#define O_WALK O_SEARCH
#else
#define O_WALK O_RDONLY
#endif

static int from(int at) { return at < 0 ? AT_FDCWD : at; }

/* Opens a directory to start paths from, unless it is a symbolic link. With `strict` no part of the
 * path may be one: each is opened from the one before, so nothing can be swapped in on the way. */
int bzsys_enter_real(int at, const char *path, int strict) {
    const int how = O_WALK | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
    int fd;
    if (!strict) {
        fd = openat(from(at), path, how);
        if (fd < 0 && errno == ELOOP) errno = ENOTDIR;
        return fd;
    }
    fd = openat(from(at), *path == '/' ? "/" : ".", how);
    char part[1024];
    while (fd >= 0) {
        while (*path == '/') path++;
        if (!*path) break;
        size_t n = strcspn(path, "/");
        int next = -1;
        if (n >= sizeof part) {
            errno = ENAMETOOLONG;
        } else {
            memcpy(part, path, n);
            part[n] = 0;
            next = openat(fd, part, how);
            if (next < 0 && errno == ELOOP) errno = ENOTDIR;
        }
        int e = errno;
        close(fd);
        errno = e;
        fd = next;
        path += n;
    }
    return fd;
}

int bzsys_remove_at(int at, const char *path, int dir) {
    return unlinkat(from(at), path, dir ? AT_REMOVEDIR : 0);
}

int bzsys_chmod_at(int at, const char *path, int64_t mode, int follow) {
    return fchmodat(from(at), path, (mode_t)mode, follow ? 0 : AT_SYMLINK_NOFOLLOW);
}

/* An id of -1 stays as it is. */
int bzsys_chown_at(int at, const char *path, int64_t uid, int64_t gid, int follow) {
    return fchownat(from(at), path, (uid_t)uid, (gid_t)gid, follow ? 0 : AT_SYMLINK_NOFOLLOW);
}

int bzsys_may_write_at(int at, const char *path) { return faccessat(from(at), path, W_OK, 0); }

/* Exactly this mode, whatever the umask is. */
int bzsys_make_dir(const char *path, int64_t mode) {
    mode_t old = umask(0);
    int r = mkdir(path, (mode_t)mode), e = errno;
    umask(old);
    errno = e;
    return r;
}

/* 0 renames, 1 makes a hard link and 2 a symbolic one. */
int bzsys_link_or_move(int what, const char *old, const char *to) {
    return what == 0 ? rename(old, to) : what == 1 ? link(old, to) : symlink(old, to);
}

void bzsys_sync(void) { sync(); }

/* The main group of a user, or -1. */
int64_t bzsys_main_group(int64_t uid) {
    const struct passwd *p = getpwuid((uid_t)uid);
    return p ? (int64_t)p->pw_gid : -1;
}

/* ---- regular files as a whole ---- */

/* A descriptor and the size, but only for a regular file. FIFOs and terminals don't hold it up. */
int bzsys_open_regular(const char *path, int write, int64_t *size, size_t n) {
    struct stat st;
    if (n < 1) {
        errno = EINVAL;
        return -1;
    }
    int fd = open(path, (write ? O_RDWR | O_CREAT : O_RDONLY) | O_NOCTTY | O_NONBLOCK | O_CLOEXEC, 0666);
    if (fd < 0) return -1;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
        close(fd);
        errno = EINVAL;
        return -1;
    }
    size[0] = (int64_t)st.st_size;
    return fd;
}

int bzsys_cut_file(int fd, int64_t size) { return ftruncate(fd, (off_t)size); }

/* ---- langinfo ---- */

static const struct {
    const char *name;
    nl_item item;
} facts[] = {
#define FACT(x) {#x, x}
    FACT(CODESET), FACT(D_T_FMT), FACT(D_FMT), FACT(T_FMT), FACT(RADIXCHAR), FACT(THOUSEP),
    FACT(YESEXPR), FACT(NOEXPR), FACT(CRNCYSTR), FACT(ABDAY_1), FACT(ABDAY_2), FACT(ABDAY_3),
    FACT(ABDAY_4), FACT(ABDAY_5), FACT(ABDAY_6), FACT(ABDAY_7), FACT(DAY_1), FACT(DAY_2), FACT(DAY_3),
    FACT(DAY_4), FACT(DAY_5), FACT(DAY_6), FACT(DAY_7), FACT(ABMON_1), FACT(ABMON_2), FACT(ABMON_3),
    FACT(ABMON_4), FACT(ABMON_5), FACT(ABMON_6), FACT(ABMON_7), FACT(ABMON_8), FACT(ABMON_9),
    FACT(ABMON_10), FACT(ABMON_11), FACT(ABMON_12), FACT(MON_1), FACT(MON_2), FACT(MON_3), FACT(MON_4),
    FACT(MON_5), FACT(MON_6), FACT(MON_7), FACT(MON_8), FACT(MON_9), FACT(MON_10), FACT(MON_11),
    FACT(MON_12), FACT(T_FMT_AMPM), FACT(AM_STR), FACT(PM_STR), FACT(ERA), FACT(ERA_D_FMT),
    FACT(ERA_D_T_FMT), FACT(ERA_T_FMT), FACT(ALT_DIGITS),
#undef FACT
};

/* Item `which` as `name=value`, or -1 past the last one. `names` has the locales for LC_CTYPE,
 * LC_NUMERIC, LC_TIME, LC_MONETARY and LC_MESSAGES, each with its NUL. */
int64_t bzsys_language_fact(int which, const char *names, char *out, size_t n) {
    static const int masks[] = {LC_CTYPE_MASK, LC_NUMERIC_MASK, LC_TIME_MASK, LC_MONETARY_MASK, LC_MESSAGES_MASK};
    if (which < 0 || (size_t)which >= sizeof facts / sizeof *facts) {
        errno = EINVAL;
        return -1;
    }
    locale_t all = newlocale(LC_ALL_MASK, "C", (locale_t)0);
    if (!all) return -1;
    for (size_t i = 0; i < sizeof masks / sizeof *masks; ++i) {
        /* What the system lacks stays "C". */
        locale_t next = newlocale(masks[i], names, all);
        if (next) all = next;
        names += strlen(names) + 1;
    }
    int len = snprintf(out, n, "%s=%s", facts[which].name, nl_langinfo_l(facts[which].item, all));
    freelocale(all);
    if (len < 0 || (size_t)len >= n) {
        errno = ENAMETOOLONG;
        return -1;
    }
    return len;
}
