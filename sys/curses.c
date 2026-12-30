/* C half of `curses.blood`: windows on the terminal, by the ncurses of the system. The library is only
 * opened when a script loads zsh/curses. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#define _XOPEN_SOURCE_EXTENDED 1
#define NCURSES_WIDECHAR 1
#define NCURSES_NOMACROS 1
#else
#define _GNU_SOURCE
#endif
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <wchar.h>
#ifdef __APPLE__
#include <curses.h>
#else
#include <stdbool.h>
/* From ncursesw 6, so that nobody needs its headers to build this. */
typedef unsigned chtype, attr_t, mmask_t;
typedef struct {
    attr_t attr;
    wchar_t chars[5];
    int ext_color;
} cchar_t;
typedef struct {
    short id;
    int x, y, z;
    mmask_t bstate;
} MEVENT;
#define ERR (-1)
#define OK 0
#define KEY_CODE_YES 0400
#define NCURSES_MOUSE_VERSION 2
#define A_CHARTEXT 0xffu
#endif
/* Without its other macros, curses.h has no COLOR_PAIR either. */
#define PAIR_BITS(n) ((chtype)(n) << 8 & 0xff00u)
#define PAIR_OF(a) ((int)(((a) & 0xff00u) >> 8))

void bzsys_need_locale(void); /* in dirs.c */

/* Every window is a `void *` here. */
static struct {
    int (*setupterm)(const char *, int, int *);
    void *(*initscr)(void);
    int (*start_color)(void);
    int (*use_default_colors)(void);
    int (*cbreak)(void);
    int (*noecho)(void);
    int (*endwin)(void);
    bool (*isendwin)(void);
    void *(*newwin)(int, int, int, int);
    void *(*subwin)(void *, int, int, int, int);
    int (*delwin)(void *);
    int (*touchwin)(void *);
    int (*wnoutrefresh)(void *);
    int (*doupdate)(void);
    int (*wrefresh)(void *);
    int (*wmove)(void *, int, int);
    int (*werase)(void *);
    int (*wclear)(void *);
    int (*wclrtoeol)(void *);
    int (*wclrtobot)(void *);
    int (*wborder)(void *, chtype, chtype, chtype, chtype, chtype, chtype, chtype, chtype);
    int (*wcolor_set)(void *, short, void *);
    int (*wattron)(void *, int);
    int (*wattroff)(void *, int);
    int (*wbkgd)(void *, chtype);
    int (*scrollok)(void *, bool);
    int (*wscrl)(void *, int);
    int (*keypad)(void *, bool);
    mmask_t (*mousemask)(mmask_t, mmask_t *);
    int (*mouseinterval)(int);
    int (*getmouse)(MEVENT *);
    void (*wtimeout)(void *, int);
    int (*resize_term)(int, int);
    int (*init_pair)(short, short, short);
    int (*setcchar)(cchar_t *, const wchar_t *, attr_t, short, const void *);
    int (*wadd_wch)(void *, const cchar_t *);
    int (*waddnwstr)(void *, const wchar_t *, int);
    int (*wget_wch)(void *, wint_t *);
    int (*win_wch)(void *, cchar_t *);
    int (*getcchar)(const cchar_t *, wchar_t *, attr_t *, short *, void *);
    chtype (*winch)(void *);
    int (*getcury)(const void *), (*getcurx)(const void *);
    int (*getbegy)(const void *), (*getbegx)(const void *);
    int (*getmaxy)(const void *), (*getmaxx)(const void *);
    int *colors, *pairs;
} nc;

static void *screen;

static void *symbol(void *lib, const char *name, int *ok) {
    void *f = dlsym(lib, name);
    if (!f) *ok = 0;
    return f;
}

/* Whether the system has the library with all we need. */
int bzsys_curses_open(void) {
    static int state = -1;
    if (state >= 0) return state;
#ifdef __APPLE__
    const char *paths[] = {"/usr/lib/libncurses.dylib", "/usr/lib/libncurses.5.4.dylib"};
#else
    const char *paths[] = {"libncursesw.so.6", "libncursesw.so"};
#endif
    state = 0;
    for (size_t i = 0; i < sizeof paths / sizeof *paths && !state; i++) {
        void *lib = dlopen(paths[i], RTLD_LAZY | RTLD_LOCAL);
        int ok = 1;
        if (!lib) continue;
#define GET(name) *(void **)&nc.name = symbol(lib, #name, &ok)
        GET(setupterm); GET(initscr); GET(start_color); GET(use_default_colors); GET(cbreak); GET(noecho);
        GET(endwin); GET(isendwin); GET(newwin); GET(subwin); GET(delwin); GET(touchwin); GET(wnoutrefresh); GET(doupdate);
        GET(wrefresh); GET(wmove); GET(werase); GET(wclear); GET(wclrtoeol); GET(wclrtobot); GET(wborder);
        GET(wcolor_set); GET(wattron); GET(wattroff); GET(wbkgd); GET(scrollok); GET(wscrl); GET(keypad);
        GET(mousemask); GET(mouseinterval); GET(getmouse); GET(wtimeout); GET(resize_term); GET(init_pair);
        GET(setcchar); GET(wadd_wch); GET(waddnwstr); GET(wget_wch); GET(win_wch); GET(getcchar); GET(winch);
        GET(getcury); GET(getcurx); GET(getbegy); GET(getbegx); GET(getmaxy); GET(getmaxx);
#undef GET
        nc.colors = symbol(lib, "COLORS", &ok);
        nc.pairs = symbol(lib, "COLOR_PAIRS", &ok);
        if (ok) state = 1;
        else dlclose(lib);
    }
    return state;
}

/* The library reads `TERM` and others from this process's environment. */
void bzsys_curses_env(const char *name, const char *value, int set) {
    if (set) setenv(name, value, 1);
    else unsetenv(name);
}

/* Takes over the screen. Returns the window for all of it, or 0 where `initscr` would end the shell
 * because it doesn't know the terminal. `has_colors[0]` tells about colors. */
int64_t bzsys_curses_start(int64_t *has_colors, size_t n) {
    int problem = 0;
    const char *term = getenv("TERM");
    bzsys_need_locale();
    if (nc.setupterm(term && *term ? term : "unknown", STDOUT_FILENO, &problem) != OK) return 0;
    screen = nc.initscr();
    if (!screen) return 0;
    int colors = nc.start_color() != ERR;
    if (colors) nc.use_default_colors();
    if (n > 0) has_colors[0] = colors;
    nc.cbreak();
    nc.noecho();
    return (int64_t)(intptr_t)screen;
}

/* As `CursesTask` in `curses.blood`. */
enum {
    NEW, SUB, DELETE, TOUCH, STAGE, UPDATE, REFRESH, MOVE, ERASE, CLEAR, TO_EOL, TO_BOTTOM, BORDER, END,
    COLOR, ATTR_ON, ATTR_OFF, BACKGROUND, SCROLL_OK, SCROLL, KEYPAD, MOUSE, MOUSE_DELAY, TIMEOUT, RESIZE, PAIR,
    COLORS_NOW, PAIRS_NOW, ENDED
};

#if NCURSES_MOUSE_VERSION > 1
#define MOUSE_BITS 5
#define BUTTONS 5
#else
#define MOUSE_BITS 6
#define BUTTONS 4
#endif
/* After the buttons: control, shift, alt and motion. */
#define EXTRA_BIT(k) ((mmask_t)1 << (NCURSES_MOUSE_VERSION > 1 ? 25 : 24) << (k))

/* One call for all that only takes numbers. -1 is a failure; a new window is its address or 0. */
int64_t bzsys_curses_do(int task, int64_t window, int a, int b, int c, int d) {
    void *w = (void *)(intptr_t)window;
    switch (task) {
    case NEW: return (int64_t)(intptr_t)nc.newwin(a, b, c, d);
    case SUB: return (int64_t)(intptr_t)nc.subwin(w, a, b, c, d);
    case DELETE: return nc.delwin(w);
    case TOUCH: return nc.touchwin(w);
    case STAGE: return nc.wnoutrefresh(w);
    case UPDATE: return nc.doupdate();
    case REFRESH: return nc.wrefresh(w);
    case MOVE: return nc.wmove(w, a, b);
    case ERASE: return nc.werase(w);
    case CLEAR: return nc.wclear(w);
    case TO_EOL: return nc.wclrtoeol(w);
    case TO_BOTTOM: return nc.wclrtobot(w);
    case BORDER: return nc.wborder(w, 0, 0, 0, 0, 0, 0, 0, 0);
    case END: return nc.endwin();
    case COLOR: return nc.wcolor_set(w, (short)a, NULL);
    case ATTR_ON: return nc.wattron(w, a);
    case ATTR_OFF: return nc.wattroff(w, a);
    /* `a` has the attributes and the character, `b` the color pair. */
    case BACKGROUND: return nc.wbkgd(w, (chtype)a | PAIR_BITS(b));
    case SCROLL_OK: return nc.scrollok(w, a != 0);
    case SCROLL: return nc.wscrl(w, a);
    case KEYPAD: return nc.keypad(w, a != 0);
    case MOUSE: {
        mmask_t mask = a ? EXTRA_BIT(3) - 1 : 0;
        if (b) mask |= EXTRA_BIT(3);
        return nc.mousemask(mask, NULL) == (mmask_t)ERR ? -1 : 0;
    }
    case MOUSE_DELAY: return nc.mouseinterval(a) == ERR ? -1 : 0;
    case TIMEOUT: nc.wtimeout(w, a); return 0;
    case RESIZE: return nc.resize_term(a, b);
    case PAIR: return a >= SHRT_MAX || a >= *nc.pairs || b != (short)b || c != (short)c ? -1 : nc.init_pair((short)a, (short)b, (short)c);
    case COLORS_NOW: return *nc.colors;
    case PAIRS_NOW: return *nc.pairs;
    case ENDED: return nc.isendwin() ? 1 : 0;
    }
    return -1;
}

/* Adds text at the cursor, or only its first character. Bytes that are no characters are left out. */
int bzsys_curses_add(int64_t window, const uint8_t *text, size_t n, int one) {
    void *w = (void *)(intptr_t)window;
    mbstate_t state;
    wchar_t c;
    memset(&state, 0, sizeof state);
    if (one) {
        cchar_t cell;
        size_t used = mbrtowc(&c, (const char *)text, n, &state);
        if (used == 0 || used > n) return -1;
        wchar_t both[2] = {c, 0};
        return nc.setcchar(&cell, both, 0, 0, NULL) == ERR ? -1 : nc.wadd_wch(w, &cell);
    }
    wchar_t *all = malloc((n + 1) * sizeof *all);
    size_t len = 0;
    if (!all) return -1;
    for (size_t i = 0; i < n;) {
        size_t used = mbrtowc(&c, (const char *)text + i, n - i, &state);
        if (used == 0) break;
        if (used > n - i) {
            memset(&state, 0, sizeof state);
            i++;
            continue;
        }
        all[len++] = c;
        i += used;
    }
    all[len] = 0;
    int got = len > INT_MAX ? -1 : nc.waddnwstr(w, all, (int)len);
    free(all);
    return got;
}

/* Waits for a key. The length of its character in `out`, or 0 with its number in `key[0]`. -1 without a
 * key in time, and -2 if a signal came. */
int64_t bzsys_curses_key(int64_t window, uint8_t *out, size_t n, int64_t *key, size_t m) {
    wint_t c = 0;
    char text[MB_LEN_MAX];
    errno = 0;
    int got = nc.wget_wch((void *)(intptr_t)window, &c);
    if (got == ERR) return errno == EINTR ? -2 : -1;
    if (got == KEY_CODE_YES) {
        if (m > 0) key[0] = (int64_t)c;
        return 0;
    }
    int len = wctomb(text, (wchar_t)c);
    if (len <= 0 || (size_t)len > n) return -1;
    memcpy(out, text, (size_t)len);
    return len;
}

/* The mouse event behind a `KEY_MOUSE`: id, column, line and z, then what the buttons did. That has five
 * bits for each: released, pressed, clicked, double and triple. After them control, shift and alt. */
int bzsys_curses_mouse(int64_t *out, size_t n) {
    MEVENT e;
    int64_t all = 0;
    if (n < 5 || nc.getmouse(&e) == ERR) return -1;
    for (int b = 0; b < BUTTONS; b++) all |= (int64_t)(e.bstate >> (b * MOUSE_BITS) & 31) << (b * 5);
    for (int k = 0; k < 3; k++) if (e.bstate & EXTRA_BIT(k)) all |= (int64_t)1 << (25 + k);
    out[0] = e.id;
    out[1] = e.x;
    out[2] = e.y;
    out[3] = e.z;
    out[4] = all;
    return 0;
}

/* The cursor, the upper left corner and the size, each as line and column. */
int bzsys_curses_place(int64_t window, int64_t *out, size_t n) {
    const void *w = (const void *)(intptr_t)window;
    if (n < 6) return -1;
    out[0] = nc.getcury(w);
    out[1] = nc.getcurx(w);
    out[2] = nc.getbegy(w);
    out[3] = nc.getbegx(w);
    out[4] = nc.getmaxy(w);
    out[5] = nc.getmaxx(w);
    return out[0] == -1 || out[2] == -1 || out[4] == -1 ? -1 : 0;
}

/* The character under the cursor, with its color pair and attributes in `facts`. Returns its length. */
int64_t bzsys_curses_look(int64_t window, uint8_t *out, size_t n, int64_t *facts, size_t m) {
    void *w = (void *)(intptr_t)window;
    cchar_t cell;
    wchar_t c[16] = {0};
    attr_t attrs = 0;
    short pair = 0;
    char text[MB_LEN_MAX];
    if (m < 2 || nc.win_wch(w, &cell) == ERR || nc.getcchar(&cell, c, &attrs, &pair, NULL) == ERR) return -1;
    int len = wctomb(text, c[0]);
    if (len < 0 || (size_t)len > n) return -1;
    memcpy(out, text, (size_t)len);
    facts[0] = PAIR_OF(nc.winch(w));
    facts[1] = (int64_t)attrs;
    return len;
}
