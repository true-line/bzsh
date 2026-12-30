#!/usr/bin/env python3
"""Times small shell workloads, to compare bzsh with the system zsh.

    tests/bench.py [--runs N] [--only NAME] [--json OUT] SHELL [SHELL ...]

Prints each shell's best time in milliseconds, startup included, and its speed relative to the first.
"""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

CASES = {
    "startup": ":",
    "arith-loop": "integer i s; for (( i = 0; i < 200000; i++ )); do (( s += i * 3 % 7 )); done; print $s",
    "while-test": "i=0; while [[ $i -lt 100000 ]]; do i=$((i + 1)); done; print $i",
    "function-calls": "f() { local a=$1; REPLY=$a }; for i in {1..50000}; do f $i; done; print $REPLY",
    "string-append": "s=; for i in {1..50000}; do s+=abc; done; print ${#s}",
    "expansion": "p=/usr/local/share/file.tar.gz; for i in {1..30000}; do a=${p:t:r}; b=${p//a/b}; c=${(U)p%%.*}; done; print $a $b $c",
    "array": "a=({1..50000}); b=(${a:#*7*}); print ${#b} ${#${(u)b%?}}; print ${${(On)a}[1]}",
    "assoc": "typeset -A h; for i in {1..30000}; do h[k$i]=$i; done; print ${#h} $h[k777]",
    "pattern": "setopt extendedglob; n=0; for i in {1..30000}; do [[ abc$i.txt == (#b)([a-z]##)([0-9]##).txt ]] && (( n += $#match[2] )); done; print $n",
    "glob": "for i in {1..20}; do f=(**/*(.N)); done; print $#f",
    "read-lines": "n=0; while IFS= read -r l; do (( n += $#l )); done < lines; print $n",
    "command-subst": "for i in {1..300}; do x=$(print $i); done; print $x",
    "external": "for i in {1..150}; do /usr/bin/true; done",
    "pipeline": "for i in {1..100}; do print $i | /bin/cat; done | /usr/bin/tail -1",
    "parse": "source ./big.zsh; print $x",
}


def prepare(root):
    for d in range(40):
        (root / f"dir{d}" / "sub").mkdir(parents=True)
        for f in range(25):
            (root / f"dir{d}" / f"file{f}.txt").touch()
            (root / f"dir{d}" / "sub" / f"other{f}.c").touch()
    (root / "lines").write_text("".join(f"line {n} of the input file\n" for n in range(20000)))
    body = 'f{0}() {{\n  if [[ $1 == a* && -n ${{2:-x}} ]]; then\n    for i in 1 2 3; do print -r -- "$i ${{1#a}}" | cat; done\n  fi\n}}\n'
    (root / "big.zsh").write_text("".join(body.format(n) for n in range(4000)) + "x=done\n")


def best(shell, code, root, runs):
    env = {"PATH": os.defpath, "HOME": str(root), "LC_ALL": "en_US.UTF-8", "TERM": "dumb"}
    times, out = [], None
    for _ in range(runs):
        start = time.perf_counter()
        p = subprocess.run([shell, "-fc", code], cwd=root, env=env, capture_output=True, timeout=60)
        times.append((time.perf_counter() - start) * 1000)
        out = (p.returncode, p.stdout)
    return min(times), out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--only")
    ap.add_argument("--json", type=Path)
    ap.add_argument("shells", nargs="+", type=os.path.abspath)
    args = ap.parse_args()
    results = {}
    print(f"{'':16}" + "".join(f"{s[-22:]:>24}" for s in args.shells))
    with tempfile.TemporaryDirectory(prefix="bzbench.") as tmp:
        root = Path(tmp)
        prepare(root)
        for name, code in CASES.items():
            if args.only and args.only != name:
                continue
            row, first = f"{name:16}", None
            for shell in args.shells:
                ms, out = best(shell, code, root, args.runs)
                if first is None:
                    first = ms, out
                    cell = f"{ms:.1f} ms"
                elif out != first[1]:
                    cell = "wrong output"
                else:
                    cell = f"{ms:.1f} ms  {first[0] / ms:5.2f}x"
                results.setdefault(shell, {})[name] = round(ms, 2)
                row += f"{cell:>24}"
            print(row, flush=True)
    if args.json:
        args.json.write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
