/* C half of bzsys: code that needs platform headers, or that runs between fork and exec and so
 * must be async-signal-safe. Functions return 0 or a value on success, -1 with errno on failure. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <pwd.h>
#include <signal.h>
#include <spawn.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <crt_externs.h>
#define BZ_ENVIRON (*_NSGetEnviron())
#else
extern char **environ;
#define BZ_ENVIRON environ
#endif

/* ---- signals ---- */

/* Index is the tag in `bzsys.Signal`; keep the two in the same order. */
static const int SIGNALS[] = {
    SIGHUP,  SIGINT,  SIGQUIT, SIGPIPE, SIGALRM, SIGTERM, SIGCHLD, SIGCONT,  SIGSTOP,
    SIGTSTP, SIGTTIN, SIGTTOU, SIGUSR1, SIGUSR2, SIGWINCH, SIGKILL,
};
#define NSIGNALS ((int)(sizeof SIGNALS / sizeof SIGNALS[0]))

static _Atomic uint32_t pending;
static int wake_fds[2] = {-1, -1};
/* Bit per tag: ignored when the process started, so children must keep ignoring it (POSIX 2.11). */
static uint32_t ignored_on_entry;
/* What `trap` asked for. Bit per signal number, not per tag. */
static _Atomic uint64_t trap_pending;
static uint64_t trap_caught, trap_ignored;

/* These are for the shell itself: whatever it starts gets them at their default. */
static int is_stop_key(int signo) { return signo == SIGTSTP || signo == SIGTTIN || signo == SIGTTOU; }

/* Runs before the Blood runtime touches any disposition. */
__attribute__((constructor)) static void record_entry_signals(void) {
    for (int i = 0; i < NSIGNALS; ++i) {
        struct sigaction sa;
        if (sigaction(SIGNALS[i], NULL, &sa) == 0 && sa.sa_handler == SIG_IGN && !is_stop_key(SIGNALS[i])) {
            ignored_on_entry |= 1u << i;
        }
    }
}

static void on_signal(int signo) {
    int saved = errno;
    atomic_fetch_or(&trap_pending, UINT64_C(1) << signo);
    for (int i = 0; i < NSIGNALS; ++i) {
        if (SIGNALS[i] == signo) atomic_fetch_or(&pending, 1u << i);
    }
    if (wake_fds[1] >= 0) {
        ssize_t n = write(wake_fds[1], "", 1);
        (void)n; /* a full pipe already means "wake up" */
    }
    errno = saved;
}

/* 0, or -1 with errno: -1 is also a good result of nice(). */
int bzsys_be_nice(int more) {
    errno = 0;
    return nice(more) == -1 && errno != 0 ? -1 : 0;
}

int bzsys_signo(int tag) {
    if (tag < 0 || tag >= NSIGNALS) {
        errno = EINVAL;
        return -1;
    }
    return SIGNALS[tag];
}

/* Whether a signal was ignored when this process started, as by nohup. */
int bzsys_signal_ignored(int tag) { return tag >= 0 && tag < NSIGNALS && ((ignored_on_entry >> tag) & 1u) != 0; }

/* The same for any signal by number. */
int bzsys_number_ignored(int signo) {
    for (int i = 0; i < NSIGNALS; ++i) {
        if (SIGNALS[i] == signo) return bzsys_signal_ignored(i);
    }
    return 0;
}

/* Signals that were ignored when the process started get their default action, here and in children. */
void bzsys_forget_ignored(void) {
    if (ignored_on_entry == 0) return; /* every fork comes here */
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    sa.sa_handler = SIG_DFL;
    for (int i = 0; i < NSIGNALS; ++i) {
        if (((ignored_on_entry >> i) & 1u) == 0) continue;
        if (((trap_ignored | trap_caught) >> SIGNALS[i]) & 1) continue;
        sigaction(SIGNALS[i], &sa, NULL);
    }
    ignored_on_entry = 0;
}

/* action: 0 default, 1 ignore, 2 catch. No SA_RESTART: a caught signal interrupts reads. */
int bzsys_signal(int tag, int action) {
    int signo = bzsys_signo(tag);
    if (signo < 0) return -1;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    sa.sa_handler = action == 0 ? SIG_DFL : action == 1 ? SIG_IGN : on_signal;
    return sigaction(signo, &sa, NULL);
}

/* HUP is tag 0. */
int bzsys_hangup_due(void) { return (atomic_load(&pending) & 1u) != 0 && !((trap_caught >> SIGHUP) & 1); }

/* Cheap enough to ask after every command: no system call. */
int bzsys_signal_take(int tag) {
    if (tag < 0 || tag >= NSIGNALS) return 0;
    uint32_t bit = 1u << tag;
    return (atomic_load(&pending) & bit) != 0 && (atomic_fetch_and(&pending, ~bit) & bit) != 0;
}

uint32_t bzsys_signals_take(void) {
    if (wake_fds[0] >= 0) {
        char buf[64];
        while (read(wake_fds[0], buf, sizeof buf) > 0) {
        }
    }
    return atomic_exchange(&pending, 0);
}

/* Any signal by number, for `trap`; the actions are those of bzsys_signal. A signal that came and
 * whose handler goes away again gets its default action after all. */
int bzsys_trap_signal(int signo, int action) {
    if (signo <= 0 || signo > 63) {
        errno = EINVAL;
        return -1;
    }
    uint64_t bit = UINT64_C(1) << signo;
    /* What the shell caught for itself was not for a trap that is set only now. */
    if (!(trap_caught & bit)) atomic_fetch_and(&trap_pending, ~bit);
    for (int i = 0; i < NSIGNALS; ++i) {
        if (SIGNALS[i] == signo) ignored_on_entry &= ~(1u << i);
    }
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    sa.sa_handler = action == 0 ? SIG_DFL : action == 1 ? SIG_IGN : on_signal;
    if (sigaction(signo, &sa, NULL) != 0) return -1;
    trap_caught = action == 2 ? trap_caught | bit : trap_caught & ~bit;
    trap_ignored = action == 1 ? trap_ignored | bit : trap_ignored & ~bit;
    if (action == 0 && (atomic_fetch_and(&trap_pending, ~bit) & bit)) kill(getpid(), signo);
    return 0;
}

uint64_t bzsys_traps_take(void) { return atomic_exchange(&trap_pending, 0); }

/* ---- descriptors ---- */

/* Both ends close on exec and sit at 10 or above, clear of descriptors a script can name. */
int bzsys_pipe(int *r, int *w) {
    int p[2];
    if (pipe(p) != 0) return -1;
    int hr = fcntl(p[0], F_DUPFD_CLOEXEC, 10);
    int hw = hr < 0 ? -1 : fcntl(p[1], F_DUPFD_CLOEXEC, 10);
    int saved = errno;
    close(p[0]);
    close(p[1]);
    if (hw < 0) {
        if (hr >= 0) close(hr);
        errno = saved;
        return -1;
    }
    *r = hr;
    *w = hw;
    return 0;
}

/* Readable whenever a caught signal is pending; for use with poll. */
int bzsys_signal_fd(void) {
    if (wake_fds[0] >= 0) return wake_fds[0];
    int r, w;
    if (bzsys_pipe(&r, &w) != 0) return -1;
    if (fcntl(r, F_SETFL, O_NONBLOCK) != 0 || fcntl(w, F_SETFL, O_NONBLOCK) != 0) {
        int saved = errno;
        close(r);
        close(w);
        errno = saved;
        return -1;
    }
    wake_fds[0] = r;
    wake_fds[1] = w;
    return r;
}

int bzsys_dup_high(int fd) {
    return fcntl(fd, F_DUPFD_CLOEXEC, 10);
}

/* Whether a descriptor is one that the shell keeps for itself. Only those are closed on exec. */
int bzsys_is_private(int fd) {
    int flags = fd < 10 ? -1 : fcntl(fd, F_GETFD, 0);
    return flags >= 0 && (flags & FD_CLOEXEC) != 0;
}

/* Moves a new descriptor out of the range scripts use. */
static int lift(int fd) {
    if (fd < 0 || fd >= 10) return fd;
    int high = bzsys_dup_high(fd), saved = errno;
    close(fd);
    errno = saved;
    return high;
}

/* Modes are numbered as `Open` in bzsys.blood. */
int bzsys_open(const char *path, int mode) {
    static const int flags[] = {
        O_RDONLY,
        O_RDWR | O_CREAT,
        O_WRONLY | O_CREAT | O_TRUNC,
        O_WRONLY | O_CREAT | O_EXCL,
        O_WRONLY | O_CREAT | O_APPEND,
        O_WRONLY | O_APPEND,
        O_WRONLY | O_CREAT | O_EXCL,
    };
    if (mode < 0 || (size_t)mode >= sizeof flags / sizeof *flags) {
        errno = EINVAL;
        return -1;
    }
    int common = O_NOCTTY | O_CLOEXEC;
    int fd = open(path, flags[mode] | common, 0666);
    if (fd < 0 && (mode == 3 || mode == 6)) {
        /* Refusing to overwrite only protects regular files, so /dev/null still works. */
        int saved = errno;
        struct stat st;
        fd = open(path, O_WRONLY | common);
        if (fd >= 0 && (fstat(fd, &st) != 0 || (S_ISREG(st.st_mode) && !(mode == 6 && st.st_size == 0)))) {
            close(fd);
            fd = -1;
        }
        errno = saved;
    }
    return lift(fd);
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

int bzsys_dup2(int from, int to) {
    int rc;
    do {
        rc = dup2(from, to);
    } while (rc < 0 && errno == EINTR);
    return rc;
}

int64_t bzsys_read(int fd, uint8_t *buf, size_t len) {
    return read(fd, buf, len);
}

int64_t bzsys_write(int fd, const uint8_t *buf, size_t len) {
    return write(fd, buf, len);
}

int bzsys_set_foreground(int tty, int pgid);

/* ---- processes ---- */

/* Splits a buffer of NUL-terminated strings into a NULL-terminated vector. Caller frees it. */
static char **split_nul(const uint8_t *buf, size_t len) {
    if (len > 0 && buf[len - 1] != 0) {
        errno = EINVAL;
        return NULL;
    }
    size_t n = 0;
    for (size_t i = 0; i < len; ++i) n += buf[i] == 0;
    char **vec = calloc(n + 1, sizeof *vec);
    if (vec == NULL) return NULL;
    const char *at = (const char *)buf;
    for (size_t i = 0; i < n; ++i) {
        vec[i] = (char *)(uintptr_t)at;
        at += strlen(at) + 1;
    }
    return vec;
}

static void reset_child_signals(int keep_traps) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    for (int i = 0; i < NSIGNALS; ++i) {
        sa.sa_handler = (ignored_on_entry >> i) & 1u ? SIG_IGN : SIG_DFL;
        uint64_t bit = UINT64_C(1) << SIGNALS[i];
        if (((trap_ignored & bit) && !is_stop_key(SIGNALS[i])) || (keep_traps && (trap_caught & bit))) continue;
        sigaction(SIGNALS[i], &sa, NULL); /* fails for KILL and STOP, which is fine */
    }
    if (keep_traps) return;
    sa.sa_handler = SIG_DFL;
    for (int signo = 1; signo < 64; ++signo) {
        if ((trap_caught >> signo) & 1) sigaction(signo, &sa, NULL);
    }
}

/* Puts the calling child in its job. Every signal is blocked here, so tcsetpgrp cannot stop us. */
static int enter_job(int pgid, int tty) {
    if (pgid < 0) return 0;
    if (setpgid(0, pgid) != 0) return -1;
    if (tty >= 0 && tcsetpgrp(tty, pgid == 0 ? getpid() : pgid) != 0) return -1;
    return 0;
}

/* macOS throws an ignored signal away even while it is blocked. A child inherits what the shell ignores
 * for itself, so a `kill` that comes before the child has reset its signals would be lost. This stops
 * ignoring them for the time of the fork and returns which. Every signal must be blocked. */
static uint32_t stop_ignoring(void) {
    uint32_t changed = 0;
    struct sigaction sa, was;
    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    sa.sa_handler = SIG_DFL;
    for (int i = 0; i < NSIGNALS; ++i) {
        if ((ignored_on_entry >> i) & 1u) continue;
        if ((trap_ignored & (UINT64_C(1) << SIGNALS[i])) && !is_stop_key(SIGNALS[i])) continue;
        if (sigaction(SIGNALS[i], NULL, &was) != 0 || was.sa_handler != SIG_IGN) continue;
        if (sigaction(SIGNALS[i], &sa, NULL) == 0) changed |= 1u << i;
    }
    return changed;
}

static void ignore_again(uint32_t changed) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    sa.sa_handler = SIG_IGN;
    for (int i = 0; i < NSIGNALS; ++i) {
        if ((changed >> i) & 1u) sigaction(SIGNALS[i], &sa, NULL);
    }
}

/* Fork for a subshell: the child goes on running Blood code.
 * pgid: -1 stay in the parent's group, 0 lead a new one, otherwise join that one. */
/* modules.c */
void bzsys_apply_limits(void);
int bzsys_limits_wait(void);

int bzsys_fork(int pgid, int tty) {
    sigset_t all, old;
    sigfillset(&all);
    if (sigprocmask(SIG_SETMASK, &all, &old) != 0) return -1;
    uint32_t ignored = stop_ignoring();
    int pid = fork();
    int saved = errno;
    if (pid != 0) ignore_again(ignored);
    if (pid == 0) {
        reset_child_signals(1);
        atomic_store(&trap_pending, 0);
        atomic_store(&pending, 0);
        if (wake_fds[0] >= 0) {
            /* Shared with the parent: draining it here would steal the parent's wakeups. */
            close(wake_fds[0]);
            close(wake_fds[1]);
            wake_fds[0] = wake_fds[1] = -1;
        }
        if (enter_job(pgid, tty) != 0) _exit(126);
        bzsys_apply_limits();
    } else if (pid > 0 && pgid >= 0) {
        setpgid(pid, pgid); /* the child does this too; whoever is first wins */
    }
    sigprocmask(SIG_SETMASK, &old, NULL);
    errno = saved;
    return pid;
}

/* Replaces this process. Only returns on failure. */
int bzsys_exec(const char *path, const uint8_t *argv, size_t argv_len, const uint8_t *env,
               size_t env_len, int inherit_env) {
    char **av = split_nul(argv, argv_len);
    if (av == NULL) return -1;
    char **ev = inherit_env ? BZ_ENVIRON : split_nul(env, env_len);
    if (ev != NULL) {
        /* The program must not inherit what this shell ignores for itself. */
        struct sigaction before[sizeof SIGNALS / sizeof SIGNALS[0]];
        for (int i = 0; i < NSIGNALS; ++i) sigaction(SIGNALS[i], NULL, &before[i]);
        bzsys_apply_limits();
        reset_child_signals(1);
        execve(path, av, ev);
        int failed = errno;
        for (int i = 0; i < NSIGNALS; ++i) sigaction(SIGNALS[i], &before[i], NULL);
        errno = failed;
    }
    int saved = errno;
    free(av);
    if (!inherit_env) free(ev);
    errno = saved;
    return -1;
}

/* The signals that a new program must get back at their default. False if one has to become ignored
 * again, which posix_spawn cannot do. Same rules as reset_child_signals(0). */
static int spawn_defaults(sigset_t *set) {
    sigemptyset(set);
    for (int i = 0; i < NSIGNALS; ++i) {
        if (SIGNALS[i] == SIGKILL || SIGNALS[i] == SIGSTOP) continue;
        if ((trap_ignored & (UINT64_C(1) << SIGNALS[i])) && !is_stop_key(SIGNALS[i])) continue;
        if ((ignored_on_entry >> i) & 1u) {
            struct sigaction now;
            if (sigaction(SIGNALS[i], NULL, &now) != 0 || now.sa_handler != SIG_IGN) return 0;
        } else {
            sigaddset(set, SIGNALS[i]);
        }
    }
    for (int signo = 1; signo < 64; ++signo) {
        if ((trap_caught >> signo) & 1) sigaddset(set, signo);
    }
    return 1;
}

/* Starts a program without copying this process first, which is slow on macOS. The new program keeps
 * this process's signal mask. With from >= 0 its descriptor `to` is a copy of our `from`.
 * Returns an errno, or 0 with *pid set. */
static int spawn_direct(int *pid, const char *path, char **av, char **ev, const sigset_t *defaults,
                        int pgid, int from, int to) {
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t moves;
    int err = posix_spawnattr_init(&attr);
    if (err != 0) return err;
    err = posix_spawn_file_actions_init(&moves);
    if (err != 0) {
        posix_spawnattr_destroy(&attr);
        return err;
    }
    if (from >= 0) err = posix_spawn_file_actions_adddup2(&moves, from, to);
    short flags = POSIX_SPAWN_SETSIGDEF;
    if (pgid >= 0) flags |= POSIX_SPAWN_SETPGROUP;
    if (err == 0) err = posix_spawnattr_setsigdefault(&attr, defaults);
    if (err == 0 && pgid >= 0) err = posix_spawnattr_setpgroup(&attr, pgid);
    if (err == 0) err = posix_spawnattr_setflags(&attr, flags);
    if (err == 0) err = posix_spawn(pid, path, &moves, &attr, av, ev);
    posix_spawn_file_actions_destroy(&moves);
    posix_spawnattr_destroy(&attr);
    return err;
}

/* Fork and exec in one step. fds holds (from, to) pairs, applied as if all at once.
 * An exec failure is reported here as errno, not as a child exit status. */
int bzsys_spawn(const char *path, const uint8_t *argv, size_t argv_len, const uint8_t *env,
                size_t env_len, int inherit_env, const int32_t *fds, size_t nfds, int pgid,
                int tty) {
    int pid = -1, saved = 0, er = -1, ew = -1;
    char **av = NULL, **ev = NULL;
    int32_t *high = NULL;
    if (nfds % 2 != 0) {
        errno = EINVAL;
        return -1;
    }
    size_t pairs = nfds / 2;
    int floor = 10;
    for (size_t i = 0; i < pairs; ++i) {
        if (fds[2 * i + 1] >= floor) floor = fds[2 * i + 1] + 1;
    }
    av = split_nul(argv, argv_len);
    ev = inherit_env ? BZ_ENVIRON : split_nul(env, env_len);
    high = calloc(pairs + 1, sizeof *high);
    if (av == NULL || ev == NULL || high == NULL) goto fail;

    /* Only a fork can move several descriptors as if all at once, take the terminal, or give
     * the new program other limits. */
    sigset_t defaults;
    int one = pairs == 1 && fds[0] != fds[1];
    if ((pairs == 0 || one) && tty < 0 && !bzsys_limits_wait() && spawn_defaults(&defaults)) {
        int err = spawn_direct(&pid, path, av, ev, &defaults, pgid, one ? fds[0] : -1, one ? fds[1] : -1);
        if (err != 0) {
            errno = err;
            pid = -1;
            goto fail;
        }
        free(av);
        free(high);
        if (!inherit_env) free(ev);
        return pid;
    }
    if (bzsys_pipe(&er, &ew) != 0) goto fail;

    sigset_t all, old;
    sigfillset(&all);
    if (sigprocmask(SIG_SETMASK, &all, &old) != 0) goto fail;
    pid = fork();
    if (pid == 0) {
        int err = 0;
        /* Lift everything above the targets first, so no dup2 clobbers a later source. */
        int ew2 = fcntl(ew, F_DUPFD_CLOEXEC, floor);
        if (ew2 < 0) _exit(126);
        reset_child_signals(0);
        if (enter_job(pgid, tty) != 0) err = errno;
        for (size_t i = 0; err == 0 && i < pairs; ++i) {
            high[i] = fcntl(fds[2 * i], F_DUPFD_CLOEXEC, floor);
            if (high[i] < 0) err = errno;
        }
        for (size_t i = 0; err == 0 && i < pairs; ++i) {
            if (bzsys_dup2(high[i], fds[2 * i + 1]) < 0) err = errno;
        }
        if (err == 0) {
            bzsys_apply_limits();
            sigprocmask(SIG_SETMASK, &old, NULL);
            execve(path, av, ev);
            err = errno;
        }
        ssize_t n = write(ew2, &err, sizeof err);
        (void)n;
        _exit(126);
    }
    saved = errno;
    if (pid > 0 && pgid >= 0) setpgid(pid, pgid);
    sigprocmask(SIG_SETMASK, &old, NULL);
    close(ew);
    ew = -1;
    if (pid < 0) {
        errno = saved;
        goto fail;
    }
    int err = 0;
    ssize_t n;
    do {
        n = read(er, &err, sizeof err);
    } while (n < 0 && errno == EINTR);
    if (n == (ssize_t)sizeof err) {
        while (waitpid(pid, NULL, 0) < 0 && errno == EINTR) {
        }
        /* The dead child may have made its new group the foreground one. */
        if (tty >= 0 && pgid == 0) bzsys_set_foreground(tty, getpgrp());
        errno = err;
        pid = -1;
        goto fail;
    }
    close(er);
    free(av);
    free(high);
    if (!inherit_env) free(ev);
    return pid;

fail:
    saved = errno;
    if (er >= 0) close(er);
    if (ew >= 0) close(ew);
    free(av);
    free(high);
    if (!inherit_env) free(ev);
    errno = saved;
    return -1;
}

/* Returns the pid, or 0 if `nohang` and nothing changed.
 * kind: 0 exited, 1 killed, 2 stopped, 3 continued. value: exit status or signal number. */
int bzsys_wait(int pid, int nohang, int *kind, int *value) {
    int st = 0;
    int got = waitpid(pid, &st, WUNTRACED | WCONTINUED | (nohang ? WNOHANG : 0));
    if (got <= 0) return got;
    if (WIFEXITED(st)) {
        *kind = 0;
        *value = WEXITSTATUS(st);
    } else if (WIFSIGNALED(st)) {
        *kind = 1;
        *value = WTERMSIG(st);
    } else if (WIFSTOPPED(st)) {
        *kind = 2;
        *value = WSTOPSIG(st);
    } else {
        *kind = 3;
        *value = SIGCONT;
    }
    return got;
}

/* ---- terminal ---- */

/* Works from a background group too: SIGTTOU is blocked for the call. */
int bzsys_set_foreground(int tty, int pgid) {
    sigset_t block, old;
    sigemptyset(&block);
    sigaddset(&block, SIGTTOU);
    sigprocmask(SIG_BLOCK, &block, &old);
    int rc = tcsetpgrp(tty, pgid);
    int saved = errno;
    sigprocmask(SIG_SETMASK, &old, NULL);
    errno = saved;
    return rc;
}

static int set_attrs(int tty, const struct termios *t) {
    sigset_t block, old;
    sigemptyset(&block);
    sigaddset(&block, SIGTTOU);
    sigprocmask(SIG_BLOCK, &block, &old);
    int rc;
    do {
        rc = tcsetattr(tty, TCSADRAIN, t);
    } while (rc != 0 && errno == EINTR);
    int saved = errno;
    sigprocmask(SIG_SETMASK, &old, NULL);
    errno = saved;
    return rc;
}

int bzsys_tty_save(int tty, uint8_t *buf, size_t len) {
    struct termios t;
    if (len < sizeof t) {
        errno = EINVAL;
        return -1;
    }
    if (tcgetattr(tty, &t) != 0) return -1;
    memcpy(buf, &t, sizeof t);
    return 0;
}

int bzsys_tty_make_usable(uint8_t *buf, size_t len) {
    struct termios t;
    if (len < sizeof t) {
        errno = EINVAL;
        return -1;
    }
    memcpy(&t, buf, sizeof t);
    t.c_lflag |= ICANON | ECHO;
#ifdef FLUSHO
    t.c_lflag &= (tcflag_t)~FLUSHO;
#endif
    memcpy(buf, &t, sizeof t);
    return 0;
}

int bzsys_tty_restore(int tty, const uint8_t *buf, size_t len) {
    struct termios t;
    if (len < sizeof t) {
        errno = EINVAL;
        return -1;
    }
    memcpy(&t, buf, sizeof t);
    return set_attrs(tty, &t);
}

/* Line-editor mode: no echo, no line buffering, no keyboard signals. Output processing stays on. */
int bzsys_tty_raw(int tty) {
    struct termios t;
    if (tcgetattr(tty, &t) != 0) return -1;
    t.c_iflag &= (tcflag_t) ~(ICRNL | INLCR | IXON);
    t.c_lflag &= (tcflag_t) ~(ECHO | ICANON | ISIG | IEXTEN);
    t.c_cc[VMIN] = 1;
    t.c_cc[VTIME] = 0;
    return set_attrs(tty, &t);
}

/* For `read`: no line buffering if `by_key`, no echo if `quiet`. The rest stays as it is. */
int bzsys_tty_keys(int tty, int by_key, int quiet) {
    struct termios t;
    if (tcgetattr(tty, &t) != 0) return -1;
    if (by_key) {
        t.c_lflag &= (tcflag_t)~ICANON;
        t.c_cc[VMIN] = 1;
        t.c_cc[VTIME] = 0;
    }
    if (quiet) t.c_lflag &= (tcflag_t)~ECHO;
    return set_attrs(tty, &t);
}

static int reads_and_writes(int fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && (flags & O_ACCMODE) == O_RDWR;
}

/* zsh's `init_io`: the terminal of standard input, of standard output, or /dev/tty. */
int bzsys_tty_open(void) {
    const int flags = O_RDWR | O_NOCTTY | O_CLOEXEC;
    int fd = -1;
    if (isatty(0)) {
        const char *name = ttyname(0);
        if (name != NULL) fd = open(name, flags);
        if (fd < 0 && reads_and_writes(0)) fd = bzsys_dup_high(0);
    }
    if (fd < 0 && isatty(1) && reads_and_writes(1)) fd = bzsys_dup_high(1);
    if (fd < 0) fd = open("/dev/tty", flags);
    return lift(fd);
}

#if defined(TAB3)
#define EXPAND_TABS TAB3
#elif defined(OXTABS)
#define EXPAND_TABS OXTABS
#else
#define EXPAND_TABS XTABS
#endif

/* zsh's `zsetterm`. `out` gets the end-of-file character and whether tabs are expanded. */
int bzsys_tty_edit(int tty, const uint8_t *buf, size_t len, int flow, int *out, size_t n) {
    struct termios t;
    if (len < sizeof t || n < 2) {
        errno = EINVAL;
        return -1;
    }
    memcpy(&t, buf, sizeof t);
    out[0] = t.c_cc[VEOF] == _POSIX_VDISABLE ? 0 : t.c_cc[VEOF];
    out[1] = (t.c_oflag & EXPAND_TABS) == EXPAND_TABS;
    t.c_iflag |= INLCR | ICRNL;
    t.c_lflag &= (tcflag_t) ~(ICANON | ECHO);
#ifdef FLUSHO
    t.c_lflag &= (tcflag_t)~FLUSHO;
#endif
    t.c_oflag &= (tcflag_t)~EXPAND_TABS;
    t.c_oflag |= ONLCR;
    t.c_cc[VQUIT] = t.c_cc[VSUSP] = _POSIX_VDISABLE;
#ifdef VDISCARD
    t.c_cc[VDISCARD] = _POSIX_VDISABLE;
#endif
#ifdef VDSUSP
    t.c_cc[VDSUSP] = _POSIX_VDISABLE;
#endif
#ifdef VLNEXT
    t.c_cc[VLNEXT] = _POSIX_VDISABLE;
#endif
    if (!flow) {
        t.c_iflag &= (tcflag_t)~IXON;
        t.c_cc[VSTART] = t.c_cc[VSTOP] = _POSIX_VDISABLE;
    }
    t.c_cc[VMIN] = 1;
    t.c_cc[VTIME] = 0;
    return set_attrs(tty, &t);
}

int bzsys_share(int fd) { return fcntl(fd, F_SETFD, 0); }

int bzsys_make_blocking(int fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags < 0 ? -1 : fcntl(fd, F_SETFL, flags & ~O_NONBLOCK);
}

/* How many typed bytes nobody has read yet. */
int bzsys_waiting_bytes(int tty) {
    int n = 0;
    return ioctl(tty, FIONREAD, &n) == 0 ? n : 0;
}

int bzsys_tty_size(int tty, int *rows, int *cols) {
    struct winsize ws;
    if (ioctl(tty, TIOCGWINSZ, &ws) != 0) return -1;
    *rows = ws.ws_row;
    *cols = ws.ws_col;
    return 0;
}

#ifdef __APPLE__
#define MTIME(sb) ((sb).st_mtimespec)
#define ATIME(sb) ((sb).st_atimespec)
#else
#define MTIME(sb) ((sb).st_mtim)
#define ATIME(sb) ((sb).st_atim)
#endif

/* See `look_at` in bzsys.blood for the order. */
int bzsys_look_at(const char *path, int follow, int64_t *out, size_t n) {
    struct stat sb;
    if (n < 8) {
        errno = EINVAL;
        return -1;
    }
    if ((follow ? stat(path, &sb) : lstat(path, &sb)) != 0) return -1;
    out[0] = (int64_t)sb.st_mode;
    out[1] = (int64_t)sb.st_size;
    out[2] = (int64_t)sb.st_dev;
    out[3] = (int64_t)sb.st_ino;
    out[4] = (int64_t)sb.st_uid;
    out[5] = (int64_t)sb.st_gid;
    out[6] = (int64_t)MTIME(sb).tv_sec * 1000000000 + MTIME(sb).tv_nsec;
    out[7] = (int64_t)ATIME(sb).tv_sec * 1000000000 + ATIME(sb).tv_nsec;
    return 0;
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

uint32_t bzsys_euid(void) { return (uint32_t)geteuid(); }
uint32_t bzsys_egid(void) { return (uint32_t)getegid(); }

int bzsys_chdir(const char *path) { return chdir(path); }
int bzsys_umask(int mask) { return (int)umask((mode_t)mask); }

int bzsys_ready(int fd, int64_t ms) {
    struct pollfd p = {.fd = fd, .events = POLLIN};
    return poll(&p, 1, ms < 0 ? -1 : ms > INT32_MAX ? INT32_MAX : (int)ms);
}

#ifdef __APPLE__
/* poll() on macOS may refuse terminal devices that select() takes. */
static int wait_select(const int *fds, size_t n, int *found, int ms) {
    fd_set in;
    int top = -1, count = 0;
    struct timeval tv = {.tv_sec = ms / 1000, .tv_usec = (ms % 1000) * 1000};
    FD_ZERO(&in);
    for (size_t i = 0; i < n; i++) {
        found[i] = 0;
        if (fds[i] < 0 || fds[i] >= FD_SETSIZE) continue;
        FD_SET(fds[i], &in);
        if (fds[i] > top) top = fds[i];
    }
    if (select(top + 1, &in, NULL, NULL, ms < 0 ? NULL : &tv) < 0) return -1;
    for (size_t i = 0; i < n; i++)
        if (fds[i] >= 0 && fds[i] < FD_SETSIZE && FD_ISSET(fds[i], &in)) {
            found[i] = 1;
            count++;
        }
    return count;
}
#endif

int bzsys_wait_any(const int *fds, size_t n, int *found, size_t room, int64_t ms) {
    struct pollfd few[16], *p = few;
    int wait = ms < 0 ? -1 : ms > INT32_MAX ? INT32_MAX : (int)ms;
    if (room < n) {
        errno = EINVAL;
        return -1;
    }
    if (n > 16 && !(p = calloc(n, sizeof *p))) return -1;
    for (size_t i = 0; i < n; i++) p[i] = (struct pollfd){.fd = fds[i], .events = POLLIN};
    int rc = poll(p, (nfds_t)n, wait);
    int saved = errno, refused = 0;
    for (size_t i = 0; i < n; i++) {
        int r = rc > 0 ? p[i].revents : 0;
        found[i] = (r & POLLIN ? 1 : 0) | (r & POLLERR ? 2 : 0) | (r & POLLHUP ? 4 : 0) | (r & POLLNVAL ? 8 : 0);
        if ((r & POLLNVAL) && fcntl(fds[i], F_GETFD) >= 0) refused = 1;
    }
    if (p != few) free(p);
#ifdef __APPLE__
    if (refused) return wait_select(fds, n, found, wait);
#else
    (void)refused;
#endif
    errno = saved;
    return rc;
}

int bzsys_local_now(int64_t *out, size_t n) {
    struct timespec ts;
    struct tm tm;
    if (n < 9) {
        errno = EINVAL;
        return -1;
    }
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0) return -1;
    tzset();
    if (!localtime_r(&ts.tv_sec, &tm)) return -1;
    out[0] = (int64_t)ts.tv_sec;
    out[1] = (int64_t)ts.tv_nsec;
    out[2] = (int64_t)tm.tm_year + 1900;
    out[3] = tm.tm_mon;
    out[4] = tm.tm_mday;
    out[5] = tm.tm_hour;
    out[6] = tm.tm_min;
    out[7] = tm.tm_sec;
    out[8] = tm.tm_wday;
    return 0;
}

int64_t bzsys_time_text(int64_t seconds, const char *format, char *buf, size_t len) {
    time_t t = (time_t)seconds;
    struct tm tm;
    if (len == 0 || !localtime_r(&t, &tm)) return 0;
    bzsys_need_locale();
    return (int64_t)strftime(buf, len, format, &tm);
}

/* The next three give the length, 0 if there is no answer. */
static int64_t bz_copy(char *buf, size_t len, const char *s) {
    size_t n = s ? strlen(s) : 0;
    if (n > len) n = 0;
    if (n) memcpy(buf, s, n);
    return (int64_t)n;
}

int64_t bzsys_host_name(char *buf, size_t len) {
    if (len == 0 || gethostname(buf, len) != 0) return 0;
    buf[len - 1] = 0;
    return (int64_t)strlen(buf);
}

int64_t bzsys_user_name(char *buf, size_t len) {
    struct passwd *p = getpwuid(getuid());
    return bz_copy(buf, len, p ? p->pw_name : NULL);
}

int64_t bzsys_user_home(const char *name, char *buf, size_t len) {
    struct passwd *p = getpwnam(name);
    return bz_copy(buf, len, p ? p->pw_dir : NULL);
}

int64_t bzsys_tty_name(char *buf, size_t len) {
    for (int fd = 0; fd < 3; fd++) {
        const char *name = isatty(fd) ? ttyname(fd) : NULL;
        if (name) return bz_copy(buf, len, name);
    }
    return 0;
}
