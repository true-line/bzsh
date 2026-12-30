/* C half of `pcre.blood`: Perl's regular expressions. The library is only opened when a script needs
 * it: PCRE2, or on macOS the PCRE that comes with the system, which its own zsh uses. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* As in `pcre.blood`. */
enum { ANCHORED = 1, ANY_CASE = 2, MULTILINE = 4, EXTENDED = 8, DOT_ALL = 16, UTF = 32 };

/* PCRE 1 keeps its place on the stack; this many levels fit in the usual 8 MB. */
#define MOST_LEVELS 12000

/* From pcre.h, version 8. */
struct extra {
    unsigned long flags;
    void *study_data;
    unsigned long match_limit;
    void *callout_data;
    const unsigned char *tables;
    unsigned long match_limit_recursion;
    unsigned char **mark;
    void *executable_jit;
};
#define EXTRA_MATCH_LIMIT_RECURSION 0x10

static struct {
    void *(*compile)(const char *, int, const char **, int *, const unsigned char *);
    int (*exec)(const void *, const struct extra *, const char *, int, int, int, int *, int);
    int (*fullinfo)(const void *, const struct extra *, int, void *);
    void (**release)(void *);
} one;

/* From pcre2.h, for 8-bit characters. */
static struct {
    void *(*compile)(const uint8_t *, size_t, uint32_t, int *, size_t *, void *);
    int (*match)(const void *, const uint8_t *, size_t, size_t, uint32_t, void *, void *);
    void *(*new_data)(const void *, void *);
    size_t *(*places)(void *);
    void (*free_data)(void *);
    void (*free_code)(void *);
    int (*message)(int, uint8_t *, size_t);
} two;

static int version = -1;

static void *function(void *lib, const char *name, int *ok) {
    void *f = dlsym(lib, name);
    if (!f) *ok = 0;
    return f;
}

static int open_one(const char *path) {
    int ok = 1;
    void *lib = dlopen(path, RTLD_LAZY | RTLD_LOCAL);
    if (!lib) return 0;
    *(void **)&one.compile = function(lib, "pcre_compile", &ok);
    *(void **)&one.exec = function(lib, "pcre_exec", &ok);
    *(void **)&one.fullinfo = function(lib, "pcre_fullinfo", &ok);
    *(void **)&one.release = function(lib, "pcre_free", &ok);
    if (!ok) dlclose(lib);
    return ok;
}

static int open_two(const char *path) {
    int ok = 1;
    void *lib = dlopen(path, RTLD_LAZY | RTLD_LOCAL);
    if (!lib) return 0;
    *(void **)&two.compile = function(lib, "pcre2_compile_8", &ok);
    *(void **)&two.match = function(lib, "pcre2_match_8", &ok);
    *(void **)&two.new_data = function(lib, "pcre2_match_data_create_from_pattern_8", &ok);
    *(void **)&two.places = function(lib, "pcre2_get_ovector_pointer_8", &ok);
    *(void **)&two.free_data = function(lib, "pcre2_match_data_free_8", &ok);
    *(void **)&two.free_code = function(lib, "pcre2_code_free_8", &ok);
    *(void **)&two.message = function(lib, "pcre2_get_error_message_8", &ok);
    if (!ok) dlclose(lib);
    return ok;
}

/* The version of the library, or 0 if there is none. */
int bzsys_pcre_version(void) {
    if (version >= 0) return version;
#ifdef __APPLE__
    if (open_one("/usr/lib/libpcre.0.dylib")) return version = 1;
    if (open_two("/opt/homebrew/lib/libpcre2-8.0.dylib") || open_two("/usr/local/lib/libpcre2-8.0.dylib")) return version = 2;
#else
    if (open_two("libpcre2-8.so.0")) return version = 2;
    if (open_one("libpcre.so.3") || open_one("libpcre.so.1")) return version = 1;
#endif
    return version = 0;
}

/* Expressions that are ready: 0 is that of `pcre_compile`, and 1 the last one of `[[ ]]`. */
static struct {
    void *code;
    char *text;
    int how;
    int groups;
} kept[2];

static void release(int slot) {
    if (kept[slot].code && version == 1) (*one.release)(kept[slot].code);
    if (kept[slot].code && version == 2) two.free_code(kept[slot].code);
    free(kept[slot].text);
    memset(&kept[slot], 0, sizeof *kept);
}

/* 0 without an expression in this place, or else at least one more than it has groups. */
int bzsys_pcre_ready(int slot) { return kept[slot & 1].code ? kept[slot & 1].groups + 1 : 0; }

/* Gives 0, or -1 with the reason in `msg`, which ends in NUL. */
int bzsys_pcre_compile(int slot, const char *re, int how, char *msg, size_t m) {
    slot &= 1;
    if (kept[slot].code && kept[slot].how == how && !strcmp(kept[slot].text, re)) return 0;
    release(slot);
    if (!(kept[slot].text = strdup(re)) || !bzsys_pcre_version()) {
        snprintf(msg, m, "out of memory");
        return -1;
    }
    kept[slot].how = how;
    if (version == 1) {
        const char *why = "";
        int where;
        int o = (how & ANCHORED ? 0x10 : 0) | (how & ANY_CASE ? 1 : 0) | (how & MULTILINE ? 2 : 0) |
                (how & EXTENDED ? 8 : 0) | (how & DOT_ALL ? 4 : 0) | (how & UTF ? 0x800 : 0);
        kept[slot].code = one.compile(re, o, &why, &where, NULL);
        if (!kept[slot].code) {
            snprintf(msg, m, "%s", why);
            return -1;
        }
        if (one.fullinfo(kept[slot].code, NULL, 2, &kept[slot].groups) != 0) kept[slot].groups = 0;
        return 0;
    }
    int code;
    size_t where;
    uint32_t o = (how & ANCHORED ? 0x80000000u : 0) | (how & ANY_CASE ? 8 : 0) | (how & MULTILINE ? 0x400 : 0) |
                 (how & EXTENDED ? 0x80 : 0) | (how & DOT_ALL ? 0x20 : 0) | (how & UTF ? 0x80000 : 0);
    kept[slot].code = two.compile((const uint8_t *)re, strlen(re), o, &code, &where, NULL);
    if (!kept[slot].code) {
        if (two.message(code, (uint8_t *)msg, m) < 0) snprintf(msg, m, "error %d", code);
        return -1;
    }
    /* No expression has more groups than parentheses. */
    for (const char *p = re; (p = strchr(p, '(')); ++p) kept[slot].groups++;
    return 0;
}

/* The numbers that version 1 has for errors, as zsh shows them. */
static int old_error(int e) {
    if (e <= -3 && e >= -23) return -10; /* bad UTF-8 */
    switch (e) {
    case -1: return -1;
    case -33: return -24; /* bad offset */
    case -36: return -11; /* offset inside a character */
    case -47: return -8;  /* too many steps */
    case -48: return -6;  /* out of memory */
    case -53: return -21; /* too deep */
    case -63: return -21;
    default: return -14;
    }
}

/* Puts the start and end of the match and then of each group in `out`, up to the last group that took
 * part, and -1 for one that didn't. Returns the number of these pairs, or version 1's error, which is
 * -1 if nothing matched. */
int64_t bzsys_pcre_match(int slot, const char *text, size_t len, int64_t start, int64_t *out, size_t n) {
    slot &= 1;
    if (!kept[slot].code || start < 0) return -2;
    if (version == 1) {
        if (len > INT32_MAX || start > INT32_MAX) return -24;
        size_t size = ((size_t)kept[slot].groups + 1) * 3;
        int *found = calloc(size, sizeof *found);
        if (!found) return -6;
        struct extra x = {.flags = EXTRA_MATCH_LIMIT_RECURSION, .match_limit_recursion = MOST_LEVELS};
        int r = one.exec(kept[slot].code, &x, len ? text : "", (int)len, (int)start, 0, found, (int)size);
        if (r > 0 && (size_t)r > n / 2) r = -6;
        for (int i = 0; i < 2 * r; ++i) out[i] = found[i];
        free(found);
        return r;
    }
    void *data = two.new_data(kept[slot].code, NULL);
    if (!data) return -6;
    int r = two.match(kept[slot].code, (const uint8_t *)(len ? text : ""), len, (size_t)start, 0, data, NULL);
    if (r > 0 && (size_t)r > n / 2) r = -48;
    const size_t *found = two.places(data);
    for (int i = 0; i < 2 * r; ++i) out[i] = found[i] == ~(size_t)0 ? -1 : (int64_t)found[i];
    two.free_data(data);
    return r < 0 ? old_error(r) : r;
}
