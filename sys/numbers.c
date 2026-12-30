/* Nothing here runs. It stops the build if a system's headers disagree with the numbers that
 * terminal.blood and waiting.blood give it. */

#define _GNU_SOURCE
#define _DARWIN_C_SOURCE

#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <sys/ioctl.h>
#include <sys/select.h>
#include <sys/time.h>
#include <termios.h>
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
