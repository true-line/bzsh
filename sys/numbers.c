/* Nothing here runs. It stops the build if a system's headers disagree with the numbers that
 * the Blood files of this package give it. */

#define _GNU_SOURCE
#define _DARWIN_C_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <locale.h>
#include <poll.h>
#include <regex.h>
#include <signal.h>
#include <stddef.h>
#include <netinet/in.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define SAME(name, value) _Static_assert((name) == (value), #name)
#define AT(field, value) _Static_assert(offsetof(struct termios, field) == (value), #field)

#ifdef __APPLE__
#define EITHER(linux_value, mac_value) mac_value
#else
#define EITHER(linux_value, mac_value) linux_value
#endif

AT(c_iflag, 0);
AT(c_oflag, EITHER(4, 8));
AT(c_lflag, EITHER(12, 24));
AT(c_cc, EITHER(17, 32));
_Static_assert(sizeof(struct termios) <= 72, "termios");
_Static_assert(sizeof(tcflag_t) == EITHER(4, 8), "tcflag_t");

SAME(INLCR, 0x40);
SAME(ICRNL, 0x100);
SAME(IXON, EITHER(0x400, 0x200));
SAME(ONLCR, EITHER(4, 2));
SAME(TAB3, EITHER(0x1800, 4));
SAME(ECHO, 8);
SAME(ISIG, EITHER(1, 0x80));
SAME(ICANON, EITHER(2, 0x100));
SAME(IEXTEN, EITHER(0x8000, 0x400));
SAME(FLUSHO, EITHER(0x1000, 0x800000));
SAME(TCSADRAIN, 1);

SAME(VEOF, EITHER(4, 0));
SAME(VQUIT, EITHER(1, 9));
SAME(VSUSP, 10);
SAME(VSTART, EITHER(8, 12));
SAME(VSTOP, EITHER(9, 13));
SAME(VLNEXT, EITHER(15, 14));
SAME(VDISCARD, EITHER(13, 15));
SAME(VMIN, EITHER(6, 16));
SAME(VTIME, EITHER(5, 17));
SAME(_POSIX_VDISABLE, EITHER(0, 0xff));
#ifdef __APPLE__
SAME(VDSUSP, 11);
_Static_assert(sizeof(fd_set) == 128 && FD_SETSIZE == 1024, "fd_set");
_Static_assert(sizeof(struct timeval) == 16 && offsetof(struct timeval, tv_usec) == 8, "timeval");
#endif

_Static_assert(sizeof(sigset_t) <= 128, "sigset_t");
SAME(SIGTTOU, 22);
_Static_assert(offsetof(struct winsize, ws_row) == 0 && offsetof(struct winsize, ws_col) == 2, "winsize");
SAME(POLLIN, 1);
SAME(POLLPRI, 2);
SAME(POLLOUT, 4);
SAME(POLLERR, 8);
SAME(POLLHUP, 16);
SAME(POLLNVAL, 32);

/* Signals, in the order of the names in children.blood. */
#define ORDER(a, b, c, d) _Static_assert((a) + 1 == (b) && (b) + 1 == (c) && (c) + 1 == (d), #a)
SAME(SIGHUP, 1);
ORDER(SIGHUP, SIGINT, SIGQUIT, SIGILL);
#ifdef __APPLE__
ORDER(SIGILL, SIGTRAP, SIGABRT, SIGEMT);
ORDER(SIGEMT, SIGFPE, SIGKILL, SIGBUS);
ORDER(SIGBUS, SIGSEGV, SIGSYS, SIGPIPE);
ORDER(SIGPIPE, SIGALRM, SIGTERM, SIGURG);
ORDER(SIGURG, SIGSTOP, SIGTSTP, SIGCONT);
ORDER(SIGCONT, SIGCHLD, SIGTTIN, SIGTTOU);
ORDER(SIGTTOU, SIGIO, SIGXCPU, SIGXFSZ);
ORDER(SIGXFSZ, SIGVTALRM, SIGPROF, SIGWINCH);
ORDER(SIGWINCH, SIGINFO, SIGUSR1, SIGUSR2);
#else
ORDER(SIGILL, SIGTRAP, SIGABRT, SIGBUS);
ORDER(SIGBUS, SIGFPE, SIGKILL, SIGUSR1);
ORDER(SIGUSR1, SIGSEGV, SIGUSR2, SIGPIPE);
ORDER(SIGPIPE, SIGALRM, SIGTERM, SIGSTKFLT);
ORDER(SIGSTKFLT, SIGCHLD, SIGCONT, SIGSTOP);
ORDER(SIGSTOP, SIGTSTP, SIGTTIN, SIGTTOU);
ORDER(SIGTTOU, SIGURG, SIGXCPU, SIGXFSZ);
ORDER(SIGXFSZ, SIGVTALRM, SIGPROF, SIGWINCH);
ORDER(SIGWINCH, SIGPOLL, SIGPWR, SIGSYS);
SAME(SIGIO, SIGPOLL);
#endif

#ifdef __APPLE__
/* The one in the header takes an address, which a constant doesn't have. */
#undef _W_INT
#define _W_INT(status) (status)
#endif
SAME(WNOHANG, 1);
SAME(WUNTRACED, 2);
SAME(WCONTINUED, EITHER(8, 16));
_Static_assert(WIFCONTINUED(EITHER(0xffff, 0x137f)) && !WIFSTOPPED(EITHER(0xffff, 0x137f)), "continued");
_Static_assert(WIFSTOPPED(0x127f) && WSTOPSIG(0x127f) == 0x12, "stopped");
_Static_assert(WIFSIGNALED(0x8b) && WTERMSIG(0x8b) == 11 && WCOREDUMP(0x8b) && !WCOREDUMP(0x0b), "killed");
_Static_assert(WIFEXITED(0x0300) && WEXITSTATUS(0x0300) == 3, "exited");
SAME(_SC_CHILD_MAX, EITHER(1, 2));

SAME(RUSAGE_SELF, 0);
SAME(RUSAGE_CHILDREN, -1);
_Static_assert(sizeof(struct rusage) == 144 && offsetof(struct rusage, ru_stime) == 16, "rusage");
_Static_assert(offsetof(struct rusage, ru_maxrss) == 32 && offsetof(struct rusage, ru_minflt) == 64, "rusage");
_Static_assert(offsetof(struct rusage, ru_nswap) == 80 && offsetof(struct rusage, ru_msgsnd) == 104, "rusage");
_Static_assert(offsetof(struct rusage, ru_nsignals) == 120 && offsetof(struct rusage, ru_nivcsw) == 136, "rusage");

SAME(SO_OOBINLINE, EITHER(10, 0x100));
_Static_assert(offsetof(struct sockaddr, sa_family) == EITHER(0, 1), "family");
_Static_assert(offsetof(struct sockaddr_un, sun_path) == 2, "sun_path");
_Static_assert(sizeof((struct sockaddr_un *)0)->sun_path == EITHER(108, 104), "sun_path");
_Static_assert(sizeof(struct sockaddr_in) == 16 && offsetof(struct sockaddr_in, sin_port) == 2, "sockaddr_in");
_Static_assert(offsetof(struct sockaddr_in, sin_addr) == 4, "sockaddr_in");

/* `struct tm`, as bzsys.blood takes it apart. */
#define TIME(field, value) _Static_assert(offsetof(struct tm, field) == (value), #field)
TIME(tm_sec, 0);
TIME(tm_min, 4);
TIME(tm_hour, 8);
TIME(tm_mday, 12);
TIME(tm_mon, 16);
TIME(tm_year, 20);
TIME(tm_wday, 24);
_Static_assert(sizeof(struct tm) == 56 && sizeof(time_t) == 8, "tm");
SAME(LC_TIME, EITHER(2, 5));
SAME(EOVERFLOW, EITHER(75, 84));
_Static_assert(offsetof(struct utsname, release) == 2 * EITHER(65, 256), "release");
_Static_assert(offsetof(struct utsname, machine) == 4 * EITHER(65, 256), "machine");
_Static_assert(sizeof(struct utsname) <= 6 * EITHER(65, 256), "utsname");

/* Limits, in the order of `LIMIT_KINDS` in modules.blood. */
SAME(RLIMIT_CPU, 0);
ORDER(RLIMIT_CPU, RLIMIT_FSIZE, RLIMIT_DATA, RLIMIT_STACK);
SAME(RLIMIT_CORE, 4);
#ifdef __APPLE__
ORDER(RLIMIT_CORE, RLIMIT_AS, RLIMIT_MEMLOCK, RLIMIT_NPROC);
SAME(RLIMIT_NOFILE, 8);
SAME(RLIM_NLIMITS, 9);
#else
ORDER(RLIMIT_CORE, RLIMIT_RSS, RLIMIT_NPROC, RLIMIT_NOFILE);
ORDER(RLIMIT_NOFILE, RLIMIT_MEMLOCK, RLIMIT_AS, RLIMIT_LOCKS);
ORDER(RLIMIT_LOCKS, RLIMIT_SIGPENDING, RLIMIT_MSGQUEUE, RLIMIT_NICE);
ORDER(RLIMIT_NICE, RLIMIT_RTPRIO, RLIMIT_RTTIME, 16);
#endif

/* Regular expressions, as regex.blood reads them, and the pseudo terminals of pty.blood. */
_Static_assert(sizeof(regex_t) <= 64 && offsetof(regex_t, re_nsub) == EITHER(48, 8), "regex_t");
_Static_assert(sizeof(regmatch_t) == EITHER(8, 16) && offsetof(regmatch_t, rm_eo) == EITHER(4, 8), "regmatch_t");
SAME(REG_EXTENDED, 1);
SAME(REG_ICASE, 2);
SAME(REG_NOMATCH, 1);
SAME(F_DUPFD_CLOEXEC, EITHER(1030, 67));
SAME(TIOCSWINSZ, EITHER(0x5414, 0x80087467));
SAME(TIOCSCTTY, EITHER(0x540e, 0x20007461));
