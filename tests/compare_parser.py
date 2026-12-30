#!/usr/bin/env python3
"""Compares the parser with a real zsh 5.9 on random scripts, in several option sets.

usage: compare_parser.py PARSECHECK SCRIPT_DIR [COUNT [SEED]]

zsh parses each script as the body of a function and never runs it. About one script in 10,000 differs
because of a fault in zsh: a condition with the word `-` reads past its end, a here-document is garbled
if a function follows on its line, and lines are miscounted after `$((` with a backslash and newline."""
import os, random, re, subprocess, sys, tempfile

DRIVER = r"""
zmodload zsh/parameter
unalias -a
file=$1; mode=$2; shift 2
emulate $mode
for o in "$@"; do setopt $o; done
while IFS= read -r -d '' c; do
  unset -f f 2>/dev/null
  { functions[f]=$c; } 2>&1
  functions f 2>/dev/null
  printf '\0'
done < $file
"""
SETS = [["zsh"], ["sh"], ["ksh"], ["zsh", "ignorebraces"], ["zsh", "rcquotes", "cshjunkieloops"],
        ["zsh", "noshortloops"], ["zsh", "cshjunkiequotes"], ["zsh", "shglob"], ["zsh", "kshglob"],
        ["zsh", "shortrepeat", "ignoreclosebraces"], ["zsh", "nomultifuncdef", "posixidentifiers"]]
TOKENS = r"""a b foo x=1 x+=2 y=(a y=( ) ( { } {a,b} {fd}>f ; ;; ;& ;| & && || | |& &| &! ! !a > >> >! >>| < << <<- <<< <> <& >&
2>&1 2>f &> &>> >&- <(a) >(b) =(c) $( $(( )) (( ` " ' $' \ \n $x ${x ${x} ${x:-a} ${(f)x} $x[1] $[ $[1+2] ] [ [[ ]] = == != =~ -f -z -nt -eq
if then elif else fi for foreach end in while until do done repeat 3 case esac select function f() () time coproc nocorrect
always typeset local export a[1]=2 a[ * ? ~ ^ # #c , - 1-3 <1-3> a|b (a|b) (a|b)) x) *.c é \" \' E EOF 'E' "a b" 'c d' "$x" """.split()


def soup(r, _):
    out = []
    for _ in range(r.randint(1, 14)):
        out.append(r.choice(TOKENS))
        out.append(r.choice([" ", " ", " ", "", "\n", "; "]))
    return "".join(out).encode()


def broken(r, lines):
    """A few lines of a real script with something moved, dropped or added."""
    i = r.randrange(len(lines))
    text = bytearray(b"\n".join(lines[i:i + r.randint(1, 12)]))
    for _ in range(r.randint(0, 2)):
        at = r.randrange(len(text) + 1)
        if r.random() < 0.5:
            del text[at:at + r.randint(1, 4)]
        else:
            text[at:at] = r.choice(TOKENS).encode()
    return bytes(text[:3000])


# zsh stores these bytes wrongly when it assigns to `functions[f]`.
BROKEN_BYTES = bytes(range(0x83, 0xA3)) + b"\0"


def run(cmd, cases, options, texts):
    """One answer for each script, None where the program crashed or hung."""
    out = []
    while len(out) < len(texts):
        with open(cases, "wb") as f:
            f.write(b"".join(t + b"\0" for t in texts[len(out):]))
        try:
            got = subprocess.run([*cmd, cases, *options], capture_output=True, timeout=20).stdout
        except subprocess.TimeoutExpired as e:
            got = e.stdout or b""
        out += got.split(b"\0")[:-1]
        if len(out) < len(texts):
            out.append(None)
    return out


def tidy_zsh(out):
    """The body of `f`, or the messages as `parsecheck batch` writes them."""
    if out.startswith(b"f () {\n"):
        return out[7:].removesuffix(b"\n}\n").removeprefix(b"\t")
    keep = []
    for line in out.splitlines(True):
        if b"invalid function definition" in line:
            continue
        # The name of the driver comes first, then the line unless it is 0.
        keep.append(re.sub(rb"^\S*?driver: ", b"!0: ", re.sub(rb"^\S*?driver:(\d+):", rb"!\1:", line)))
    return b"".join(keep)


def main():
    tool, scripts = sys.argv[1:3]
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 2000
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    lines = []
    for d, _, names in sorted(os.walk(scripts)):
        for n in sorted(names):
            with open(os.path.join(d, n), "rb") as f:
                lines += f.read().translate(None, BROKEN_BYTES).split(b"\n")
    bad = crashes = 0
    with tempfile.TemporaryDirectory() as tmp:
        driver, cases = os.path.join(tmp, "driver"), os.path.join(tmp, "cases")
        with open(driver, "w") as f:
            f.write(DRIVER)
        for k, options in enumerate(SETS):
            r = random.Random(seed * 1000 + k)
            texts = [r.choice([soup, broken])(r, lines) for _ in range(count)]
            texts = [t.replace(b"\0", b"") for t in texts]
            want = run(["zsh", "-f", driver], cases, options, texts)
            got = run([tool, "batch"], cases, options, texts)
            for t, w, g in zip(texts, want, got):
                if w is None and g is not None:
                    crashes += 1
                    continue
                w, g = tidy_zsh(w or b""), b"(crashed)" if g is None else g
                if re.search(rb"\([ \t\n]*\)", t):
                    # zsh counts lines from the start of the function if its one command is wrong.
                    w, g = (re.sub(rb"(?m)^!\d+:", b"!:", x) for x in (w, g))
                if b"\\M-" in w:
                    # A message was cut inside a character, which only zsh's way of printing shows.
                    w, g = w[:w.index(b"\\M-")], g[:w.index(b"\\M-")]
                if w != g:
                    bad += 1
                    if bad <= 40:
                        print(f"--- {' '.join(options)}\n{t!r}\n  zsh  {w!r}\n  ours {g!r}")
    print(f"{count * len(SETS)} scripts, {bad} different, {crashes} crashed zsh")
    return bad > 0


sys.exit(main())
