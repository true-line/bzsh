/* C half of `net.blood`: sockets, for zsh/net/socket and zsh/net/tcp. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _GNU_SOURCE
#endif
#include <arpa/inet.h>
#include <errno.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static int unix_name(struct sockaddr_un *a, const char *path) {
    memset(a, 0, sizeof *a);
    a->sun_family = AF_UNIX;
    if (strlen(path) >= sizeof a->sun_path) {
        errno = ENAMETOOLONG;
        return -1;
    }
    strcpy(a->sun_path, path);
    return 0;
}

static struct sockaddr_in inet_name(int64_t addr, int port) {
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons((uint16_t)port);
    a.sin_addr.s_addr = htonl((uint32_t)addr);
    return a;
}

int bzsys_socket(int local) {
    int fd = socket(local ? PF_UNIX : PF_INET, SOCK_STREAM, 0), on = 1;
    if (fd >= 0 && !local) {
        setsockopt(fd, SOL_SOCKET, SO_OOBINLINE, &on, sizeof on);
        /* So that a server can start again at once. */
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    }
    return fd;
}

int bzsys_bind_unix(int fd, const char *path) {
    struct sockaddr_un a;
    return unix_name(&a, path) != 0 ? -1 : bind(fd, (struct sockaddr *)&a, sizeof a);
}

int bzsys_bind_inet(int fd, int64_t addr, int port) {
    struct sockaddr_in a = inet_name(addr, port);
    return bind(fd, (struct sockaddr *)&a, sizeof a);
}

int bzsys_connect_unix(int fd, const char *path) {
    struct sockaddr_un a;
    return unix_name(&a, path) != 0 ? -1 : connect(fd, (struct sockaddr *)&a, sizeof a);
}

int bzsys_connect_inet(int fd, int64_t addr, int port) {
    struct sockaddr_in a = inet_name(addr, port);
    return connect(fd, (struct sockaddr *)&a, sizeof a);
}

/* A signal doesn't stop `connect`, which goes on by itself. This waits for the end. */
int bzsys_connect_end(int fd) {
    struct pollfd p = {.fd = fd, .events = POLLOUT};
    int code = 0;
    socklen_t n = sizeof code;
    if (poll(&p, 1, -1) < 0 || getsockopt(fd, SOL_SOCKET, SO_ERROR, &code, &n) != 0) return -1;
    if (code == 0) return 0;
    errno = code == EINTR ? ECONNABORTED : code;
    return -1;
}

/* Tells where the connection is from: `from` gets an address and a port, or `path` a name. */
int bzsys_accept(int fd, int64_t *from, size_t n, uint8_t *path, size_t m) {
    struct sockaddr_storage a;
    socklen_t len = sizeof a;
    memset(&a, 0, sizeof a);
    int got = accept(fd, (struct sockaddr *)&a, &len);
    if (got < 0) return -1;
    if (m > 0) path[0] = 0;
    if (a.ss_family == AF_INET && n >= 2) {
        struct sockaddr_in *in = (struct sockaddr_in *)&a;
        from[0] = ntohl(in->sin_addr.s_addr);
        from[1] = ntohs(in->sin_port);
    } else if (a.ss_family == AF_UNIX && m > 0) {
        snprintf((char *)path, m, "%.*s", (int)sizeof((struct sockaddr_un *)&a)->sun_path, ((struct sockaddr_un *)&a)->sun_path);
    }
    return got;
}

/* The port of a TCP service, or 0. */
int bzsys_service_port(const char *name) {
    struct servent *s = getservbyname(name, "tcp");
    return s ? ntohs((uint16_t)s->s_port) : 0;
}

/* The IPv4 addresses of a host. Returns how many there are. */
int64_t bzsys_host_addresses(const char *name, int64_t *out, size_t n) {
    struct addrinfo how, *all = NULL;
    memset(&how, 0, sizeof how);
    how.ai_family = AF_INET;
    how.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(name, NULL, &how, &all) != 0) return 0;
    size_t i = 0;
    for (struct addrinfo *a = all; a && i < n; a = a->ai_next)
        if (a->ai_family == AF_INET) out[i++] = ntohl(((struct sockaddr_in *)a->ai_addr)->sin_addr.s_addr);
    freeaddrinfo(all);
    return (int64_t)i;
}

/* The name of a host, or its address in digits. Ends in NUL. */
void bzsys_host_name_of(int64_t addr, uint8_t *out, size_t n) {
    struct sockaddr_in a = inet_name(addr, 0);
    if (n > 0 && getnameinfo((struct sockaddr *)&a, sizeof a, (char *)out, (socklen_t)n, NULL, 0, 0) != 0) out[0] = 0;
}
