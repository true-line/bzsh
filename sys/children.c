/* C half of `children.blood`. Functions return 0 or a value on success, -1 with errno on failure. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

/* The names zsh shows, without "SIG". The platform's headers give the numbers. */
static const struct {
    const char *name;
    int signo;
} NAMES[] = {
    {"HUP", SIGHUP},       {"INT", SIGINT},   {"QUIT", SIGQUIT}, {"ILL", SIGILL},
    {"TRAP", SIGTRAP},
#ifdef __APPLE__
    {"ABRT", SIGABRT},     {"EMT", SIGEMT},   {"INFO", SIGINFO}, {"IO", SIGIO},
#else
    {"IOT", SIGABRT},      {"POLL", SIGPOLL}, {"PWR", SIGPWR},
#ifdef SIGSTKFLT
    {"STKFLT", SIGSTKFLT},
#endif
#endif
    {"FPE", SIGFPE},       {"KILL", SIGKILL}, {"BUS", SIGBUS},   {"SEGV", SIGSEGV},
    {"SYS", SIGSYS},       {"PIPE", SIGPIPE}, {"ALRM", SIGALRM}, {"TERM", SIGTERM},
    {"URG", SIGURG},       {"STOP", SIGSTOP}, {"TSTP", SIGTSTP}, {"CONT", SIGCONT},
    {"CHLD", SIGCHLD},     {"TTIN", SIGTTIN}, {"TTOU", SIGTTOU}, {"XCPU", SIGXCPU},
    {"XFSZ", SIGXFSZ},     {"VTALRM", SIGVTALRM}, {"PROF", SIGPROF}, {"WINCH", SIGWINCH},
    {"USR1", SIGUSR1},     {"USR2", SIGUSR2},
    /* Other names, for `bzsys_signal_number` only: they come after the ones that are shown. */
    {"ABRT", SIGABRT},     {"IOT", SIGABRT},  {"CLD", SIGCHLD},  {"IO", SIGIO},
#ifdef SIGPOLL
    {"POLL", SIGPOLL},
#endif
};
#define NNAMES ((int)(sizeof NAMES / sizeof NAMES[0]))

int bzsys_signal_count(void) {
    int most = 0;
    for (int i = 0; i < NNAMES; ++i) {
        if (NAMES[i].signo > most) most = NAMES[i].signo;
    }
    return most;
}

/* Copies the name into `out` and returns its length, or 0 if the number has none. */
int64_t bzsys_signal_name(int signo, uint8_t *out, size_t n) {
    for (int i = 0; i < NNAMES; ++i) {
        if (NAMES[i].signo != signo) continue;
        size_t len = strlen(NAMES[i].name);
        if (len > n) return 0;
        memcpy(out, NAMES[i].name, len);
        return (int64_t)len;
    }
    return 0;
}

/* The number of a signal, or 0. */
int bzsys_signal_number(const uint8_t *name, size_t n) {
    for (int i = 0; i < NNAMES; ++i) {
        if (strlen(NAMES[i].name) == n && memcmp(NAMES[i].name, name, n) == 0) return NAMES[i].signo;
    }
    return 0;
}

static int64_t micros(struct timeval t) { return (int64_t)t.tv_sec * 1000000 + t.tv_usec; }

int bzsys_clock_us(int64_t *us) {
    struct timeval now;
    if (gettimeofday(&now, NULL) != 0) return -1;
    *us = micros(now);
    return 0;
}

static void put_usage(const struct rusage *ru, int64_t *out) {
    out[0] = micros(ru->ru_utime);
    out[1] = micros(ru->ru_stime);
#ifdef __APPLE__
    out[2] = ru->ru_maxrss / 1024; /* bytes there, kilobytes elsewhere */
#else
    out[2] = ru->ru_maxrss;
#endif
    out[3] = ru->ru_ixrss;
    out[4] = ru->ru_idrss;
    out[5] = ru->ru_isrss;
    out[6] = ru->ru_minflt;
    out[7] = ru->ru_majflt;
    out[8] = ru->ru_nswap;
    out[9] = ru->ru_inblock;
    out[10] = ru->ru_oublock;
    out[11] = ru->ru_msgsnd;
    out[12] = ru->ru_msgrcv;
    out[13] = ru->ru_nsignals;
    out[14] = ru->ru_nvcsw;
    out[15] = ru->ru_nivcsw;
}
#define NUSAGE 16

/* Usage of this process, or of the children it has waited for. */
int bzsys_usage(int children, int64_t *out, size_t n) {
    struct rusage ru;
    if (n < NUSAGE) {
        errno = EINVAL;
        return -1;
    }
    if (getrusage(children ? RUSAGE_CHILDREN : RUSAGE_SELF, &ru) != 0) return -1;
    put_usage(&ru, out);
    return 0;
}

/* `bzsys_wait` with usage. `out` gets the kind (as there), the value, whether there was a core dump,
 * the time now, and the usage. Returns the pid, or 0 if `nohang` and nothing changed. */
int bzsys_reap(int pid, int nohang, int64_t *out, size_t n) {
    struct rusage ru;
    int st = 0;
    if (n < 4 + NUSAGE) {
        errno = EINVAL;
        return -1;
    }
    memset(&ru, 0, sizeof ru);
    int got = wait4(pid, &st, WUNTRACED | WCONTINUED | (nohang ? WNOHANG : 0), &ru);
    if (got <= 0) return got;
    out[2] = 0;
    if (WIFEXITED(st)) {
        out[0] = 0;
        out[1] = WEXITSTATUS(st);
    } else if (WIFSIGNALED(st)) {
        out[0] = 1;
        out[1] = WTERMSIG(st);
        out[2] = WCOREDUMP(st) ? 1 : 0;
    } else if (WIFSTOPPED(st)) {
        out[0] = 2;
        out[1] = WSTOPSIG(st);
    } else {
        out[0] = 3;
        out[1] = SIGCONT;
    }
    if (bzsys_clock_us(&out[3]) != 0) out[3] = 0;
    put_usage(&ru, out + 4);
    return got;
}

/* How many children POSIX has a shell remember. */
int64_t bzsys_child_max(void) {
    long n = sysconf(_SC_CHILD_MAX);
    return n > 0 ? n : 1024;
}

/* ---- the title in `ps` ---- */

static char *title_at;
static size_t title_room;

/* Both platforms pass the arguments to constructors. The strings lie back to back in memory. */
__attribute__((constructor)) static void find_title(int argc, char **argv) {
    if (argc < 1 || !argv || !argv[0]) return;
    title_at = argv[0];
    char *end = argv[0] + strlen(argv[0]);
    for (int i = 1; i < argc && argv[i] == end + 1; ++i) end = argv[i] + strlen(argv[i]);
    title_room = (size_t)(end - argv[0]);
}

void bzsys_set_title(const uint8_t *title, size_t n) {
    if (!title_at) return;
    size_t len = n < title_room ? n : title_room;
    memcpy(title_at, title, len);
    memset(title_at + len, 0, title_room - len);
#ifdef __linux__
    char name[16] = {0};
    memcpy(name, title, n < sizeof name - 1 ? n : sizeof name - 1);
    prctl(PR_SET_NAME, name);
#endif
}
