#!/usr/bin/env python3
"""Plays random interactive sessions on terminals and compares the history they leave with zsh's.

usage: compare_sessions.py BZSH ZSH [FROM TO]

One or two shells share a history file, and may exit, lose their terminal or be killed. Each session
(a seed from FROM to TO, 0 to 60 if left out) runs with two zsh, two bzsh and one of each. After every
step the file must be the same, as must what `fc -l 1` shows and how the shells exit. Then come fixed
cases of a terminal that goes away in the middle of a command, and of scripts that get HUP. All files
are temporary.

On Linux, zsh with SHARE_HISTORY can read its own events back, as `ftell` starts at 0 on a file opened
for appending there. Build the reference with `fseek(out, 0, SEEK_END)` after `fdopen(fd, "a")` in
`Src/hist.c` to compare those sessions too."""
import os, pty, random, re, select, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ProcessPoolExecutor

READY = b"@R@"
RC = """PS1=$'@R@ '; PS2=; HISTFILE=$PWD/hist; HISTSIZE=%d; SAVEHIST=%d
unsetopt promptsp promptcr beep; setopt interactivecomments %s
"""
OPTIONS = """sharehistory incappendhistory incappendhistorytime noappendhistory extendedhistory histignoredups
histignorealldups histsavenodups histexpiredupsfirst histignorespace histreduceblanks histfcntllock
nohistsavebycopy histnostore histnofunctions histlexwords histfindnodups""".split()
WORDS = ["a", "b", "c d", "é", "'x  y'", '"q"', "\\\\", "#k", "x:y"]
RARE = [" echo hid", "echo 'm\rn'", "!!", "fc -W", "fc -A", "fc -R", "fc -RI", "fc -AI", "fc -WI", "print -s pushed",
        "unsetopt sharehistory", "setopt sharehistory", "setopt extendedhistory", "f() { echo hi; }", ": colon",
        "echo sp\\ ", "fc -p; echo in; fc -P", "history", "true"]
FILES = [None, None, "", "old1\nold2\n", ": 1600000000:3;ext1\n: 1600000005:0;ext2\\\nmore\n",
         "plain\n: 1700000000:0;ext\n\\:c\ntrail\\ \n"]
HANGUPS = ["", "sleep 3", "while true; do :; done", "read x", "f() { sleep 3; echo no >> after }; f", "sleep 4 & true",
           "x=$(sleep 3)", "sleep 3 | cat", "trap 'echo bye >> after' EXIT; sleep 3", "trap - HUP; sleep 3"]
SCRIPTS = ["sleep 1; echo no", "trap 'echo bye' EXIT; sleep 1; echo no", "TRAPEXIT() { echo bye $?; }; while :; do :; done",
           "f() { trap 'echo bye' EXIT; sleep 1; echo no; }; f; echo no", "zshexit() { echo hook; }; x=$(sleep 1); echo no",
           "trap 'echo got' HUP; sleep 1; echo yes", "trap '' HUP; sleep 1; echo yes", "read x; echo no",
           "trap 'echo got' HUP; trap - HUP; trap 'echo bye' EXIT; sleep 1; echo no", "sleep 1 & wait; echo no"]


class Shell:
    def __init__(self, exe, home, rc, name):
        self.seen, self.prompts = b"", 0
        own = f"{home}/z{name}"
        os.makedirs(own, exist_ok=True)
        with open(own + "/.zshrc", "w") as f:
            f.write(rc)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(home)
            env = dict(PATH="/usr/bin:/bin", HOME=home, ZDOTDIR=own, TERM="xterm", LC_ALL="C.UTF-8", TZ="UTC")
            os.execve(exe, ["zsh", "-id"], env)
        self.up = self.wait()

    def read(self, seconds):
        if not select.select([self.fd], [], [], max(0, seconds))[0]:
            return False
        try:
            got = os.read(self.fd, 65536)
        except OSError:
            return False
        self.seen += got
        return got != b""

    def wait(self):
        """Until the next prompt."""
        end = time.time() + 8
        self.prompts += 1
        while self.seen.count(READY) < self.prompts:
            if not self.read(end - time.time()):
                return False
        return True

    def type(self, line):
        os.write(self.fd, line.encode() + b"\r")

    def end(self, seconds=14, closed=False):
        """The wait status once the shell is gone, or HANG."""
        end = time.time() + seconds
        status = "HANG"
        while status == "HANG" and time.time() < end:
            if closed:
                time.sleep(0.02)
            elif not self.read(0.02):
                time.sleep(0.005)
            pid, code = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                status = code
        if status == "HANG":
            os.kill(self.pid, 9)
            os.waitpid(self.pid, 0)
        if not closed:
            os.close(self.fd)
        return status


def content(path):
    if not os.path.exists(path):
        return "no file"
    with open(path, "rb") as f:
        return re.sub(rb"(?m)^: \d{9,}:\d+;", b": T;", f.read()).decode("latin1")


def play(shells, plan):
    """What could be seen of a session, step by step."""
    home = tempfile.mkdtemp(prefix="sessions-")
    live, seen = {}, []
    if plan["file"] is not None:
        with open(home + "/hist", "w") as f:
            f.write(plan["file"])
    try:
        for n, (who, act) in enumerate(plan["steps"], 1):
            if act == "start" and who not in live:
                live[who] = Shell(shells[who % len(shells)], home, plan["rc"], who)
                if not live[who].up:
                    seen.append((n, who, "did not start"))
                    live.pop(who).end(0)
                continue
            if act == "start" or who not in live:
                continue
            shell = live[who]
            if act in ("exit", "eof", "hup", "kill"):
                if act == "exit":
                    shell.type("exit")
                elif act == "eof":
                    os.write(shell.fd, b"\x04")
                else:
                    os.kill(shell.pid, 1 if act == "hup" else 9)
                seen.append((n, who, act, live.pop(who).end()))
            else:
                shell.type(f" fc -l 1 >|out{n} 2>&1" if act == "list" else act)
                if not shell.wait():
                    seen.append((n, who, "no prompt after", act))
                    live.pop(who).end(0)
                elif act == "list":
                    seen.append((n, who, "list", content(f"{home}/out{n}")))
            seen.append((n, "file", content(home + "/hist")))
        for shell in live.values():
            shell.end(0)
        seen.append(("left", sorted(x for x in os.listdir(home) if x.startswith("hist"))))
    finally:
        shutil.rmtree(home, ignore_errors=True)
    return seen


def make_plan(seed):
    r = random.Random(seed)
    options = r.sample(OPTIONS, r.choice([0, 1, 1, 2, 2, 3, 4]))
    if r.random() < 0.45:
        options.append("sharehistory")
    steps = [(0, "start")] + ([(1, "start")] if r.random() < 0.7 else [])
    for _ in range(r.randrange(4, 16)):
        k = r.random()
        if k < 0.4:
            act = "echo " + r.choice(WORDS) + r.choice(["", " ", "1", "2"])
        elif k < 0.68:
            act = r.choice(RARE)
        elif k < 0.84:
            act = "list"
        elif k < 0.9:
            act = r.choice(["exit", "eof", "exit", "eof", "hup", "kill"])
        else:
            act = "start"
        steps.append((r.randrange(2), act))
    steps += [(0, "exit"), (1, "exit"), (2, "start"), (2, "list"), (2, "exit")]
    rc = RC % (r.choice([4, 10, 50, 50]), r.choice([0, 3, 5, 20, 50, 50]), " ".join(options))
    return dict(rc=rc, steps=steps, file=r.choice(FILES))


def compare(job):
    ours, zsh, seed = job
    plan = make_plan(seed)
    want = play([zsh, zsh], plan)
    if play([zsh, zsh], plan) != want:
        return seed, plan, None
    faults = []
    for name, shells in (("two bzsh", [ours, ours]), ("bzsh and zsh", [ours, zsh]), ("zsh and bzsh", [zsh, ours])):
        # Once more, as a time stamp can fall into the next second.
        got = play(shells, plan)
        if got != want:
            got = play(shells, plan)
        if got != want:
            faults.append((name, next(((a, b) for a, b in zip(want, got) if a != b), (len(want), len(got)))))
    return seed, plan, faults


def hang_up(exe, line, close):
    """A terminal or shell that goes away while `line` runs."""
    home = tempfile.mkdtemp(prefix="sessions-")
    try:
        shell = Shell(exe, home, RC % (50, 50, ""), 0)
        shell.type("echo one")
        shell.wait()
        if line:
            shell.type(line)
            time.sleep(0.4)
        began = time.time()
        if close:
            os.close(shell.fd)
        else:
            os.kill(shell.pid, 1)
        status = shell.end(8, close)
        return status, time.time() - began < 1.5, content(home + "/hist"), content(home + "/after")
    finally:
        shutil.rmtree(home, ignore_errors=True)


def hang_up_script(exe, script):
    pipe = subprocess.PIPE
    p = subprocess.Popen([exe, "-fc", script], stdin=pipe, stdout=pipe, stderr=subprocess.STDOUT)
    time.sleep(0.4)
    p.send_signal(1)
    status = p.wait(8)
    return status, p.stdout.read()


def main():
    if len(sys.argv) not in (3, 5):
        sys.exit(__doc__)
    ours, zsh = map(os.path.abspath, sys.argv[1:3])
    first, last = map(int, sys.argv[3:5]) if len(sys.argv) == 5 else (0, 60)
    same = unsteady = wrong = 0
    with ProcessPoolExecutor() as pool:
        for seed, plan, faults in pool.map(compare, [(ours, zsh, seed) for seed in range(first, last)]):
            if faults is None:
                unsteady += 1
            elif not faults:
                same += 1
            else:
                wrong += 1
                print(f"seed {seed}: {plan['rc']}{list(enumerate(plan['steps'], 1))}")
                for name, (a, b) in faults:
                    print(f"  {name}\n    zsh  {a}\n    here {b}")
    print(f"sessions: {same} the same, {wrong} different, {unsteady} not steady in zsh itself")
    for line in HANGUPS:
        for close in (False, True):
            a, b = hang_up(zsh, line, close), hang_up(ours, line, close)
            if a[0] == 11 and b[0] == 256:
                print(f"zsh itself crashes when it gets HUP during {line!r}")
            elif a != b:
                wrong += 1
                print(f"{'terminal closed' if close else 'HUP'} during {line!r}\n    zsh  {a}\n    here {b}")
    for script in SCRIPTS:
        a, b = hang_up_script(zsh, script), hang_up_script(ours, script)
        if a != b:
            wrong += 1
            print(f"HUP during the script {script!r}\n    zsh  {a}\n    here {b}")
    print(f"hangups: {2 * len(HANGUPS) + len(SCRIPTS)} compared")
    sys.exit(wrong > 0)


if __name__ == "__main__":
    main()
