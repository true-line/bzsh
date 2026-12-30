/* C half of `modules.blood`: what zsh's loadable modules need from the system. Functions return 0 or
 * a value on success, -1 with errno on failure. Paths and names end in NUL. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <locale.h>
#include <math.h>
#include <poll.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>
#include <utmpx.h>

#ifdef __APPLE__
#define NSEC(sb, which) ((sb).st_##which##timespec.tv_nsec)
#else
#define NSEC(sb, which) ((sb).st_##which##tim.tv_nsec)
#endif

static int invalid(void) {
    errno = EINVAL;
    return -1;
}

/* Copies `s` without its NUL and gives its length. */
static int64_t give(const char *s, char *out, size_t n) {
    size_t len = strlen(s);
    if (len > n) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(out, s, len);
    return (int64_t)len;
}

/* ---- time ---- */

/* The C library takes the time zone from the environment. */
int bzsys_set_zone(const char *zone, int set) {
    int rc = set ? setenv("TZ", zone, 1) : unsetenv("TZ");
    tzset();
    return rc;
}

void bzsys_need_locale(void); /* in dirs.c */

int bzsys_set_time_locale(const char *name) {
    bzsys_need_locale();
    if (!setlocale(LC_TIME, name)) return invalid();
    return 0;
}

static struct tm *split(int64_t seconds, int gmt, struct tm *tm) {
    time_t t = (time_t)seconds;
    return gmt ? gmtime_r(&t, tm) : localtime_r(&t, tm);
}

/* The fields of `bzsys.local_now`, for any time. */
int bzsys_time_fields(int64_t seconds, int gmt, int64_t *out, size_t n) {
    struct tm tm;
    if (n < 9) return invalid();
    if (!split(seconds, gmt, &tm)) return -1;
    out[0] = seconds;
    out[1] = 0;
    out[2] = (int64_t)tm.tm_year + 1900;
    out[3] = tm.tm_mon;
    out[4] = tm.tm_mday;
    out[5] = tm.tm_hour;
    out[6] = tm.tm_min;
    out[7] = tm.tm_sec;
    out[8] = tm.tm_wday;
    return 0;
}

int64_t bzsys_time_text_in(int64_t seconds, int gmt, const char *format, char *buf, size_t len) {
    struct tm tm;
    if (len == 0 || !split(seconds, gmt, &tm)) return 0;
    bzsys_need_locale();
    return (int64_t)strftime(buf, len, format, &tm);
}

/* `out` gets the seconds and how much of `text` was used. */
int bzsys_parse_time(const char *text, const char *format, int64_t *out, size_t n) {
    struct tm tm;
    if (n < 2) return invalid();
    bzsys_need_locale();
    memset(&tm, 0, sizeof tm);
    tm.tm_isdst = -1;
    tm.tm_mday = 1;
    const char *end = strptime(text, format, &tm);
    if (!end) return invalid();
    out[0] = (int64_t)mktime(&tm);
    out[1] = (int64_t)(end - text);
    return 0;
}

/* Seconds and nanoseconds; `steady` never goes back. */
int bzsys_time_now(int steady, int64_t *out, size_t n) {
    struct timespec t;
    if (n < 2) return invalid();
    if (clock_gettime(steady ? CLOCK_MONOTONIC : CLOCK_REALTIME, &t) != 0) return -1;
    out[0] = (int64_t)t.tv_sec;
    out[1] = (int64_t)t.tv_nsec;
    return 0;
}

int bzsys_sleep_us(int64_t us) {
    struct timespec t = {.tv_sec = (time_t)(us / 1000000), .tv_nsec = (long)(us % 1000000) * 1000};
    return nanosleep(&t, NULL);
}

/* ---- files ---- */

/* See `FullStatus` in modules.blood for the order. A `path` that is empty means `fd`. */
int bzsys_stat_full(const char *path, int fd, int follow, uint64_t *out, size_t n) {
    struct stat sb;
    if (n < 16) return invalid();
    int rc = fd >= 0 ? fstat(fd, &sb) : follow ? stat(path, &sb) : lstat(path, &sb);
    if (rc != 0) return -1;
    out[0] = (uint64_t)sb.st_dev;
    out[1] = (uint64_t)sb.st_ino;
    out[2] = (uint64_t)sb.st_mode;
    out[3] = (uint64_t)sb.st_nlink;
    out[4] = (uint64_t)sb.st_uid;
    out[5] = (uint64_t)sb.st_gid;
    out[6] = (uint64_t)sb.st_rdev;
    out[7] = (uint64_t)sb.st_size;
    out[8] = (uint64_t)sb.st_atime;
    out[9] = (uint64_t)NSEC(sb, a);
    out[10] = (uint64_t)sb.st_mtime;
    out[11] = (uint64_t)NSEC(sb, m);
    out[12] = (uint64_t)sb.st_ctime;
    out[13] = (uint64_t)NSEC(sb, c);
    out[14] = (uint64_t)sb.st_blksize;
    out[15] = (uint64_t)sb.st_blocks;
    return 0;
}

int64_t bzsys_read_link(const char *path, char *out, size_t n) { return (int64_t)readlink(path, out, n); }

/* Fails with ENOENT when nobody has the number. */
int64_t bzsys_id_name(uint32_t id, int group, char *out, size_t n) {
    const char *name = NULL;
    if (group) {
        struct group *g = getgrgid((gid_t)id);
        if (g) name = g->gr_name;
    } else {
        struct passwd *p = getpwuid((uid_t)id);
        if (p) name = p->pw_name;
    }
    if (!name) {
        errno = ENOENT;
        return -1;
    }
    return give(name, out, n);
}

/* The groups of this process, the effective one first if the system leaves it out. */
int64_t bzsys_groups(uint32_t *out, size_t n) {
    gid_t own = getegid();
    int count = getgroups(0, NULL);
    if (count < 0) return -1;
    gid_t *list = malloc(((size_t)count + 1) * sizeof *list);
    if (!list) return -1;
    count = getgroups(count, list);
    size_t at = 0;
    int found = 0;
    for (int i = 0; i < count; i++) if (list[i] == own) found = 1;
    if (!found && at < n) out[at++] = (uint32_t)own;
    for (int i = 0; i < count && at < n; i++) out[at++] = (uint32_t)list[i];
    free(list);
    return (int64_t)at;
}

/* Steps through the users: `name:directory`, or -1 with errno 0 after the last. */
void bzsys_users_start(void) { setpwent(); }
void bzsys_users_end(void) { endpwent(); }
int64_t bzsys_users_next(char *out, size_t n) {
    errno = 0;
    struct passwd *p = getpwent();
    if (!p || !p->pw_name || !p->pw_dir) return -1;
    size_t a = strlen(p->pw_name);
    size_t b = strlen(p->pw_dir);
    if (a + b + 1 > n) return 0;
    memcpy(out, p->pw_name, a);
    out[a] = ':';
    memcpy(out + a + 1, p->pw_dir, b);
    return (int64_t)(a + b + 1);
}

/* Who logged in on this terminal, or 0 for no answer. Unlike `getpwuid`, this doesn't ask a server on
 * macOS, which takes over a millisecond. */
int64_t bzsys_login_name(char *out, size_t n) {
    const char *name = getlogin();
    size_t len = name ? strlen(name) : 0;
    if (len > n) return 0;
    if (len) memcpy(out, name, len);
    return (int64_t)len;
}

int bzsys_ppid(void) { return (int)getppid(); }

/* ---- descriptors ---- */

/* The bits of `bzsys.sys_open`, or -1 if this system lacks one. */
int bzsys_sys_open(const char *path, int bits, int mode) {
    static const int flags[] = {
        O_WRONLY, O_RDWR, O_APPEND, O_CLOEXEC, O_NOFOLLOW, O_SYNC,
#ifdef O_NOATIME
        O_NOATIME,
#else
        -1,
#endif
        O_NONBLOCK, O_EXCL, O_CREAT, O_TRUNC,
    };
    int how = O_NOCTTY;
    for (size_t i = 0; i < sizeof flags / sizeof flags[0]; i++) {
        if (!(bits & (1 << i))) continue;
        if (flags[i] == -1) return invalid();
        how |= flags[i];
    }
    return open(path, how, (mode_t)mode);
}

/* `whence` is 0 for the start, 1 for the current place and 2 for the end. */
int64_t bzsys_seek_to(int fd, int64_t to, int whence) {
    static const int from[] = {SEEK_SET, SEEK_CUR, SEEK_END};
    if (whence < 0 || whence > 2) return invalid();
    return (int64_t)lseek(fd, (off_t)to, from[whence]);
}

int bzsys_close_on_exec(int fd, int on) {
    int flags = fcntl(fd, F_GETFD, 0);
    if (flags < 0) return -1;
    return fcntl(fd, F_SETFD, on ? flags | FD_CLOEXEC : flags & ~FD_CLOEXEC) < 0 ? -1 : 0;
}

/* Locks the whole file. */
int bzsys_lock_file(int fd, int shared, int wait) {
    struct flock l;
    memset(&l, 0, sizeof l);
    l.l_type = shared ? F_RDLCK : F_WRLCK;
    l.l_whence = SEEK_SET;
    return fcntl(fd, wait ? F_SETLKW : F_SETLK, &l) < 0 ? -1 : 0;
}

/* ---- error names ---- */

#define N(name) {#name, name},
static const struct { const char *name; int code; } error_names[] = {
#ifdef __APPLE__
    N(EPERM) N(ENOENT) N(ESRCH) N(EINTR) N(EIO) N(ENXIO) N(E2BIG) N(ENOEXEC) N(EBADF) N(ECHILD) N(EDEADLK)
    N(ENOMEM) N(EACCES) N(EFAULT) N(ENOTBLK) N(EBUSY) N(EEXIST) N(EXDEV) N(ENODEV) N(ENOTDIR) N(EISDIR)
    N(EINVAL) N(ENFILE) N(EMFILE) N(ENOTTY) N(ETXTBSY) N(EFBIG) N(ENOSPC) N(ESPIPE) N(EROFS) N(EMLINK)
    N(EPIPE) N(EDOM) N(ERANGE) N(EAGAIN) N(EINPROGRESS) N(EALREADY) N(ENOTSOCK) N(EDESTADDRREQ) N(EMSGSIZE)
    N(EPROTOTYPE) N(ENOPROTOOPT) N(EPROTONOSUPPORT) N(ESOCKTNOSUPPORT) N(ENOTSUP) N(EPFNOSUPPORT)
    N(EAFNOSUPPORT) N(EADDRINUSE) N(EADDRNOTAVAIL) N(ENETDOWN) N(ENETUNREACH) N(ENETRESET) N(ECONNABORTED)
    N(ECONNRESET) N(ENOBUFS) N(EISCONN) N(ENOTCONN) N(ESHUTDOWN) N(ETOOMANYREFS) N(ETIMEDOUT)
    N(ECONNREFUSED) N(ELOOP) N(ENAMETOOLONG) N(EHOSTDOWN) N(EHOSTUNREACH) N(ENOTEMPTY) N(EPROCLIM) N(EUSERS)
    N(EDQUOT) N(ESTALE) N(EREMOTE) N(EBADRPC) N(ERPCMISMATCH) N(EPROGUNAVAIL) N(EPROGMISMATCH)
    N(EPROCUNAVAIL) N(ENOLCK) N(ENOSYS) N(EFTYPE) N(EAUTH) N(ENEEDAUTH) N(EPWROFF) N(EDEVERR) N(EOVERFLOW)
    N(EBADEXEC) N(EBADARCH) N(ESHLIBVERS) N(EBADMACHO) N(ECANCELED) N(EIDRM) N(ENOMSG) N(EILSEQ) N(ENOATTR)
    N(EBADMSG) N(EMULTIHOP) N(ENODATA) N(ENOLINK) N(ENOSR) N(ENOSTR) N(EPROTO) N(ETIME) N(EOPNOTSUPP)
    N(ENOPOLICY) N(ENOTRECOVERABLE) N(EOWNERDEAD) N(EQFULL)
#ifdef ENOTCAPABLE
    N(ENOTCAPABLE)
#endif
#else
    N(EPERM) N(ENOENT) N(ESRCH) N(EINTR) N(EIO) N(ENXIO) N(E2BIG) N(ENOEXEC) N(EBADF) N(ECHILD) N(EAGAIN)
    N(ENOMEM) N(EACCES) N(EFAULT) N(ENOTBLK) N(EBUSY) N(EEXIST) N(EXDEV) N(ENODEV) N(ENOTDIR) N(EISDIR)
    N(EINVAL) N(ENFILE) N(EMFILE) N(ENOTTY) N(ETXTBSY) N(EFBIG) N(ENOSPC) N(ESPIPE) N(EROFS) N(EMLINK)
    N(EPIPE) N(EDOM) N(ERANGE) N(EDEADLK) N(ENAMETOOLONG) N(ENOLCK) N(ENOSYS) N(ENOTEMPTY) N(ELOOP)
    N(ENOMSG) N(EIDRM) N(ECHRNG) N(EL2NSYNC) N(EL3HLT) N(EL3RST) N(ELNRNG) N(EUNATCH) N(ENOCSI) N(EL2HLT)
    N(EBADE) N(EBADR) N(EXFULL) N(ENOANO) N(EBADRQC) N(EBADSLT) N(EBFONT) N(ENOSTR) N(ENODATA) N(ETIME)
    N(ENOSR) N(ENONET) N(ENOPKG) N(EREMOTE) N(ENOLINK) N(EADV) N(ESRMNT) N(ECOMM) N(EPROTO) N(EMULTIHOP)
    N(EDOTDOT) N(EBADMSG) N(EOVERFLOW) N(ENOTUNIQ) N(EBADFD) N(EREMCHG) N(ELIBACC) N(ELIBBAD) N(ELIBSCN)
    N(ELIBMAX) N(ELIBEXEC) N(EILSEQ) N(ERESTART) N(ESTRPIPE) N(EUSERS) N(ENOTSOCK) N(EDESTADDRREQ)
    N(EMSGSIZE) N(EPROTOTYPE) N(ENOPROTOOPT) N(EPROTONOSUPPORT) N(ESOCKTNOSUPPORT) N(EOPNOTSUPP)
    N(EPFNOSUPPORT) N(EAFNOSUPPORT) N(EADDRINUSE) N(EADDRNOTAVAIL) N(ENETDOWN) N(ENETUNREACH) N(ENETRESET)
    N(ECONNABORTED) N(ECONNRESET) N(ENOBUFS) N(EISCONN) N(ENOTCONN) N(ESHUTDOWN) N(ETOOMANYREFS)
    N(ETIMEDOUT) N(ECONNREFUSED) N(EHOSTDOWN) N(EHOSTUNREACH) N(EALREADY) N(EINPROGRESS) N(ESTALE)
    N(EUCLEAN) N(ENOTNAM) N(ENAVAIL) N(EISNAM) N(EREMOTEIO) N(EDQUOT) N(ENOMEDIUM) N(EMEDIUMTYPE)
    N(ECANCELED) N(ENOKEY) N(EKEYEXPIRED) N(EKEYREVOKED) N(EKEYREJECTED) N(EOWNERDEAD) N(ENOTRECOVERABLE)
    N(ERFKILL) N(EHWPOISON)
#endif
};
#undef N

int64_t bzsys_error_name(int code, char *out, size_t n) {
    for (size_t i = 0; i < sizeof error_names / sizeof error_names[0]; i++)
        if (error_names[i].code == code) return give(error_names[i].name, out, n);
    errno = ENOENT;
    return -1;
}

int bzsys_error_count(void) {
    int most = 0;
    for (size_t i = 0; i < sizeof error_names / sizeof error_names[0]; i++)
        if (error_names[i].code > most) most = error_names[i].code;
    return most;
}

/* ---- arithmetic ---- */

/* `which` counts through `FUNCTIONS` in shell/mathfunc.blood. */
double bzsys_math(int which, double a, double b, int64_t wide) {
    int n = (int)wide;
    switch (which) {
    case 1: return acos(a);
    case 2: return acosh(a);
    case 3: return asin(a);
    case 4: return asinh(a);
    case 5: return atan(a);
    case 6: return atanh(a);
    case 7: return cbrt(a);
    case 8: return ceil(a);
    case 9: return copysign(a, b);
    case 10: return cos(a);
    case 11: return cosh(a);
    case 12: return erf(a);
    case 13: return erfc(a);
    case 14: return exp(a);
    case 15: return expm1(a);
    case 16: return fabs(a);
    case 17: return a;
    case 18: return floor(a);
    case 19: return fmod(a, b);
    case 20: return tgamma(a);
    case 21: return hypot(a, b);
    case 24: return j0(a);
    case 25: return j1(a);
    case 26: return jn(n, b);
    case 27: return ldexp(a, n);
    case 28: return lgamma(a);
    case 29: return log(a);
    case 30: return log10(a);
    case 31: return log1p(a);
    case 32: return log2(a);
    case 33: return logb(a);
    case 34: return nextafter(a, b);
    case 36: return rint(a);
    case 37: return scalbn(a, n);
    case 39: return sin(a);
    case 40: return sinh(a);
    case 41: return sqrt(a);
    case 42: return tan(a);
    case 43: return tanh(a);
    case 44: return y0(a);
    case 45: return y1(a);
    case 46: return yn(n, b);
    case 47: return atan2(a, b);
    }
    return 0;
}

int64_t bzsys_ilogb(double a) { return ilogb(a); }
int64_t bzsys_signgam(void) { return signgam; }

/* `seed` is three 16-bit numbers and steps on. */
double bzsys_rand48(int64_t *seed, size_t n) {
    unsigned short s[3];
    if (n < 3) return 0;
    for (int i = 0; i < 3; i++) s[i] = (unsigned short)seed[i];
    double r = erand48(s);
    for (int i = 0; i < 3; i++) seed[i] = s[i];
    return r;
}

/* `items` is pairs of a descriptor and what to wait for: 1 to read, 2 to write, 4 for exceptions. The
 * second of each pair becomes what it is ready for. Returns how many are ready. */
int bzsys_wait_many(int64_t *items, size_t n, int64_t ms) {
    size_t count = n / 2;
    struct pollfd *p = calloc(count ? count : 1, sizeof *p);
    if (!p) return -1;
    for (size_t i = 0; i < count; i++) {
        int64_t want = items[2 * i + 1];
        p[i].fd = (int)items[2 * i];
        p[i].events = (short)((want & 1 ? POLLIN : 0) | (want & 2 ? POLLOUT : 0) | (want & 4 ? POLLPRI : 0));
    }
    int r = poll(p, (nfds_t)count, ms < 0 ? -1 : ms > INT32_MAX ? INT32_MAX : (int)ms);
    int saved = errno;
    for (size_t i = 0; r > 0 && i < count; i++) {
        int64_t want = items[2 * i + 1];
        int got = p[i].revents;
        if (got & POLLNVAL) {
            r = -1;
            saved = EBADF;
            break;
        }
        items[2 * i + 1] = want & ((got & (POLLIN | POLLHUP | POLLERR) ? 1 : 0) | (got & (POLLOUT | POLLERR) ? 2 : 0) | (got & POLLPRI ? 4 : 0));
    }
    free(p);
    errno = saved;
    return r;
}

void bzsys_fresh_seed(int64_t *seed, size_t n) {
    unsigned short s[3] = {0};
    if (getentropy(s, sizeof s)) {
        struct timespec now;
        clock_gettime(CLOCK_REALTIME, &now);
        memcpy(s, &now.tv_nsec, sizeof s);
    }
    for (size_t i = 0; i < n && i < 3; i++) seed[i] = s[i];
}

int bzsys_has_noatime(void) {
#ifdef O_NOATIME
    return 1;
#else
    return 0;
#endif
}

/* ---- who runs the shell ---- */

int64_t bzsys_id(int which) {
    switch (which) {
    case 0: return getuid();
    case 1: return geteuid();
    case 2: return getgid();
    default: return getegid();
    }
}

int bzsys_set_id(int which, int64_t id) {
    if (id < 0 || id >= UINT32_MAX) return invalid();
    switch (which) {
    case 0: return setuid((uid_t)id);
    case 1: return seteuid((uid_t)id);
    case 2: return setgid((gid_t)id);
    default: return setegid((gid_t)id);
    }
}

/* 0, the errno of the group that couldn't be set, or that of the user, negative. */
int bzsys_become_user(const char *name) {
    struct passwd *p = getpwnam(name);
    if (!p) return geteuid() == 0 ? -ENOENT : 0;
    uid_t uid = p->pw_uid;
    gid_t gid = p->pw_gid;
    if (uid == getuid() && uid == geteuid()) return 0;
    /* Only root can, and must, change its groups. */
    if (initgroups(name, gid) && geteuid() == 0) return errno;
    if (setgid(gid)) return errno;
    if (setuid(uid)) return -errno;
    if (getuid() != uid || geteuid() != uid) return -EPERM;
    return 0;
}

/* Whether this process has rights that the user who started it lacks. */
int bzsys_is_elevated(void) { return getuid() != geteuid() || getgid() != getegid(); }

/* Gives those rights up for good. The group goes first: without the user's rights it couldn't. */
int bzsys_drop_privileges(void) {
    const uid_t uid = getuid(), old_uid = geteuid();
    const gid_t gid = getgid(), old_gid = getegid();
    if (old_uid == 0 && uid != 0) {
        const struct passwd *p = getpwuid(uid);
        if (p ? initgroups(p->pw_name, gid) : setgroups(1, &gid)) return -1;
    }
    /* These change the saved ids too, on Linux and macOS. */
    if (setregid(gid, gid) != 0 || setreuid(uid, uid) != 0) return -1;
    if (getuid() != uid || geteuid() != uid || getgid() != gid || getegid() != gid) goto kept;
    if (uid != 0 && old_uid != uid && (setuid(old_uid) == 0 || seteuid(old_uid) == 0)) goto kept;
    if (uid != 0 && old_gid != gid && (setgid(old_gid) == 0 || setegid(old_gid) == 0)) goto kept;
    return 0;
kept:
    errno = EPERM;
    return -1;
}

/* Whether macOS runs this as part of an installer package, from Apple's `apple_parseargs_env`: 2 if
 * the system says so, 1 if only the environment does. */
int bzsys_in_installer(void) {
#ifdef __APPLE__
    extern int csops(pid_t, unsigned int, void *, size_t);
    uint32_t flags = 0;
    if (csops(getpid(), 0 /* CS_OPS_STATUS */, &flags, sizeof flags) == 0 && (flags & 8 /* CS_INSTALLER */)) return 2;
#endif
    return getenv("APPLE_PKGKIT_ESCALATING_ROOT") ? 1 : 0;
}

/* ---- $RANDOM and $TTYIDLE ---- */

void bzsys_seed_random(int64_t seed, int fresh) {
    unsigned int s = (unsigned int)seed;
    if (fresh && getentropy(&s, sizeof s)) {
        struct timespec now;
        clock_gettime(CLOCK_REALTIME, &now);
        s = (unsigned int)(now.tv_sec + now.tv_nsec);
    }
    srand(s);
}

int64_t bzsys_next_random(void) { return rand() & 0x7fff; }

int64_t bzsys_tty_idle(void) {
    struct stat st;
    int fd = isatty(0) ? 0 : open("/dev/tty", O_RDWR | O_NOCTTY | O_CLOEXEC);
    if (fd < 0) return -1;
    int bad = fstat(fd, &st);
    if (fd) close(fd);
    return bad ? -1 : (int64_t)(time(NULL) - st.st_atime);
}

/* zsh has all but the first from when it was built. */
int64_t bzsys_fact(int which, char *out, size_t n) {
    struct utsname u;
    if (uname(&u) < 0) return -1;
#ifdef __APPLE__
    if (which == 2) {
        char os[sizeof u.release + 8] = "darwin";
        /* Apple's zsh was built on the first release of each system, and says so. */
        u.release[strcspn(u.release, ".")] = 0;
        strlcat(os, u.release, sizeof os);
        strlcat(os, ".0", sizeof os);
        return give(os, out, n);
    }
    return give(which == 3 ? "apple" : u.machine, out, n);
#else
    return give(which == 2 ? "linux-gnu" : which == 3 ? "pc" : u.machine, out, n);
#endif
}

/* ---- resource limits ---- */

/* What `limits.blood` calls these, by place. macOS has one number for resident size and address space. */
static const int limit_kinds[] = {
    RLIMIT_CPU, RLIMIT_FSIZE, RLIMIT_DATA, RLIMIT_STACK, RLIMIT_CORE, RLIMIT_NOFILE, RLIMIT_AS,
#ifdef __APPLE__
    -1,
#else
    RLIMIT_RSS,
#endif
    RLIMIT_NPROC, RLIMIT_MEMLOCK,
#ifdef __linux__
    RLIMIT_LOCKS, RLIMIT_SIGPENDING, RLIMIT_MSGQUEUE, RLIMIT_NICE, RLIMIT_RTPRIO, RLIMIT_RTTIME,
#endif
};

#ifdef __APPLE__
#define LIMIT_COUNT RLIM_NLIMITS
#else
#define LIMIT_COUNT 16
#endif

/* Limits for the processes to come. `limit_waits` marks those that differ from this process's own. */
static struct rlimit limit_wanted[LIMIT_COUNT];
static unsigned char limit_waits[LIMIT_COUNT];
static int any_limit_waits;

/* In a new process, or just before another program takes over. Async-signal-safe. */
void bzsys_apply_limits(void) {
    if (!any_limit_waits) return;
    for (int i = 0; i < LIMIT_COUNT; ++i) {
        if (limit_waits[i]) setrlimit(i, &limit_wanted[i]);
        limit_waits[i] = 0;
    }
    any_limit_waits = 0;
}

int bzsys_limits_wait(void) { return any_limit_waits; }

int bzsys_limit_count(void) { return LIMIT_COUNT; }

int bzsys_limit_kind(int which) {
    for (size_t i = 0; i < sizeof limit_kinds / sizeof *limit_kinds; ++i) {
        if (limit_kinds[i] == which) return (int)i;
    }
    return -1;
}

static uint64_t limit_out(rlim_t v) { return v == RLIM_INFINITY ? UINT64_MAX : (uint64_t)v; }
static rlim_t limit_in(uint64_t v) { return v == UINT64_MAX ? RLIM_INFINITY : (rlim_t)v; }

int bzsys_limit_get(int which, int wanted, uint64_t *out, size_t n) {
    struct rlimit l;
    if (n < 2) return invalid();
    if (wanted && which >= 0 && which < LIMIT_COUNT && limit_waits[which]) {
        l = limit_wanted[which];
    } else if (getrlimit(which, &l) != 0) {
        return -1;
    }
    out[0] = limit_out(l.rlim_cur);
    out[1] = limit_out(l.rlim_max);
    return 0;
}

void bzsys_limit_want(int which, uint64_t soft, uint64_t hard) {
    if (which < 0 || which >= LIMIT_COUNT) return;
    limit_wanted[which].rlim_cur = limit_in(soft);
    limit_wanted[which].rlim_max = limit_in(hard);
    limit_waits[which] = 1;
    any_limit_waits = 1;
}

/* Sets a limit at once. Whether or not that works, nothing waits for new processes then. */
int bzsys_limit_set(int which, uint64_t soft, uint64_t hard) {
    struct rlimit l = {.rlim_cur = limit_in(soft), .rlim_max = limit_in(hard)};
    if (which >= 0 && which < LIMIT_COUNT) limit_waits[which] = 0;
    return setrlimit(which, &l);
}

/* ---- who is logged in ---- */

#ifndef _PATH_UTMPX
#define _PATH_UTMPX "/var/run/utmpx"
#endif

int64_t bzsys_logins_changed(void) {
    struct stat st;
    return stat(_PATH_UTMPX, &st) != 0 ? -1 : (int64_t)st.st_mtime;
}

/* Time, name, line and host of everyone, each with a NUL. Gives the size of it all, even if `out` is
 * too small and has only some. */
int64_t bzsys_logins(char *out, size_t n) {
    const struct utmpx *u;
    size_t used = 0;
    setutxent();
    while ((u = getutxent()) != NULL) {
        if (u->ut_type != USER_PROCESS) continue;
        char one[sizeof *u + 32];
        int len = snprintf(one, sizeof one, "%lld%c%.*s%c%.*s%c%.*s", (long long)u->ut_tv.tv_sec, 0,
                           (int)sizeof u->ut_user, u->ut_user, 0, (int)sizeof u->ut_line, u->ut_line, 0,
                           (int)sizeof u->ut_host, u->ut_host);
        if (len < 0 || (size_t)len >= sizeof one) continue;
        size_t size = (size_t)len + 1;
        if (used <= n && size <= n - used) memcpy(out + used, one, size);
        used += size;
    }
    endutxent();
    return (int64_t)used;
}

/* When the login at `at` ended, from the system's log if it keeps one, or else now. */
int64_t bzsys_logout_time(const char *name, const char *line, int64_t at, int64_t since) {
    int64_t found = (int64_t)time(NULL);
#ifdef _PATH_WTMPX
    struct utmpx u;
    const off_t size = (off_t)sizeof u;
    int fd = open(_PATH_WTMPX, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return found;
    off_t where = lseek(fd, 0, SEEK_END) / size * size;
    int seen = 0;
    for (int tries = 0; !seen && tries < 50 && where >= size; ++tries) {
        where -= size;
        if (pread(fd, &u, sizeof u, where) != (ssize_t)size || u.ut_tv.tv_sec < since) break;
        seen = u.ut_tv.tv_sec == at && !strncmp(u.ut_user, name, sizeof u.ut_user) && !strncmp(u.ut_line, line, sizeof u.ut_line);
    }
    while (seen && pread(fd, &u, sizeof u, where += size) == (ssize_t)size) {
        if (strncmp(u.ut_line, line, sizeof u.ut_line)) continue;
        found = (int64_t)u.ut_tv.tv_sec;
        break;
    }
    close(fd);
#else
    (void)name, (void)line, (void)at, (void)since;
#endif
    return found;
}
