#!/usr/bin/env python3
"""Starts a program and a subshell over and over from interactive shells on terminals of their own, many at once.

usage: start_many.py SHELL [ROUNDS]

Each gets a process group and the terminal, as at a prompt. None may fail to start."""
import os, pty, re, select, shutil, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

FORKING = threading.Lock()
SHELLS = 8


def run(shell, rounds):
    home = tempfile.mkdtemp(prefix="start.")
    open(home + "/.zshrc", "w").write("PROMPT='ready> '\n")
    os.symlink("/usr/bin/true", home + "/program")
    with FORKING:
        pid, fd = pty.fork()
        if pid != 0: os.set_inheritable(fd, False)
    if pid == 0:
        os.chdir(home)
        os.execve(shell, [os.path.basename(shell), "-i"], {"HOME": home, "TERM": "xterm-256color", "PATH": "/usr/bin:/bin"})
    seen = b""

    def read(want, seconds):
        nonlocal seen
        end = time.time() + seconds
        while time.time() < end and not re.search(want, seen):
            if select.select([fd], [], [], 0.1)[0]:
                try: seen += os.read(fd, 65536)
                except OSError: return

    try:
        read(rb"ready> ", 20)
        seen = b""
        os.write(fd, b"bad=0; for i in {1..%d}; do $HOME/program || (( bad++ )); (exit 0) || (( bad++ )); done; print failed=$bad.\r" % rounds)
        read(rb"failed=\d+\.", 120)
        found = re.search(rb"failed=(\d+)\.", seen)
        said = [l for l in seen.decode(errors="replace").splitlines() if "/program" in l and "for i in" not in l]
        return int(found[1]) if found else -1, said
    finally:
        os.close(fd)
        os.waitpid(pid, 0)
        shutil.rmtree(home, ignore_errors=True)


def main():
    shell, rounds = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1000
    with ThreadPoolExecutor(SHELLS) as pool:
        results = list(pool.map(lambda _: run(shell, rounds), range(SHELLS)))
    said = [l for _, lines in results for l in lines]
    print(f"{SHELLS} shells, {rounds} programs and subshells each; failed: {[n for n, _ in results]}")
    print(*said[:20], sep="\n")
    sys.exit(1 if said or any(n for n, _ in results) else 0)


main()
