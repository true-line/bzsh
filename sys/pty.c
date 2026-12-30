/* C half of `pty.blood`: pseudo terminals, for zsh/zpty. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

int bzsys_dup_high(int fd);

/* Opens a new one. Gives our end, which programs don't inherit; the name of the other goes to `name`. */
int bzsys_pty_open(uint8_t *name, size_t n) {
    int low = posix_openpt(O_RDWR | O_NOCTTY);
    if (low < 0) return -1;
    int fd = bzsys_dup_high(low), saved = errno;
    close(low);
    if (fd < 0) {
        errno = saved;
        return -1;
    }
    const char *other = NULL;
    if (grantpt(fd) != 0 || unlockpt(fd) != 0 || !(other = ptsname(fd)) ||
        snprintf((char *)name, n, "%s", other) >= (int)n) {
        saved = other ? ENAMETOOLONG : errno;
        close(fd);
        errno = saved;
        return -1;
    }
    return fd;
}

/* In a forked child: starts a session on the terminal `name`, as its input, output and errors.
 * A size of 0 by 0 stays as it is. */
int bzsys_pty_enter(const char *name, int rows, int cols, int echo) {
    if (setsid() < 0) return -1;
    int fd = open(name, O_RDWR | O_NOCTTY);
    if (fd < 0) return -1;
    if (rows > 0 || cols > 0) {
        struct winsize size = {.ws_row = (unsigned short)rows, .ws_col = (unsigned short)cols};
        ioctl(fd, TIOCSWINSZ, &size);
    }
    struct termios mode;
    if (!echo && tcgetattr(fd, &mode) == 0) {
        mode.c_lflag &= ~(tcflag_t)ECHO;
        tcsetattr(fd, TCSADRAIN, &mode);
    }
    ioctl(fd, TIOCSCTTY, 0);
    for (int to = 0; to < 3; to++)
        if (fd != to && dup2(fd, to) < 0) return -1;
    if (fd > 2) close(fd);
    return 0;
}

int bzsys_no_wait(int fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags < 0 ? -1 : fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}
