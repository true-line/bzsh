#!/usr/bin/env python3
"""Compares job control in tools/jobcheck with a real zsh, on pseudo-terminals.

Usage: compare_jobs.py PATH_TO_JOBCHECK PATH_TO_ZSH [NAME]

Both shells get the same lines and keys. Process ids are replaced before comparing.
"""
import difflib
import multiprocessing
import os
import re
import select
import signal
import sys
import time

PROMPT = re.compile(rb"\[(\d+)\]> ")
STOP, INT, QUIT = b"\x1a", b"\x03", b"\x1c"

# Each step is a line to run, (line, key) to press a key once the job has the terminal, or a number of
# seconds to wait.
CASES = {
    "stop, list and resume": [("sleep 1", STOP), "jobs", "jobs -l", "jobs -p", "jobs -d", "fg", "jobs"],
    "stop a pipeline": [("sleep 1 | cat", STOP), "jobs", "jobs -l", "jobs -p", "fg"],
    "bg": [("sleep 0.3", STOP), "bg", "bg", 0.6, "jobs"],
    "bg on a running job": ["sleep 5 &", "bg", "kill %1", 0.2, "jobs"],
    "current and previous": [("sleep 21", STOP), ("sleep 22", STOP), ("sleep 23", STOP), "jobs", "bg %1", "jobs",
                             "kill -KILL %2", 0.2, "jobs", "kill -KILL %1", 0.2, "kill -KILL %3", 0.2, "jobs"],
    "new background jobs": ["sleep 21 &", "sleep 22 &", "sleep 23 &", "jobs", "kill %2", 0.2, "jobs", "kill %3", 0.2,
                            "jobs", "kill %1", 0.2, "jobs"],
    "background after a stop": [("sleep 21", STOP), "sleep 22 &", "sleep 23 &", "jobs", "kill -KILL %1", 0.2, "jobs",
                                "kill %2", 0.2, "kill %3", 0.2],
    "finished jobs": ["true &", 0.2, "false &", 0.2, "sleep 0.2 | false &", 0.5, "false | sleep 0.2 &", 0.5],
    "signals": [x for name in ("HUP", "INT", "KILL", "USR1", "PIPE", "ALRM", "QUIT", "SEGV", "TRAP")
                for x in ("sleep 30 &", 0.1, f"kill -{name} %1", 0.2)],
    "stop signals": ["sleep 30 &", "kill -STOP %1", 0.2, "jobs", "kill -CONT %1", 0.2, "jobs", "kill -TTIN %1", 0.2,
                     "jobs -s", "jobs -r", "kill %1", 0.2],
    "keys": [("sleep 30", INT), ("sleep 30 | cat", INT), "jobs"],
    "mixed states": ["false | sleep 21 | true &", 0.2, "jobs", "jobs -l", "jobs -p", "kill %1", 0.2],
    "names": ["sleep 21 &", "sleep 22 | cat &", "jobs %sl", "jobs %?22", "jobs %?1", "jobs %nope", "jobs %?nope", "jobs %9",
              "jobs %-", "jobs %+", "jobs %%", "jobs %", "jobs sleep", "kill %nope", "kill %1", 0.2, "kill %2", 0.2, "jobs %-", "jobs %+"],
    "no jobs": ["fg", "bg", "disown", "fg %1", "jobs", "jobs %1"],
    "disown": ["sleep 0.5 &", "disown", "jobs", ("sleep 1", STOP), "disown", "jobs"],
    "wait": ["sleep 0.3 &", "wait", "sleep 0.3 &", "sleep 0.2 &", "wait", "jobs"],
    "long list": ["setopt longlistjobs", "sleep 0.2 | sleep 0.3 &", 0.6, ("sleep 1 | cat", STOP), "bg", 1.2, ("sleep 1", STOP), "fg"],
    "posix jobs": ["setopt posixjobs", ("sleep 0.5 | cat", STOP), "bg", 0.8, ("sleep 0.5", STOP), "fg"],
    "print exit value": ["setopt printexitvalue", "env false", "env true", "env false | env true", "env true | env false",
                         "env false &", 0.2, ("sleep 30", INT), ("env false | sleep 30", STOP), "kill -KILL %1", 0.2],
    "no notify": ["setopt nonotify", "sleep 0.1 &", 0.3, "sleep 0.1 &", 0.3, "jobs"],
    "posix builtins": ["setopt posixbuiltins", "fg", "jobs %nope", "jobs %1"],
    "pipefail": ["setopt pipefail", "false | true", "true | false", "true | true"],
    "many processes": ["sleep 1 | " + " | ".join(["sleep 1.2345678"] * 7) + " &", "jobs", "jobs -l", "jobs -p", 1.8],
    "ten jobs": [f"sleep 3{i} | sleep 4{i} &" for i in range(10)] + ["jobs -l", "jobs"] + [x for i in range(1, 11) for x in (f"kill %{i}", 0.15)],
    "exit with jobs": ["sleep 30 &", "sleep 31 &"],
}


class Terminal:
    def __init__(self, argv, env):
        pid, self.fd = os.forkpty()
        if pid == 0:
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # Python ignores it, and children keep that
            try:
                os.execve(argv[0], argv, env)
            finally:
                os._exit(127)
        self.pid = pid
        self.seen = b""

    def read(self, seconds):
        if not select.select([self.fd], [], [], seconds)[0]:
            return False
        try:
            data = os.read(self.fd, 65536)
        except OSError:  # Linux reports the closed terminal as EIO
            return None
        self.seen += data
        return bool(data) or None

    def prompt(self, timeout=8):
        """Everything up to the next prompt. A notice may follow it, and belongs to what comes next."""
        end = time.monotonic() + timeout
        while not (m := PROMPT.search(self.seen)):
            if time.monotonic() > end:
                raise TimeoutError(self.seen)
            if self.read(0.05) is None:
                raise EOFError(self.seen)
        out, self.seen = self.seen[:m.end()], self.seen[m.end():]
        return out

    def pause(self, seconds):
        """Collects what is printed while nothing is typed."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.read(0.02)

    def press_when_running(self, line, key):
        shell = os.tcgetpgrp(self.fd)
        os.write(self.fd, line.encode() + b"\n")
        end = time.monotonic() + 5
        while os.tcgetpgrp(self.fd) == shell and time.monotonic() < end:
            time.sleep(0.005)
        time.sleep(0.15)  # let every process in the pipeline start
        os.write(self.fd, key)


def session(argv, env, steps):
    """What the terminal showed."""
    t = Terminal(argv, env)
    out = []
    step = "the start"
    try:
        t.prompt()
        for step in steps:
            if isinstance(step, (int, float)):
                t.pause(step)
                os.write(t.fd, b"\n")
            elif isinstance(step, tuple):
                t.press_when_running(*step)
            else:
                os.write(t.fd, step.encode() + b"\n")
            out.append(t.prompt())
        os.write(t.fd, b"exit\n")
        end = time.monotonic() + 5
        while time.monotonic() < end and t.read(0.05) is not None:
            pass
        out.append(t.seen)
    except (TimeoutError, EOFError) as e:
        out.append(b"\nNO PROMPT AFTER: " + e.args[0])
        os.kill(t.pid, signal.SIGKILL)
    except OSError as e:  # the shell left, and its terminal is gone
        t.pause(0.5)
        status = os.waitstatus_to_exitcode(os.waitpid(t.pid, 0)[1])
        os.close(t.fd)
        out.append(t.seen + f"\nTERMINAL GONE at {step}: {e}, exit status {status}\n".encode())
        return tidy(b"".join(out))
    os.close(t.fd)
    os.waitpid(t.pid, 0)
    return tidy(b"".join(out))


def tidy(out):
    """The lines and the statuses in the prompts. Prompts are taken out of the lines, because a notice may
    come just before or just after one."""
    text = out.replace(b"\r", b"").decode(errors="replace")
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text)
    statuses = re.findall(r"\[(\d+)\]> ", text)
    text = re.sub(r"\[\d+\]> ", "", text)
    text = re.sub(r"\b\d{3,}\b", "PID", text)
    text = re.sub(r"^zsh: (fg|bg|jobs|disown|kill|wait): ", r"\1: ", text, flags=re.M)
    return [x for x in text.split("\n") if x.strip()] + ["statuses: " + " ".join(statuses)]


def compare(ours, zsh, name):
    env = {"PATH": "/bin:/usr/bin", "TERM": "dumb", "LC_ALL": "C", "HOME": "/", "PS1": "[%?]> "}
    options = [x for o in ("nocheckjobs", "nopromptsp", "nopromptcr") for x in ("-o", o)]
    real = session([zsh, "-f", "-i", "+Z"] + options, env, CASES[name])
    mine = session([ours], env, CASES[name])
    return list(difflib.unified_diff(real, mine, "zsh", "ours", lineterm="", n=2))


def main(ours, zsh, only=""):
    os.chdir("/")
    names = [n for n in CASES if only in n]
    failed = 0
    with multiprocessing.get_context("fork").Pool(4) as pool:
        for name, diff in zip(names, pool.starmap(compare, [(ours, zsh, n) for n in names], 1)):
            failed += bool(diff)
            print("\n    ".join([("FAIL " if diff else "ok   ") + name] + diff))
    print(f"{len(names) - failed} of {len(names)} the same")
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.exit(main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), *sys.argv[3:]))
