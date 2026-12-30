/* C half of `regex.blood`: the system's regular expressions. */
#include <regex.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

void bzsys_need_locale(void); /* in dirs.c */

/* Matches `text` against the extended expression `re`. Puts the start and end of the match and then
 * of each group in `out`, -1 for a group that took no part. Returns the number of these pairs, 0 if
 * nothing matched, -1 if `re` is wrong and -2 if matching failed. Then `msg` has the reason, ending in
 * NUL. */
int64_t bzsys_regex(const char *re, const char *text, int any_case, int64_t *out, size_t n, char *msg, size_t m) {
    enum { FEW = 16 };
    regmatch_t few[FEW], *found = few;
    regex_t r;
    bzsys_need_locale();
    int rc = regcomp(&r, re, REG_EXTENDED | (any_case ? REG_ICASE : 0));
    if (rc != 0) {
        regerror(rc, &r, msg, m);
        return -1;
    }
    size_t pairs = r.re_nsub + 1;
    int64_t got;
    if (pairs > n / 2 || (pairs > FEW && !(found = calloc(pairs, sizeof *found)))) {
        snprintf(msg, m, "out of memory");
        regfree(&r);
        return -2;
    }
    rc = regexec(&r, text, pairs, found, 0);
    if (rc == 0) {
        for (size_t i = 0; i < pairs; i++) {
            out[2 * i] = (int64_t)found[i].rm_so;
            out[2 * i + 1] = (int64_t)found[i].rm_eo;
        }
        got = (int64_t)pairs;
    } else if (rc == REG_NOMATCH) {
        got = 0;
    } else {
        regerror(rc, &r, msg, m);
        got = -2;
    }
    if (found != few) free(found);
    regfree(&r);
    return got;
}
