#!/usr/bin/env python3
"""zsh and bzsh beside each other's compiled files: no complaints, and the text runs instead.

    tests/compare_compiled.py BZSH ZSH [FUNCTIONS]

Both shells give these files the same names, and Oh My Zsh compiles its completion dump at startup, so
people who use both shells have each meet the other's. FUNCTIONS is where `zrecompile` is, if the
shells don't know.
"""
import os
import subprocess
import sys
import tempfile

# The reader's steps after the writer's `WRITE`, and what they print whoever wrote the files.
WRITE = "zcompile dump && zcompile fns/f && zcompile many dump other && zcompile dir.zwc dir/g dir/h"
STEPS = [
    ("source beside it", ". ./dump; print $?", "dump\n0\n"),
    ("function beside it", "fpath=($PWD/fns); autoload f; f 1", "f 1\n"),
    ("function in a digest", "fpath=($PWD/dir); autoload g h; g; h", "g\nh\n"),
    ("list", "zcompile -t dump; print $?; zcompile -t many", "zwc file (read) for zsh-5.9\ndump\n0\nzwc file (read) for zsh-5.9\ndump\nother\n"),
    ("recompile, up to date", "autoload -U zrecompile; zrecompile -q -p dump; print $?", "0\n"),
    ("recompile, out of date", "touch -t 203001010000 dump; autoload -U zrecompile; zrecompile -q -p dump; print $?; touch -t 200001010000 dump; . ./dump; zcompile -t dump dump; print $?", "0\ndump\n0\n"),
]


def run(shell, script, where, functions):
    if functions:
        script = f"fpath=({functions}); {script}"
    p = subprocess.run([shell, "-fc", script], capture_output=True, timeout=30, stdin=subprocess.DEVNULL, cwd=where)
    return (p.stdout + p.stderr).decode(errors="replace")


def main():
    shells = {"bzsh": os.path.abspath(sys.argv[1]), "zsh": os.path.abspath(sys.argv[2])}
    functions = sys.argv[3] if len(sys.argv) > 3 else ""
    bad = count = 0
    for writer in shells:
        for reader in shells:
            with tempfile.TemporaryDirectory() as home:
                for name in ("dump", "other", "fns/f", "dir/g", "dir/h"):
                    path = os.path.join(home, name)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "w") as f:
                        f.write(f"print {os.path.basename(name)} $1\n")
                    os.utime(path, (10**9, 10**9))
                os.utime(os.path.join(home, "dir"), (10**9, 10**9))
                steps = [("write", WRITE, "")] + STEPS
                for i, (what, script, want) in enumerate(steps):
                    count += 1
                    got = run(shells[writer if i == 0 else reader], script, home, functions)
                    if got != want:
                        bad += 1
                        print(f"--- {writer} wrote, {reader} reads: {what}\nexpected:\n{want}got:\n{got}")
    print(f"{bad} of {count} steps failed")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
