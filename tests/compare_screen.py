#!/usr/bin/env python3
"""Compares the editor's display with a real zsh 5.9 on random texts, prompts and window sizes.

usage: compare_screen.py SCREENCHECK ZSH [COUNT [SEED [TERM...]]]

COUNT is the number of sessions, with 60 states each. zsh runs on a terminal of its own, and a widget
steps through the states with `zle -R`. The bytes for each state must be the same. Where they aren't,
this feeds both to a small terminal emulator (`pip install pyte`) and says whether the screens differ."""
import concurrent.futures, fcntl, os, pty, random, re, select, struct, subprocess, sys
import tempfile, termios, time, unicodedata

STATES = 60
WORDS = ["a", "b", "x", "echo", "foo", "foobar", "hello world", " ", "  ", "ls -l | grep x", "if true; then", "\n",
         "\n\n", "\n  ", "\t", "日本語", "漢", "é", "e\u0301", "a\u0301\u0302", "漢\u0301", "\u0301", "\u200b", "\x01", "\x1b",
         "\x7f", "\x85", "\u00ad", "\U000e0001", "😀", "a" * 30, "word " * 12, "0123456789" * 9, "x\ny\nz\n"]
# No bold: when it ends, zsh forgets that this turned the color off too.
LOOKS = ["underline", "standout", "fg=red", "fg=blue,underline", "bg=green", "fg=1,bg=2,underline", "fg=200",
         "fg=#123456", "bg=#fff,standout", "none", "fg=default", "fg=red,bg=default"]
PROMPTS = ["% ", "", "> ", "one\ntwo> ", "%F{red}host%f %U#%u ", "%Bdir ", "%F{blue}x", "%K{green}%F{red}q ", "日本> ",
           "long prompt that takes some room $ ", "p\t> ", "%Uunder ", "%S x"]
RIGHTS = ["", "", "[right]", "%F{green}ok%f", "%F{green}ok", "%Uline%u", "日", "a\nb", "%Srev%s"]
PALETTES = [[], [], ["none"], ["default:fg=green"], ["region:fg=red,underline", "special:fg=yellow"], ["special:underline"],
            ["default:underline", "region:none"]]


def quote(raw):
    return "$'" + "".join(chr(b) if chr(b).isalnum() and b < 128 else f"\\x{b:02x}" for b in raw) + "'"


def edit(r, text):
    """A small change, as typing would make, or now and then a new text."""
    kind = r.random()
    if kind < 0.1:
        return "".join(r.choice(WORDS) for _ in range(r.randint(0, 12)))
    if kind < 0.14:
        return ""
    at = r.choice([len(text), r.randint(0, len(text))])
    if kind < 0.4:
        cut = r.choice([1, 1, 2, r.randint(1, 20)])
        return text[:max(at - cut, 0)] + text[at:]
    return text[:at] + r.choice(WORDS) + text[at:]


def session(r, plain):
    columns, lines = r.choice([(80, 24), (40, 10), (20, 6), (13, 5), (30, 3), (9, 4), (100, 40), (25, 2)])
    s = dict(columns=columns, lines=lines, single=int(r.random() < 0.1), combining=int(r.random() < 0.6))
    # zsh forgets the indent once the first line has scrolled away.
    s["indent"] = r.choice([1, 0, 3]) if lines > 20 else 1
    s["left"], s["right"], s["palette"] = r.choice(PROMPTS), r.choice(RIGHTS), r.choice(PALETTES)
    if r.random() < 0.1:
        s["left"] = "p" * columns
    s["states"] = []
    resizes = r.random() < 0.3 and not s["single"] and lines > 20
    one_line = s["single"] or lines < 3
    text = ""
    for _ in range(STATES):
        if r.random() < 0.85:
            text = edit(r, text)
        if one_line:
            # On a single line, zsh shows the character after a control character in place of it, cuts
            # wide characters in two, and loses the cursor on combining ones. Ours doesn't.
            text = "".join(c for c in text if c in "\n\t" or (unicodedata.category(c) not in ("Cc", "Mn")
                                                              and unicodedata.east_asian_width(c) != "W"))
        raw = text.encode()
        if not one_line and r.random() < 0.02:
            raw += b"\xff\xc3"
        size = len(text) + (2 if len(raw) > len(text.encode()) else 0)
        places = [i for i in range(size + 1) if i >= len(text) or unicodedata.category(text[i]) not in ("Mn", "Cf")]
        cursor = r.choice([size, r.choice(places)])
        before = r.choice(["pre", "pre" if one_line else "日 ", "x\n"]) if r.random() < 0.06 else ""
        after = r.choice(["post", " \t漢" if not one_line else "\t", "\nmore"]) if r.random() < 0.1 else ""
        status = r.choice(["status", "minibuffer: \x01_", "long status " * 8, "日本"]) if r.random() < 0.05 else None
        mark = r.choice(places) if r.random() < 0.15 else None
        lights = []
        if r.random() < 0.4:
            for _ in range(r.randint(1, 5)):
                a = r.randint(0, size + 2)
                lights.append(f"{r.choice(['', '', '', 'P'])}{a} {a + r.randint(0, 9)} {r.choice(LOOKS)}")
        op = r.choices("FIRCLW", [90, 2, 3, 2, 3, 2 if resizes else 0])[0]
        if op == "C" and s["right"] == "%F{green}ok":
            op = "F"  # zsh would start the left prompt in the color that the right one left on
        if op == "W":
            op += str(r.choice([w for w in (20, 31, 47, 80) if w != columns]))
            columns = int(op[1:])
        s["states"].append((op, cursor, before.encode(), raw, after.encode(), status, mark, lights))
    return s


def zsh_script(s):
    pal = " ".join(quote(p.encode()) for p in s["palette"])
    out = [f"COLUMNS={s['columns']} LINES={s['lines']}", "zmodload zsh/zle; unset zle_bracketed_paste; KEYTIMEOUT=1",
           "exec {tty}>/dev/tty", "bindkey -e", f"setopt {'' if s['combining'] else 'no'}combiningchars {'' if s['single'] else 'no'}singlelinezle",
           f"zle_highlight=({pal}); ZLE_RPROMPT_INDENT={s['indent']}", "zle -N zle-line-init go", "go() {"]
    for op, cursor, before, raw, after, status, mark, lights in s["states"]:
        out.append("print -rnu $tty -- $'\\x1e'")
        out.append(f"PREDISPLAY={quote(before)} BUFFER={quote(raw)} POSTDISPLAY={quote(after)}; CURSOR={cursor}")
        out.append(f"MARK={mark or 0}; REGION_ACTIVE={0 if mark is None else 1}")
        out.append("region_highlight=(" + " ".join(quote(h.encode()) for h in lights) + ")")
        if op == "I":
            out.append("zle -I")
        elif op == "R":
            out.append("zle redisplay")
        elif op == "C":
            out.append("zle clear-screen")
        elif op == "L":
            out.append("zle -R -c" if status is None else "zle -R -c " + quote(status.encode()))
        elif op[0] == "W":
            out.append(f"stty cols {op[1:]} <&$tty")
        if op != "L":
            out.append("zle -R" if status is None else "zle -R " + quote(status.encode()))
    out += ["print -rnu $tty -- $'\\x1e'DONE", "kill -9 $$", "}", f"vared -p {quote(s['left'].encode())} -r {quote(s['right'].encode())} -c text"]
    return "\n".join(out)


def check_script(s):
    hx = lambda b: b.hex() or "-"
    out = [f"{s['columns']} {s['lines']} {s['single']} {s['combining']} 0 {s['indent']} 1",
           " ".join(hx(p.encode()) for p in s["palette"]) or "-", hx(s["left"].encode()), hx(s["right"].encode())]
    for op, cursor, before, raw, after, status, mark, lights in s["states"]:
        span = "-" if mark is None else f"{min(mark, cursor)},{max(mark, cursor)}"
        out.append(" ".join([op, str(cursor), hx(before), hx(raw), hx(after), "-" if status is None else hx(status.encode()), span]
                            + [hx(h.encode()) for h in lights]))
    return "\n".join(out)


def run_zsh(zsh, script, s, term):
    ready, go = os.pipe()
    pid, fd = pty.fork()
    if pid == 0:
        os.read(ready, 1)  # until the terminal is set up
        os.execve(zsh, ["zsh", "-fic", f"source {script}"], {"TERM": term, "LC_ALL": "C.UTF-8", "PATH": os.environ["PATH"]})
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", s["lines"], s["columns"], 0, 0))
    mode = termios.tcgetattr(fd)
    mode[1] &= ~termios.OPOST
    termios.tcsetattr(fd, termios.TCSANOW, mode)
    os.write(go, b"x")
    os.close(ready)
    os.close(go)
    out = b""
    end = time.time() + 20
    while time.time() < end and b"\x1eDONE" not in out:
        if select.select([fd], [], [], 0.5)[0]:
            try:
                out += os.read(fd, 65536)
            except OSError:
                break
    try:
        os.kill(pid, 9)
    except ProcessLookupError:
        pass  # it has already ended
    os.waitpid(pid, 0)
    os.close(fd)
    return out.split(b"\x1e")[:-1]


def screens(parts, s):
    import pyte
    sc = pyte.Screen(s["columns"], max(s["lines"], 2))
    st = pyte.ByteStream(sc)
    out = []
    for i, p in enumerate(parts):
        if i and s["states"][i - 1][0][0] == "W":
            sc.resize(columns=int(s["states"][i - 1][0][1:]))
        st.feed(p)
        out.append(([[tuple(sc.buffer[y][x]) for x in range(sc.columns)] for y in range(sc.lines)], (sc.cursor.y, min(sc.cursor.x, sc.columns - 1))))
    return out


def one(tool, zsh, seed, term, dir):
    r = random.Random(seed)
    s = session(r, term)
    base = os.path.join(dir, f"{seed}-{term}")
    with open(base + ".zsh", "w") as f:
        f.write(zsh_script(s))
    with open(base + ".txt", "w") as f:
        f.write(check_script(s))
    want = run_zsh(zsh, base + ".zsh", s, term)
    p = subprocess.run([tool, term, base + ".txt"], capture_output=True, timeout=60)
    got = p.stdout.split(b"\x1e")
    note = p.stderr.decode(errors="replace")[:300]
    if len(want) != STATES + 1:
        return seed, term, s, "zsh gave %d states" % len(want), None, want, got, note
    # Padding, and the end of line drawing that zsh's sources drop from "all off".
    want, got = ([re.sub(rb"\x00|\x1b\(B|\x0f", b"", b) for b in x] for x in (want, got))
    # With few colors, zsh sends a broken code for color 200.
    want = [b.replace(b"\x1b[3200m", b"\x1b[38;5;200m") for b in want]
    want[0] = want[0][want[0].rfind(b"\r\r") + 1:] if b"\r\r" in want[0] else want[0]
    for i, (a, b) in enumerate(zip(want, got)):
        if i and a != b:
            return seed, term, s, "bytes", i, want, got, note
    if len(got) != len(want):
        return seed, term, s, "stopped", len(got), want, got, note
    return seed, term, s, None, None, want, got, note


def main():
    tool, zsh = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 200
    first = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    terms = sys.argv[5:] or ["xterm-256color", "screen-256color", "linux"]
    bad = same = 0
    with tempfile.TemporaryDirectory() as dir, concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(one, tool, zsh, seed, terms[seed % len(terms)], dir) for seed in range(first, first + count)]
        for j in jobs:
            seed, term, s, what, i, want, got, note = j.result()
            if what is None:
                continue
            if what == "bytes" and screens(want, s) == screens(got, s):
                same += 1
                continue
            bad += 1
            if bad > 5:
                continue
            print(f"== seed {seed} {term} {s['columns']}x{s['lines']}: {what} at {i} {note}")
            print({k: v for k, v in s.items() if k != "states"})
            if what == "bytes":
                print("  was ", s["states"][i - 2] if i > 1 else None)
                print("  now ", s["states"][i - 1])
                print("  zsh ", want[i])
                print("  ours", got[i])
                shown = [["".join(c[0] for c in row).rstrip() for row in x[0]] for x in (screens(want, s)[i - 1], screens(want, s)[i], screens(got, s)[i])]
                print("  screen before, and then zsh's and ours:", *shown, sep="\n    ")
                a, b = screens(want, s)[i], screens(got, s)[i]
                print("  the screens", "are the same" if a == b else "differ", "cursor", a[1], b[1])
    print(f"{count - bad - same} of {count} sessions send the same bytes, and {same} more show the same screens")


if __name__ == "__main__":
    main()
