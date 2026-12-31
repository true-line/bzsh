#!/usr/bin/env python3
"""Runs a full-screen program from two shells and compares what the shells do to it.

usage: compare_programs.py BZSH ZSH

The program notes what it was handed: the terminal's modes and owner, open files, signals. It then switches
to raw mode, starts a server in a session of its own as well as short commands, asks the terminal questions
and reads keys. It fails the test if the modes change meanwhile or a key or an answer goes missing."""
import os, pty, select, shutil, sys, tempfile, termios, threading, time
from concurrent.futures import ThreadPoolExecutor

PROGRAM = r'''
import fcntl, os, select, signal, subprocess, sys, termios, time, tty
note = open(os.environ["NOTES"], "w")
def modes():
    m = termios.tcgetattr(0)
    # macOS notes here that typed keys are to be looked at again.
    m[3] &= ~getattr(termios, "PENDIN", 0x20000000 if sys.platform == "darwin" else 0)
    return m
mode = modes()
print("modes", [hex(m) for m in mode[:4]], mode[4:], file=note)
print("owns the terminal", os.tcgetpgrp(0) == os.getpgrp() == os.getpid(), file=note)
files = []
for f in range(64):
    try: files.append((f, hex(fcntl.fcntl(f, fcntl.F_GETFL)), os.isatty(f)))
    except OSError: pass
print("files", files, file=note)
print("ignored", [s for s in range(1, 32) if s not in (13, signal.SIGXFSZ) and signal.getsignal(s) == signal.SIG_IGN], file=note)
print("blocked", sorted(map(int, signal.pthread_sigmask(signal.SIG_BLOCK, []))), file=note)
print("environment", sorted(k for k in os.environ if k not in ("SHLVL", "_", "OLDPWD", "__CF_USER_TEXT_ENCODING")), file=note)
# Apple's /usr/bin/python3 adds to the environment and others don't, so it matters which one ran.
print("found", sys.executable, "in", os.environ["PATH"].replace(os.environ["HOME"], "~"), file=note)
server = subprocess.Popen(["sleep", "30"], start_new_session=True)
tty.setraw(0)
raw = modes()
os.write(1, b"\x1b[?1049h\x1b[c\x1b[6n<ready>")
got, end = b"", time.time() + 10
while b"q" not in got and time.time() < end:
    subprocess.run(["true"])
    if select.select([0], [], [], 0.05)[0]: got += os.read(0, 99)
    if modes() != raw: print("the modes changed", modes()[:4], file=note); break
print("read", got, file=note)
note.close()
server.kill()
server.wait()
termios.tcsetattr(0, termios.TCSADRAIN, mode)
os.write(1, b"\x1b[?1049l<done>")
'''
RAW = "import os, signal, tty; tty.setraw(0); os.kill(os.getpid(), signal."
FORKING = threading.Lock()
# How the shell is started: by the terminal, from zsh, or in place of zsh.
STARTS = {"directly": b"", "from zsh": b"$SHELL_HERE -l\r", "with exec": b"exec $SHELL_HERE -l\r"}
BEFORE = {
    "nothing before": [],
    "after a program that left raw mode on": [b"python3 -c 'import tty; tty.setraw(0)'\r"],
    "after a killed one": [f"python3 -c '{RAW}SIGKILL)'\r".encode()],
    "after a stopped one": [f"python3 -c '{RAW}SIGSTOP)'\r".encode()],
    "after one that left its input non-blocking": [b"python3 -c 'import os; os.set_blocking(0, False)'\r", b"python3 -c 'import os; print(os.get_blocking(0))'\r"],
    "with a job in the background": [b"sleep 1 &\r"],
    "with other modes set": [b"stty -isig -icanon\r"],
}


def run(shell, zsh, start, before):
    home = tempfile.mkdtemp(prefix="programs.")
    open(home + "/.zshrc", "w").write("PROMPT='ready> '\n")
    open(home + "/program.py", "w").write(PROGRAM)
    with FORKING:
        pid, fd = pty.fork()
        # The shells of other cases must not get it.
        if pid != 0: os.set_inheritable(fd, False)
    if pid == 0:
        os.chdir(home)
        env = {"HOME": home, "TERM": "xterm-256color", "LANG": "en_US.UTF-8", "PATH": os.environ["PATH"], "NOTES": home + "/notes", "SHELL_HERE": shell}
        first = zsh if start else shell
        os.execve(first, ["-" + os.path.basename(first)], env)
    seen = b""

    def read(seconds, want=None):
        nonlocal seen
        end = time.time() + seconds
        while time.time() < end and not (want and want in seen):
            if select.select([fd], [], [], 0.05)[0]:
                try: new = os.read(fd, 65536)
                except OSError: return
                seen += new
                for ask, answer in ((b"\x1b[c", b"\x1b[?1;2c"), (b"\x1b[6n", b"\x1b[1;1R")):
                    if ask in new: os.write(fd, answer)

    def type(keys, want, seconds=20):
        nonlocal seen
        read(0.4)
        seen = b""
        os.write(fd, keys)
        read(seconds, want)

    try:
        read(20, b"ready> ")
        for keys in ([start] if start else []) + before:
            type(keys, b"ready> ")
        type(b"python3 program.py\r", b"<ready>")
        for key in b"typed keys q":
            read(0.1)
            os.write(fd, bytes([key]))
        read(20, b"<done>")
        type(b"exit\r", None, 0.5)
        # On macOS that fails once the last shell has ended.
        try: os.write(fd, b"exit\rexit\r")
        except OSError: pass
        read(1)
        try: return open(home + "/notes").read()
        except OSError: return "the program did not run\n"
    finally:
        os.close(fd)
        os.waitpid(pid, 0)
        shutil.rmtree(home, ignore_errors=True)


def main():
    ours, zsh = map(os.path.abspath, sys.argv[1:3])
    bad, found = 0, set()
    cases = [(how, start, name, before) for how, start in STARTS.items() for name, before in BEFORE.items()]
    with ThreadPoolExecutor(6) as pool:
        both = [[pool.submit(run, shell, zsh, start, before) for shell in (zsh, ours)] for _, start, _, before in cases]
        for (how, _, name, _), results in zip(cases, both):
            want, got = (r.result() for r in results)
            fine = want == got and "typed keys q" in got and "the modes changed" not in got
            print("ok  " if fine else "FAIL", f"started {how}, {name}")
            found.update(l for r in (want, got) for l in r.splitlines() if l.startswith("found "))
            if not fine:
                bad += 1
                print("zsh:\n" + want + "bzsh:\n" + got)
    print(*sorted(found), sep="\n")
    sys.exit(1 if bad else 0)


main()
