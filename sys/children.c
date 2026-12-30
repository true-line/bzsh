/* C half of `children.blood`: only this can reach the arguments the process was started with. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <stdint.h>
#include <string.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif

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
