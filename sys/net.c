/* C half of `net.blood`: names of hosts and services, for zsh/net/socket and zsh/net/tcp. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _GNU_SOURCE
#endif
#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>

static struct sockaddr_in inet_name(int64_t addr, int port) {
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons((uint16_t)port);
    a.sin_addr.s_addr = htonl((uint32_t)addr);
    return a;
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
