/* C half of `files.blood`. Functions return 0 or a value on success, -1 with errno on failure. Paths
 * end in NUL. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static int64_t give(const char *s, char *out, size_t n) {
    size_t len = strlen(s);
    if (len > n) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(out, s, len);
    return (int64_t)len;
}

int64_t bzsys_cwd(char *out, size_t n) {
    char *s = getcwd(NULL, 0);
    if (!s) return -1;
    int64_t len = give(s, out, n);
    free(s);
    return len;
}

int64_t bzsys_real_path(const char *path, char *out, size_t n) {
    char *s = realpath(path, NULL);
    if (!s) return -1;
    int64_t len = give(s, out, n);
    free(s);
    return len;
}
