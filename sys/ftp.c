/* C half of `ftp.blood`: connections with a time limit, to IPv4 and IPv6 hosts. Addresses are text. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _GNU_SOURCE
#endif
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/ip.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int bzsys_dup_high(int fd);

/* Out of the way of scripts, closed in programs, and no signal when the other end is gone. */
static int settle(int fd) {
    if (fd < 0) return -1;
    int high = bzsys_dup_high(fd), saved = errno, on = 1;
    close(fd);
    errno = saved;
#ifdef SO_NOSIGPIPE
    if (high >= 0) setsockopt(high, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
#endif
    (void)on;
    return high;
}

static int no_wait(int fd, int on) {
    int flags = fcntl(fd, F_GETFL);
    return flags < 0 ? -1 : fcntl(fd, F_SETFL, on ? flags | O_NONBLOCK : flags & ~O_NONBLOCK);
}

static int text_of(const struct sockaddr_storage *a, socklen_t len, uint8_t *out, size_t n) {
    if (n == 0) return -1;
    out[0] = 0;
    return getnameinfo((const struct sockaddr *)a, len, (char *)out, (socklen_t)n, NULL, 0, NI_NUMERICHOST) == 0 ? 0 : -1;
}

static int port_in(const struct sockaddr_storage *a) {
    return ntohs(a->ss_family == AF_INET6 ? ((const struct sockaddr_in6 *)a)->sin6_port : ((const struct sockaddr_in *)a)->sin_port);
}

/* The addresses of a host, each followed by NUL. `real` gets its proper name. Returns the length. */
int64_t bzsys_ftp_hosts(const char *name, int six, uint8_t *out, size_t n, uint8_t *real, size_t m) {
    struct addrinfo how, *all = NULL;
    size_t used = 0;
    memset(&how, 0, sizeof how);
    how.ai_family = six ? AF_INET6 : AF_INET;
    how.ai_socktype = SOCK_STREAM;
    how.ai_flags = AI_CANONNAME;
    if (m > 0) real[0] = 0;
    if (getaddrinfo(name, NULL, &how, &all) != 0) return 0;
    if (all && all->ai_canonname && m > 0) snprintf((char *)real, m, "%s", all->ai_canonname);
    for (struct addrinfo *a = all; a; a = a->ai_next) {
        char text[NI_MAXHOST];
        if (getnameinfo(a->ai_addr, a->ai_addrlen, text, sizeof text, NULL, 0, NI_NUMERICHOST) != 0) continue;
        size_t len = strlen(text) + 1;
        if (used + len > n) break;
        memcpy(out + used, text, len);
        used += len;
    }
    freeaddrinfo(all);
    return (int64_t)used;
}

/* Begins to connect. `bzsys_ftp_dialed` waits for the end. */
int bzsys_ftp_dial(const char *addr, int port) {
    struct addrinfo how, *a = NULL;
    char service[16];
    memset(&how, 0, sizeof how);
    how.ai_socktype = SOCK_STREAM;
    how.ai_flags = AI_NUMERICHOST | AI_NUMERICSERV;
    snprintf(service, sizeof service, "%d", port);
    if (getaddrinfo(addr, service, &how, &a) != 0) {
        errno = EINVAL;
        return -1;
    }
    int fd = settle(socket(a->ai_family, SOCK_STREAM, 0));
    if (fd >= 0 && (no_wait(fd, 1) != 0 || (connect(fd, a->ai_addr, a->ai_addrlen) != 0 && errno != EINPROGRESS && errno != EINTR))) {
        int saved = errno;
        close(fd);
        errno = saved;
        fd = -1;
    }
    freeaddrinfo(a);
    return fd;
}

/* 1 when it is connected, 0 if that takes longer than `ms`. */
int bzsys_ftp_dialed(int fd, int64_t ms) {
    struct pollfd p = {.fd = fd, .events = POLLOUT};
    int code = 0, got = poll(&p, 1, (int)ms);
    socklen_t n = sizeof code;
    if (got <= 0) return got;
    if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &code, &n) != 0) return -1;
    if (code != 0) {
        errno = code;
        return -1;
    }
    return no_wait(fd, 0) != 0 ? -1 : 1;
}

/* Who is at an end of a connection: at the other one, or here. Returns the port. */
int bzsys_ftp_end(int fd, int other, uint8_t *out, size_t n) {
    struct sockaddr_storage a;
    socklen_t len = sizeof a;
    memset(&a, 0, sizeof a);
    if ((other ? getpeername : getsockname)(fd, (struct sockaddr *)&a, &len) != 0) return -1;
    return text_of(&a, len, out, n) != 0 ? -1 : port_in(&a);
}

/* Listens on a new port at the address that `control` has here. `step` tells what went wrong. */
int bzsys_ftp_serve(int control, int64_t *step, size_t steps) {
    struct sockaddr_storage a;
    socklen_t len = sizeof a;
    memset(&a, 0, sizeof a);
    if (steps < 1) return -1;
    step[0] = 1;
    if (getsockname(control, (struct sockaddr *)&a, &len) != 0) return -1;
    step[0] = 2;
    int fd = settle(socket(a.ss_family, SOCK_STREAM, 0));
    if (fd < 0) return -1;
    if (a.ss_family == AF_INET6) ((struct sockaddr_in6 *)&a)->sin6_port = 0;
    else ((struct sockaddr_in *)&a)->sin_port = 0;
    step[0] = 3;
    if (bind(fd, (struct sockaddr *)&a, len) == 0) {
        step[0] = 4;
        if (listen(fd, 8) == 0 && no_wait(fd, 1) == 0) return fd;
    }
    int saved = errno;
    close(fd);
    errno = saved;
    return -1;
}

static int same_host(const struct sockaddr_storage *a, const struct sockaddr_storage *b) {
    if (a->ss_family != b->ss_family) return 0;
    if (a->ss_family == AF_INET6)
        return memcmp(&((const struct sockaddr_in6 *)a)->sin6_addr, &((const struct sockaddr_in6 *)b)->sin6_addr, sizeof(struct in6_addr)) == 0;
    return ((const struct sockaddr_in *)a)->sin_addr.s_addr == ((const struct sockaddr_in *)b)->sin_addr.s_addr;
}

/* Takes a connection from the host that `control` is connected to. Turns others away with EAGAIN. */
int bzsys_ftp_accept(int fd, int control) {
    struct sockaddr_storage a, b;
    socklen_t n = sizeof a, m = sizeof b;
    memset(&a, 0, sizeof a);
    memset(&b, 0, sizeof b);
    if (getpeername(control, (struct sockaddr *)&b, &m) != 0) return -1;
    int got = accept(fd, (struct sockaddr *)&a, &n);
    if (got < 0) return -1;
    if (!same_host(&a, &b)) {
        close(got);
        errno = EAGAIN;
        return -1;
    }
    got = settle(got);
    if (got >= 0) no_wait(got, 0);
    return got;
}

/* Options for the control connection or, with `data`, for a transfer. They may fail. */
void bzsys_ftp_tune(int fd, int data) {
    int on = 1, tos = data ? IPTOS_THROUGHPUT : IPTOS_LOWDELAY;
    struct linger wait = {.l_onoff = 1, .l_linger = 120};
    if (data) setsockopt(fd, SOL_SOCKET, SO_LINGER, &wait, sizeof wait);
    else setsockopt(fd, SOL_SOCKET, SO_OOBINLINE, &on, sizeof on);
    setsockopt(fd, IPPROTO_IP, IP_TOS, &tos, sizeof tos);
}

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

/* Sends what fits. Fails with ETIMEDOUT if nothing does within `ms`; -1 waits for ever. */
int64_t bzsys_ftp_send(int fd, const uint8_t *data, size_t n, int64_t ms, int urgent) {
    for (;;) {
        ssize_t got = send(fd, data, n, MSG_DONTWAIT | MSG_NOSIGNAL | (urgent ? MSG_OOB : 0));
        if (got >= 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != ENOBUFS)) return got;
        struct pollfd p = {.fd = fd, .events = POLLOUT};
        int ready = poll(&p, 1, (int)ms);
        if (ready < 0) return -1;
        if (ready == 0) {
            errno = ETIMEDOUT;
            return -1;
        }
    }
}

/* Takes what has arrived, but nothing after the end of a line. */
int64_t bzsys_ftp_line(int fd, uint8_t *out, size_t n) {
    ssize_t got = recv(fd, out, n, MSG_PEEK);
    if (got <= 0) return got;
    uint8_t *end = memchr(out, '\n', (size_t)got);
    return recv(fd, out, end ? (size_t)(end - out) + 1 : (size_t)got, 0);
}
