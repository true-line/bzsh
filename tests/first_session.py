#!/usr/bin/env python3
"""Starts a shell on a terminal the way a first user would, and types a few things into it.

usage: first_session.py SHELL

The shell is a login shell with the system's own /etc/zprofile and /etc/zshrc and an ordinary
~/.zshrc. Every step waits for its result. Any message about something missing fails the test."""
import fcntl, os, pty, re, select, shutil, struct, sys, tempfile, termios, time

ZSHRC = r"""
autoload -Uz compinit vcs_info add-zsh-hook
compinit -u
add-zsh-hook precmd vcs_info
setopt prompt_subst hist_ignore_dups share_history auto_cd
zstyle ':vcs_info:git:*' formats ' (%b)'
zstyle ':completion:*' menu select
PROMPT='%F{green}%1~%f${vcs_info_msg_0_} ready> '
alias greet='echo greetings'
bindkey -e
"""
BAD = re.compile(rb"command not found|no such (?:hash|file|widget|keymap)|not ported|bad (?:option|pattern)|parse error|failed to load|file not found")
READY = b"ready> "
# Name, keys, what must then show.
STEPS = [
    ("a command", b"echo $((40 + 2))-ok\r", b"42-ok"),
    ("an alias", b"greet\r", b"greetings"),
    ("the arrow keys", b"\x1b[A\x1b[A\x1b[B\x1b[A\r", b"42-ok"),
    ("Tab for a command", b"whenc\t -w cd\r", b"cd: builtin"),
    ("Tab for a file", b"cat only-f\t\r", b"inside the file"),
    ("input after Tab", b"[[ -t 0 ]]; echo $?-input\r", b"0-input"),
    ("input that was left non-blocking", b"python3 -c 'import os; os.set_blocking(0, False)'\rpython3 -c 'import os; print(os.get_blocking(0), 6 * 7)'\r", b"True 42"),
    ("editing", b"echo wrld-ok\x1b[D\x1b[D\x1b[D\x1b[D\x1b[D\x1b[Do\r", b"world-ok"),
    ("several lines", b"for i in 1 2 3; do\recho n$i\rdone\r", b"n3"),
    ("Ctrl-C", b"sleep 30\r\x03echo $?-after\r", b"130-after"),
    ("Ctrl-Z", b"sleep 30\r\x1a", b"suspended"),
    ("fg and Ctrl-C", b"fg\r\x03echo $?-again\r", b"130-again"),
]


def plain(raw):
    return re.sub(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[ -/]*[0-~])", b"", raw)


class Session:
    def __init__(self, shell, home):
        self.all = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(home)
            env = {"HOME": home, "TERM": "xterm-256color", "LANG": "en_US.UTF-8", "PATH": os.environ["PATH"], "TERM_PROGRAM": "Apple_Terminal"}
            os.execve(shell, ["-" + os.path.basename(shell)], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))

    def until(self, want, start, limit=20.0):
        """Reads until the texts in `want` show in that order after `start`; false when the time is up."""
        end = time.time() + limit
        shown = re.compile(b".*?".join(map(re.escape, want)), re.S)
        while not shown.search(plain(self.all[start:])):
            if time.time() > end:
                return False
            if select.select([self.fd], [], [], 0.1)[0]:
                try:
                    self.all += os.read(self.fd, 65536)
                except OSError:
                    return bool(shown.search(plain(self.all[start:])))
        return True

    def pause(self, seconds):
        """Waits, but reads on: on macOS the shell can't change the terminal's mode before its output is read."""
        self.until([b"\0"], len(self.all), seconds)

    def type(self, keys):
        self.pause(0.3)
        # Keys after Enter are for what starts then, so give it time. Those after Ctrl-C are for the next prompt.
        for part in re.split(rb"(?<=[\r\x03])", keys):
            start = len(self.all)
            os.write(self.fd, part)
            if part.endswith(b"\x03"):
                self.until([READY], start)
            self.pause(0.4)


def main():
    home = tempfile.mkdtemp(prefix="first-session.")
    failures = []
    try:
        with open(home + "/.zshrc", "w") as f:
            f.write(ZSHRC)
        with open(home + "/only-file", "w") as f:
            f.write("inside the file\n")
        s = Session(os.path.abspath(sys.argv[1]), home)
        if not s.until([READY], 0, 60):
            failures.append("no prompt")
        else:
            for name, keys, want in STEPS:
                start = len(s.all)
                s.type(keys)
                ok = s.until([want, READY], start)
                print("ok  " if ok else "FAIL", name)
                if not ok:
                    failures.append(name)
                    os.write(s.fd, b"\x03")
                    s.pause(0.5)
            os.write(s.fd, b"exit 3\r")
            end, status = time.time() + 10, None
            while status is None and time.time() < end:
                s.pause(0.1)
                pid, code = os.waitpid(s.pid, os.WNOHANG)
                status = os.waitstatus_to_exitcode(code) if pid else None
            if status != 3:
                failures.append(f"exit status {status}, not 3")
        for line in plain(s.all).splitlines():
            if BAD.search(line):
                failures.append("message: " + line.decode("utf-8", "replace").strip())
        if failures:
            print("\n".join(failures))
            print("---- everything it printed ----")
            print(plain(s.all).decode("utf-8", "replace"))
    finally:
        shutil.rmtree(home, ignore_errors=True)
    sys.exit(1 if failures else 0)


main()
