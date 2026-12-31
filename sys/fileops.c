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
#include <sys/clonefile.h>
#include <xlocale.h>
#endif

/* The main group of a user, or -1. */
int64_t bzsys_main_group(int64_t uid) {
    const struct passwd *p = getpwuid((uid_t)uid);
    return p ? (int64_t)p->pw_gid : -1;
}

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

/* The flags of a file that its clone would have too, except those that change nothing for its users. */
int64_t bzsys_special_flags(const char *path, int follow) {
#ifdef __APPLE__
    struct stat st;
    if (follow ? stat(path, &st) : lstat(path, &st)) return -1;
    return st.st_flags & ~(uint32_t)(UF_COMPRESSED | UF_TRACKED);
#else
    (void)path, (void)follow;
    return 0;
#endif
}

/* Makes `to` a clone of the regular file `old`, with this mode and time of last change. */
int bzsys_share_file(const char *old, const char *to, uint32_t mode, int64_t at, int64_t at_ns) {
#ifdef __APPLE__
    int64_t flags = bzsys_special_flags(old, 0);
    if (flags) {
        if (flags > 0) errno = EPERM;
        return -1;
    }
    if (clonefile(old, to, CLONE_NOFOLLOW | CLONE_NOOWNERCOPY)) return -1;
    struct timespec times[2] = {{0, UTIME_NOW}, {(time_t)at, (long)at_ns}};
    if (chmod(to, (mode_t)mode) || utimensat(AT_FDCWD, to, times, AT_SYMLINK_NOFOLLOW)) {
        int code = errno;
        unlink(to);
        errno = code;
        return -1;
    }
    return 0;
#else
    (void)old, (void)to, (void)mode, (void)at, (void)at_ns;
    errno = ENOTSUP;
    return -1;
#endif
}
