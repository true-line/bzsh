/* Nothing here runs. It stops the build if a system's headers disagree with the numbers that
 * the Blood files of this package give it. */

#define _GNU_SOURCE
#define _DARWIN_C_SOURCE

#include <errno.h>
#include <locale.h>
#include <netinet/in.h>
#include <regex.h>
#include <stddef.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/utsname.h>
#include <time.h>

#define SAME(name, value) _Static_assert((name) == (value), #name)

#ifdef __APPLE__
#define EITHER(linux_value, mac_value) mac_value
#else
#define EITHER(linux_value, mac_value) linux_value
#endif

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

/* Regular expressions, as regex.blood reads them. */
_Static_assert(sizeof(regex_t) <= 64 && offsetof(regex_t, re_nsub) == EITHER(48, 8), "regex_t");
_Static_assert(sizeof(regmatch_t) == EITHER(8, 16) && offsetof(regmatch_t, rm_eo) == EITHER(4, 8), "regmatch_t");
SAME(REG_EXTENDED, 1);
SAME(REG_ICASE, 2);
SAME(REG_NOMATCH, 1);
