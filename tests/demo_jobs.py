#!/usr/bin/env python3
"""Drives bzdemo on a real pseudo-terminal. Usage: demo_jobs.py PATH_TO_BZDEMO

Works on macOS and Linux with only the standard library.
"""
import os
import re
import select
import signal
import sys
import termios
import time

MODE_CHANGED = 99
PROMPT = re.compile(rb"\[(\d+)\]> $")


class Shell:
    def __init__(self, path):
        # Keep our own copy of the terminal side so its settings can be read after the shell exits.
        self.master, self.slave = os.openpty()
        self.before = termios.tcgetattr(self.slave)
        self.pid = os.fork()
        if self.pid == 0:
            self.run_session(path)
        self.seen = b""

    def run_session(self, path):
        """Runs the shell under a session leader, as Terminal does with login(1).

        macOS tears the terminal down when the session leader exits, so the leader checks the
        settings the shell left behind.
        """
        os.close(self.master)
        os.login_tty(self.slave)
        shell = os.fork()
        if shell == 0:
            os.execv(path, [path])
        _, status = os.waitpid(shell, 0)
        code = os.waitstatus_to_exitcode(status)
        os._exit(code if code != 0 else MODE_CHANGED if termios.tcgetattr(0) != self.before else 0)

    def finish(self, timeout=10):
        """Waits for the session to end. Keeps reading, because macOS drains output before exit."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                return os.waitstatus_to_exitcode(status)
            if select.select([self.master], [], [], 0.05)[0]:
                try:
                    os.read(self.master, 65536)
                except OSError:  # Linux reports the closed terminal as EIO
                    pass
        raise AssertionError("the shell did not exit")

    def until(self, pattern, timeout=10):
        end = time.monotonic() + timeout
        while True:
            m = pattern.search(self.seen)
            if m:
                out, self.seen = self.seen[: m.end()], self.seen[m.end():]
                return m, out
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError(f"timed out waiting for {pattern.pattern!r}; saw {self.seen!r}")
            if select.select([self.master], [], [], left)[0]:
                self.seen += os.read(self.master, 65536)

    def prompt(self):
        m, out = self.until(PROMPT)
        return int(m.group(1)), out

    def send(self, data):
        os.write(self.master, data)

    def run(self, line):
        self.send(line + b"\n")
        return self.prompt()

    def key_after_start(self, line, key):
        """Starts a foreground job, waits until it owns the terminal, then presses a key."""
        shell_group = os.tcgetpgrp(self.master)
        self.send(line + b"\n")
        end = time.monotonic() + 10
        while os.tcgetpgrp(self.master) == shell_group:
            assert time.monotonic() < end, "the job never got the terminal"
            time.sleep(0.01)
        time.sleep(0.2)  # let every process in the pipeline start
        self.send(key)
        return self.prompt()


def main(path):
    sh = Shell(path)
    passed = 0

    def check(name, ok, detail=""):
        nonlocal passed
        if not ok:
            os.kill(sh.pid, signal.SIGKILL)
            sys.exit(f"FAIL {name}: {detail!r}")
        passed += 1
        print(f"ok   {name}")

    sh.prompt()
    st, out = sh.run(b"echo hello world | tr a-z A-Z | cat")
    check("pipeline", st == 0 and b"HELLO WORLD" in out, (st, out))
    st, out = sh.run(b"false")
    check("exit status", st == 1, st)
    st, out = sh.run(b"no-such-program")
    check("missing program is 127", st == 127, (st, out))
    st, out = sh.run(b"yes | head -1")
    check("SIGPIPE ends the writer", st == 0 and b"y" in out, (st, out))

    st, out = sh.key_after_start(b"sleep 30 | sleep 30", b"\x03")
    check("Ctrl-C kills the job, not the shell", st == 128 + signal.SIGINT, (st, out))
    sh.send(b"\x03")
    st, out = sh.prompt()
    check("Ctrl-C at the prompt gives a new prompt", st == 130, (st, out))

    st, out = sh.key_after_start(b"sleep 1 | cat", b"\x1a")
    check("Ctrl-Z stops the job", st == 128 + signal.SIGTSTP and b"stopped" in out, (st, out))
    st, out = sh.run(b"jobs")
    check("the stopped job is listed", b"sleep 1 | cat" in out, out)
    st, out = sh.run(b"fg")
    check("fg resumes it to completion", st == 0, (st, out))

    st, out = sh.run(b"sub echo from subshell | tr a-z A-Z")
    check("subshell runs a pipeline", st == 0 and b"FROM SUBSHELL" in out, (st, out))
    st, out = sh.run(b"sub false")
    check("subshell passes its status on", st == 1, st)

    st, out = sh.key_after_start(b"sub sleep 30 | sleep 30", b"\x03")
    check("Ctrl-C reaches programs inside a subshell", st == 128 + signal.SIGINT, (st, out))
    leftover = os.popen("ps -A -o args=").read().splitlines().count("sleep 30")
    check("no program outlives its job", leftover == 0, leftover)

    # Wait for raw mode by reading: macOS holds the mode change until the terminal's output is read.
    sh.send(b"key\n")
    sh.until(re.compile(rb"press a key\r\n"))
    sh.send(b"\x03")
    st, out = sh.prompt()
    check("raw mode reads Ctrl-C as a byte", b"first 3" in out, out)
    sh.send(b"edit\n")
    sh.until(re.compile(rb"editing, eof 4\r\n"))
    now = termios.tcgetattr(sh.slave)
    check("the editor's mode keeps Ctrl-C a signal", now[3] & termios.ISIG and not now[3] & (termios.ICANON | termios.ECHO), now)
    for typed, shown in [(b"\r", b"char 13"), (b"\n", b"char 10"), (b"\xc3\xa9", b"char 233"), (b"\xf0\x9f\x98\x80", b"char 128512"),
                         (b"\xe2\x82", b"partial"), (b"\xff", b"bad"), (b"\x1a", b"char 26"), (b"\x03", b"interrupted")]:
        sh.send(typed)
        _, out = sh.until(re.compile(rb"(char \d+|partial|bad|interrupted)\r\n"))
        check(f"typing {typed!r}", out.strip().endswith(shown), out)
    sh.send(b"q")
    sh.prompt()
    check("leaving the editor's mode", termios.tcgetattr(sh.slave) == sh.before)
    st, out = sh.run(b"stty -echo -icanon")
    check("a job's terminal changes do not leak", termios.tcgetattr(sh.slave) == sh.before)

    sh.send(b"exit\n")
    code = sh.finish()
    check("exit", code in (0, MODE_CHANGED), code)
    check("terminal settings are restored", code == 0, code)
    print(f"{passed} passed")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]))
