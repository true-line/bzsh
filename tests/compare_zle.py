#!/usr/bin/env python3
"""Types the same keys into real zsh and into the `zle` package, and compares what happens.

usage: compare_zle.py ZSH KEYCHECK [SEED [SESSIONS]] [--vi] [--small | --bindkey]
       compare_zle.py ZSH KEYCHECK --tests X02zlevi.ztst

ZSH is a zsh 5.9 built with zle, and KEYCHECK is `blood build keycheck`. A session is a few random
options and then random keys on several lines, so cut text and changes carry over. What the package
leaves to the shell (history, completion, search, drawing) is turned into `beep` on both sides.
`--vi` types only vi commands, on text of several lines: operators with counts, text objects, visual
mode, buffers, put and repeat. `--small` looks for the shortest keys that still differ, and `--bindkey`
compares random `bindkey` commands and their listings.

zsh reads past its line in places. Built with `-fsanitize=address`, it stops there, and few differences
are left that come from zsh itself."""
import os, pty, random, re, select, subprocess, sys, tempfile
from pathlib import Path

LEFT_OUT = """accept-and-hold accept-and-infer-next-history accept-and-menu-complete accept-line
accept-line-and-down-history accept-search beginning-of-history clear-screen complete-word
copy-prev-shell-word delete-char-or-list describe-key-briefly down-history end-of-history end-of-list
execute-last-named-cmd execute-named-cmd expand-cmd-path expand-history expand-or-complete
expand-or-complete-prefix expand-word get-line history-beginning-search-backward
history-beginning-search-forward history-incremental-search-backward
history-incremental-search-forward history-incremental-pattern-search-backward
history-incremental-pattern-search-forward history-search-backward history-search-forward
infer-next-history insert-last-word list-choices list-expand magic-space menu-complete
menu-expand-or-complete push-input push-line push-line-or-edit read-command recursive-edit redisplay
reset-prompt reverse-menu-complete run-help send-break
set-local-history spell-word vi-caps-lock-panic vi-fetch-history vi-history-search-backward
vi-history-search-forward vi-repeat-search vi-rev-repeat-search where-is which-command
what-cursor-position undefined-key""".split()
LEFT_OUT.remove("undefined-key")
# These go on to the history at the edges.
LEFT_OUT += """beginning-of-buffer-or-history end-of-buffer-or-history beginning-of-line-hist end-of-line-hist""".split()
LEFT_OUT.append("pound-insert")  # It ends the line.

# Reads the same steps as KEYCHECK does.
DRIVER = r"""
PS1= PS2= RPS1= WORDCHARS='*?_-.[]~=/&;!#$%^(){}<>' KEYTIMEOUT=1
unsetopt prompt_cr prompt_sp beep; setopt extendedglob
fc -p
exec 7>$OUT
unhex() { setopt localoptions extendedglob; reply=(); local w s; for w; do [[ $w = - ]] && w=; s=${(g::)${w//(#m)??/\\x$MATCH}}; reply+=("$s"); done }
dump() {
  emulate -L zsh; unsetopt multibyte
  local r; local -a f; local b=$BUFFER c m=$MARK
  setopt multibyte; c=$CURSOR; m=$MARK
  f=( "$b" "$c $m $REGION_ACTIVE ${NUMERIC:-1} $YANK_START $YANK_END" "$KEYMAP" "${LASTWIDGET#(zle-line-init|dump)}" "$UNDO_CHANGE_NO" "$CUTBUFFER" "${killring[@]}" )
  local i=0
  for r in {a..z} {0..9}; do [[ -n ${registers[$r]%$'\0'} ]] && f+=( "buffer $i" "$registers[$r]" ); (( i++ )); done
  print -rnu7 -- "${(pj:\35:)f}"$'\35'; print -nu7 '\n\34'
  local junk
  while (( KEYS_QUEUED_COUNT )); do read -k junk; done
  BUFFER=
  zle .accept-line
}
zle -N dump
zle-line-init() { zle -U -- "$keys"; }
# Without `localoptions`, which would undo the session's own options.
precmd() {
  fc -P; fc -p  # So that no key can reach an earlier line.
  local line x text st; local -a w
  while IFS= read -ru8 line; do
    w=( ${(s: :)line[3,-1]} )
    unhex $w; w=( "${reply[@]}" )
    case $line[1] in
    (O) (( $#w )) && setopt $w ;;
    (Z) for x in $w; do zle -A .beep $x; done ;;
    (B) bindkey "${w[@]}" >$OUT.b 2>&1; st=$?; IFS= read -rd '' text <$OUT.b
        text=${text//(#s)precmd:bindkey:[0-9]##: /bindkey: }; text=${text//$'\n'precmd:bindkey:[0-9]##: /$'\n'bindkey: }; print -rnu7 -- "$text"$'\35'$st$'\35'; print -nu7 '\n\34' ;;
    (K) keys=$w[1]; repeat 6 keys+=$'\C-x\C-z'; return ;;
    esac
  done
  exit
}
zle -N zle-line-init
exec 8<$IN
"""

def hexed(words): return " ".join(w.hex() or "-" for w in words)

def unhex(w): return b"" if w == "-" else bytes.fromhex(w)

def run_zsh(zsh, steps, quiet=1.5):
    with tempfile.TemporaryDirectory() as d:
        paths = {n: os.path.join(d, n) for n in ("IN", "OUT", "driver")}
        Path(paths["IN"]).write_text("".join(s + "\n" for s in steps if s != "O"))
        Path(paths["driver"]).write_text(DRIVER)
        env = {"IN": paths["IN"], "OUT": paths["OUT"], "TERM": "vt100", "LC_ALL": "C.UTF-8", "PATH": os.environ["PATH"], "HOME": d}
        pid, fd = pty.fork()
        if pid == 0:
            os.execve(zsh, [zsh, "-f", "-i"], env)
        os.write(fd, b"source %s\r" % paths["driver"].encode())
        while True:
            if select.select([fd], [], [], quiet)[0]:
                try:
                    got = os.read(fd, 65536)
                    if not got: break
                except OSError:
                    break
            else:
                print("zsh waits for more keys")
                os.kill(pid, 9)
                break
        status = os.waitpid(pid, 0)[1]; os.close(fd)
        if status & 127 not in (0, 9): print("zsh crashed with signal", status & 127)
        return Path(paths["OUT"]).read_bytes().split(b"\x1c")[:-1] if os.path.exists(paths["OUT"]) else []

def run_ours(ours, steps):
    with tempfile.NamedTemporaryFile("w") as f:
        f.write("".join(s + "\n" for s in steps)); f.flush()
        p = subprocess.run([ours, f.name], capture_output=True)
        if p.returncode: print("KEYCHECK failed:", p.returncode, p.stderr.decode()[-2000:])
        return p.stdout.split(b"\x1c")[:-1]

TEXT = [b"foo", b"bar baz", b"a", b" ", b"  ", b"/usr/lib", b"(x)", b"[y{z}]", b"it's", b'"q"', b"-", b"1", b"23", b"x_y",
        "\u00e9t\u00e9".encode(), "\u4e2d\u6587".encode(), b"\n", b"\x16\n", b"\x16\t", b"\x16\x01", b"Foo", b"BAR", b"#", b"$", b"\\"]
EMACS = [b"\x01", b"\x02", b"\x05", b"\x06", b"\x08", b"\x0b", b"\x0e", b"\x10", b"\x14", b"\x15", b"\x17", b"\x19", b"\x1f", b"\x0fz",
         b"\x18\x18", b"\x18\x0b", b"\x18\x06a", b"\x18\x15", b"\x18\x02", b"\x18\x0f", b"\x18\x0a", b"\x18u", b"\x7f"] + \
        [b"\x1b" + bytes([c]) for c in b"\"-0123456789<>bcdfgklmtuwyBCDFGLQTUWY|\x08\x7f\x1f_."] + \
        [b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D", b"\x1b[200~p a\x1b[201~"]
MOVES = [bytes([c]) for c in b"wWbBeEhl0^$jk%|;,+- "] + [b"ge", b"gE", b"gg", b"fa", b"tb", b"Fa", b"To", b"iw", b"aw", b"iW", b"aW", b"mal`a", b"mawb'a", b"f ", b"t "]
VICMD = MOVES + [bytes([c]) for c in b"aAiIoOxXpPuCDsSYJ~.vVR123456789G"] + \
        [b"r" + bytes([c]) for c in b"zq "] + [b"r\n", b"ma", b"mb", b'"a', b'"A', b'"1', b'"_', b"\x12", b"guu", b"g~~", b"gUU", b"#", b"\x1b", b"dd", b"cc", b"yy", b">>", b"<<", b"``"]
OPERATORS = [b"d", b"c", b"y", b">", b"<", b"gu", b"gU", b"g~"]
VIINS = [b"\x08", b"\x15", b"\x17", b"\x16x", b"\x1b", b"\x1b", b"\x1b[C", b"\x1b[D"]
EXTRA = [b"split-undo", b"redo", b"vi-undo-change", b"undo", b"yank-pop", b"quote-region", b"universal-argument", b"argument-base",
         b"gosmacs-transpose-chars", b"emacs-forward-word", b"emacs-backward-word", b"vi-pound-insert", b"vi-kill-line", b"vi-yank-eol",
         b"put-replace-selection", b"kill-region", b"copy-region-as-kill", b"visual-mode", b"visual-line-mode", b"deactivate-region",
         b"vi-join", b"vi-match-bracket", b"backward-delete-word", b"delete-word", b"overwrite-mode",
         b"up-line", b"down-line", b"exchange-point-and-mark",
         b"vi-replace-chars", b"vi-beginning-of-line", b"vi-digit-or-beginning-of-line", b"transpose-words", b"kill-buffer",
         b"self-insert-unmeta", b"select-a-word", b"select-in-blank-word", b"auto-suffix-remove", b"neg-argument"]

def setup(emacs, options, extra):
    steps = ["O"]
    if options: steps.append("O " + hexed(o.encode() for o in options))
    steps.append("Z " + hexed(w.encode() for w in LEFT_OUT))
    steps.append("B " + hexed([b"-e" if emacs else b"-v"]))
    for m in (b"emacs", b"viins", b"vicmd", b"viopp", b"visual"):
        steps.append("B " + hexed([b"-M", m, b"^X^Z", b"dump"]))
    for m in (b"emacs", b"viins"):
        steps.append("B " + hexed([b"-M", m, b"^J", b"self-insert"]))
    steps.append("B " + hexed([b"-M", b"vicmd", b":", b"beep"]))
    steps.append("B " + hexed([b"-M", b"emacs", b"\\ex", b"beep", b"\\ez", b"beep"]))
    for key, name in extra:
        for m in (b"emacs", b"viins", b"vicmd"):
            steps.append("B " + hexed([b"-M", m, key, name]))
    return steps

def random_session(r):
    emacs = r.random() < 0.4
    options = [o for o in ("overstrike", "combining_chars") if r.random() < 0.1]
    extra = [(b"^O" + bytes([97 + i]), n) for i, n in enumerate(r.sample(EXTRA, 8))]
    extra.append((b"^Oz", b"set-mark-command"))  # `zle -U` can't type a NUL.
    # Whether a combining character is punctuation depends on the C library.
    text = TEXT + ([b"e\xcc\x81"] if "combining_chars" in options else [])
    steps = setup(emacs, options, extra)
    more = [b"\x0f" + k[2:] for k, _ in extra]
    for _ in range(30):
        keys = b""
        if emacs:
            for _ in range(r.randrange(2, 25)):
                keys += r.choice(r.choice([text, EMACS, EMACS, more]))
        else:
            command = False
            for _ in range(r.randrange(2, 25)):
                if not command:
                    k = r.choice(r.choice([text, text, VIINS, more]))
                    command = k == b"\x1b"
                elif r.random() < 0.3:
                    k = r.choice(OPERATORS) + r.choice([b"", b"", b"2", b"v", b"V"][:3]) + r.choice(MOVES)
                    command = k[:1] != b"c"
                else:
                    k = r.choice(r.choice([VICMD, VICMD, VICMD, more]))
                    command = k not in (b"a", b"A", b"i", b"I", b"o", b"O", b"C", b"s", b"S", b"R", b"cc")
                keys += k
        steps.append("K " + hexed([keys]))
    return steps

LINES = [b"foo bar  baz", b"", b"  two words", b"a.b/c-d (x [y]) {z}", b"\x16\tx = 'q r' \"s\"", "\u00e9t\u00e9 \u4e2d\u6587 na\u00efve".encode(),
         b"x", b"   ", b"end; of,line ", b"UPPER lower Mixed", b"a  b\x16\t c", b"__x__ --y--",
         b"ls `echo x`  $((3+4)) \"a b\" $'\\t' ${d%/}", b"if [[ -n $a && b == (c|d)* ]]; then x=(1 '2 3'); fi", b"cat <in 2>&1 >>'o t' | wc -l&", b"f() { echo $(ls \"$x\") }",
         b"for ((i=0; i<3; i++)) echo \\; # not", b"it's open", b"a\\ b c\\", b"\"\" '' $'' ${}"]
OBJECTS = [b"iw", b"aw", b"iW", b"aW", b"ia", b"aa"]
PLACES = [b"gg", b"G", b"0", b"^", b"$", b"j", b"k", b"w", b"W", b"b", b"B", b"e", b"E", b"ge", b"gE", b"h", b"l", b"%", b"3|", b"fo", b"t ", b"Fo", b"T ", b";", b","]
REGISTERS = [b""] * 4 + [b'"' + bytes([c]) for c in b"aabAB_01239"]
COUNTS = [b""] * 5 + [b"2", b"3", b"5", b"12"]

def vi_command(r):
    """One whole command, which leaves command mode as it was."""
    kind, count, buffer = r.randrange(12), r.choice(COUNTS), r.choice(REGISTERS)
    typed = r.choice([b"N", b"new w", b"p\nq", b""])
    front = r.choice([buffer + count, count + buffer])
    op = r.choice(OPERATORS)
    end = typed + b"\x1b" if op == b"c" else b""
    if kind < 3:
        where = r.choice([r.choice(OBJECTS), r.choice(PLACES), op[-1:]])
        # `g~2~` runs vi-swap-case. zsh should undo that, but it looks at only a quarter of the line.
        return front + op + (b"" if where == b"~" else r.choice(COUNTS)) + where + end
    if kind < 6:
        keys = r.choice([b"v", b"v", b"V"]) + b"".join(r.choice(COUNTS) + r.choice([r.choice(OBJECTS), r.choice(PLACES), b"o"]) for _ in range(r.randrange(4)))
        if r.random() < 0.2: keys += r.choice([b"v", b"V"])
        last = r.choice([buffer + op, buffer + op, b"p", b"P", b"x", b"X", b"~", b"u", b"U", b"J", b"D", b"Y", b"rz", b"s", b"S", b"C", b"R", b"I", b"A"])
        if last in (b"s", b"S", b"C", b"R", b"I", b"A") or last[-1:] == b"c": last += typed + b"\x1b"
        return keys + last + r.choice([b"", b"\x1b"])
    if kind < 8: return front + r.choice([b"p", b"P", b"p", b"gp", b"gP", b"yy", b"dd", b"Y", b"x", b"X", b"D"])
    if kind == 8: return r.choice(COUNTS) + r.choice([b"."] * 4 + [b"u", b"\x12"])
    if kind == 9: return front + r.choice([b"i", b"a", b"A", b"I", b"o", b"O", b"s", b"S", b"C", b"cc", b"R"]) + typed + b"\x1b"
    if kind == 10: return r.choice(COUNTS) + r.choice([b"~", b"J", b"rz", b"r\n", b">>", b"<<", b"guu", b"gUU", b"g~~"])
    return r.choice(COUNTS) + r.choice(PLACES)

def vi_session(r):
    steps = setup(False, [], [])
    for _ in range(40):
        keys = b"\n".join(r.choice(LINES) for _ in range(r.randrange(1, 6))) + b"\x1b" + r.choice(COUNTS) + r.choice(PLACES)
        keys += b"".join(vi_command(r) for _ in range(r.randrange(1, 7)))
        steps.append("K " + hexed([keys]))
    return steps

MAPS = [b"emacs", b"viins", b"vicmd", b"viopp", b"visual", b"main", b".safe", b"isearch", b"command", b"mine", b"-odd", b"it's", b"nope"]
SEQS = [b"a", b"b", b"c", b"-", b"^A", b"^[a", b"\\ex", b"^X^A", b"^X^Ab", b"^X", b"\\M-a", b"^?", b"\\^", b"\\\\", b'"', b"$", b"`x", b"", b"a-c", b"^A-^D",
        b"c-a", b"abc", b"\\M-^A", b"ab", b"\\C-a", b"\\x41", b"\\101", b"^[[A", b"^@", b"\\n"]
NAMES = [b"self-insert", b"undefined-key", b"yank", b".yank", b"my-widget", b"odd widget", b"it's", b"-x", b"kill-line"]

def bindkey_session(r):
    steps = ["O"]
    if r.random() < 0.15: steps.append("O " + hexed([b"csh_junkie_quotes"]))
    if r.random() < 0.15: steps.append("O " + hexed([b"rc_quotes"]))
    def one():
        kind = r.randrange(16)
        where = r.choice([[], [b"-a"], [b"-e"], [b"-v"], [b"-M", r.choice(MAPS)], [b"-M", r.choice(MAPS)]])
        bind = [w for _ in range(r.choice([1, 1, 2])) for w in (r.choice(SEQS), r.choice(NAMES))]
        if kind < 5: return where + r.choice([[], [], [b"-R"]]) + [b"--"] + bind
        if kind == 5: return where + [b"-s", b"--", r.choice(SEQS), r.choice(SEQS)]
        if kind == 6: return where + [b"-r", b"--"] + r.sample(SEQS, r.choice([1, 2]))
        if kind == 7: return where + [b"-rp", b"--", r.choice(SEQS)]
        if kind == 8: return [b"-N", b"--"] + r.sample(MAPS, r.choice([1, 2]))
        if kind == 9: return [b"-A", b"--"] + r.sample(MAPS, 2)
        if kind == 10: return [b"-D", b"--"] + r.sample(MAPS, r.choice([1, 2]))
        if kind == 11: return [r.choice([b"-l", b"-lL", b"-L"])] + r.choice([[], [b"--"] + r.sample(MAPS, 2)])
        if kind == 12: return where + [b"-m"] if r.random() < 0.3 else where + [b"--", r.choice(SEQS)]
        if kind == 13: return where + [b"-p", b"--"] + r.choice([[], [r.choice(SEQS)]])
        if kind == 14: return [b"-" + bytes(r.sample(b"evaldDANmrsLRp", r.choice([1, 2, 3])))] + [b"--"] + r.sample(SEQS, r.choice([0, 1, 2, 3]))
        return [b"-d"] if r.random() < 0.3 else where + [b"--", r.choice(SEQS), b"yank", b"x"]
    for _ in range(40):
        steps.append("B " + hexed(one()))
        if r.random() < 0.3: steps.append("B " + hexed([b"-L", b"-M", r.choice(MAPS)]))
    steps.append("B " + hexed([b"-lL"]))
    return steps

def compare(zsh, ours, steps, label):
    a, b = run_zsh(zsh, steps), run_ours(ours, steps)
    shown = [s for s in steps if s[0] in "BK"]
    for i, s in enumerate(shown):
        x, y = (l[i] if i < len(l) else b"(nothing)" for l in (a, b))
        if x != y:
            try: x.decode(); y.decode()
            except UnicodeDecodeError: x += b"\0"  # An invalid byte: zsh puts in `?`.
            # zsh read past the end of its line, or crashed for doing so.
            if b"\0" in x or i >= len(a): return True, i
            print(f"{label}, step {i}: {s[0]} {[unhex(w) for w in s[2:].split()]}")
            extra = [unhex(w).decode("latin1") for t in steps if t[0] == "B" for w in t[2:].split()[2:]]
            print("  bound:", " ".join(dict.fromkeys(repr(extra[j])[1:-1] + "=" + extra[j + 1] for j in range(0, len(extra) - 1, 2) if extra[j][:2] == "^O")),
                  *[unhex(w).decode() for t in steps if t[:2] == "O " for w in t[2:].split()])
            f, g = x.split(b"\x1d"), y.split(b"\x1d")
            for j in range(max(len(f), len(g))):
                p, q = (l[j] if j < len(l) else None for l in (f, g))
                if p != q and (p is None) == (q is None) or j == 0: print(f"  field {j}: zsh {p}\n           ours {q}")
            return False, i
    return True, len(shown)

def shrink(zsh, ours, steps, at):
    """Leaves out what a failure doesn't need: earlier lines, then parts of the last one."""
    head = [s for s in steps if s[0] != "K"]
    lines = [bytes.fromhex(s[2:]) for s in steps if s[0] == "K"][:at + 1]
    def fails(lines):
        s = head + ["K " + hexed([k]) for k in lines]
        a, b = run_zsh(zsh, s), run_ours(ours, s)
        # Only the same kind of failure: `zsh waits` is another one.
        return a != b and len(a) == len(b) and b"\0" not in b"".join(a)
    if fails(lines[-1:]): lines = lines[-1:]
    for i in range(len(lines) - 1, -1, -1):
        size = max(1, len(lines[i]) // 2)
        while size:
            j = 0
            while j < len(lines[i]):
                less = lines[:i] + [lines[i][:j] + lines[i][j + size:]] + lines[i + 1:]
                if fails(less): lines = less
                else: j += size
            size //= 2
    return head + ["K " + hexed([k]) for k in lines]

def ztst(path):
    """The key sequences in zsh's own tests, with the setup commands left out."""
    for line in Path(path).read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        m = re.match(r"\s+zletest (.*)$", line)
        if m: yield m.group(1)

def main():
    small = "--small" in sys.argv
    if small: sys.argv.remove("--small")
    keymaps = "--bindkey" in sys.argv
    if keymaps: sys.argv.remove("--bindkey")
    vi = "--vi" in sys.argv
    if vi: sys.argv.remove("--vi")
    zsh, ours = sys.argv[1:3]
    if sys.argv[3:4] == ["--tests"]:
        words = subprocess.run([zsh, "-fc", 'for l in "$@"; do eval "a=( $l )"; print -rN -- "${(j::)a}"; done', "x"] + list(ztst(sys.argv[4])),
                               capture_output=True, env={"LC_ALL": "C.UTF-8"}).stdout.split(b"\0")
        cases = [w for w in words if w not in (b"", b"\n")]
        bad = 0
        for c in cases:
            ok, _ = compare(zsh, ours, setup(False, [], []) + ["K " + hexed([c])], "test")
            bad += not ok
        print(f"{len(cases)} cases, {bad} differ")
        return bad > 0
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 10
    bad = lines = 0
    for n in range(seed, seed + count):
        steps = (bindkey_session if keymaps else vi_session if vi else random_session)(random.Random(n))
        ok, i = compare(zsh, ours, steps, f"session {n}")
        if not ok and small:
            at = i - sum(s[0] == "B" for s in steps)
            if at >= 0:
                print("  made smaller:")
                compare(zsh, ours, shrink(zsh, ours, steps, at), f"session {n}")
        bad += not ok; lines += i
    print(f"{count} sessions, {lines} steps agreed, {bad} sessions differ")
    return bad > 0

sys.exit(main())
