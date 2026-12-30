#!/usr/bin/env python3
"""Checks what a login shell must do, next to zsh.

usage: login_shell.py BZSH ZSH [--login] [--during COMMAND]

--login makes BZSH this user's login shell and starts it through `login`. It needs sudo and changes
the account, so it is for a machine that is thrown away. --during runs COMMAND, such as an upgrade,
while a session is open, and then uses that session."""
import getpass, os, pty, re, select, shutil, subprocess, sys, tempfile, time

FILES = (".zshenv", ".zprofile", ".zshrc", ".zlogin", ".zlogout")
ASK = 'print -r - "0=$0 flags=$- login=$options[login] interactive=$options[interactive] as=$(emulate) level=$SHLVL"'
# How programs start a shell: name, arguments, what it reads from standard input.
STARTS = [
    ("-NAME", [], None), ("NAME", ["-l"], None), ("PATH", [], None), ("NAME", ["-i"], None),
    ("NAME", ["-c", ASK], None), ("PATH", ["-c", ASK], None), ("NAME", ["-lc", ASK], None), ("NAME", ["-l", "-c", ASK], None),
    ("NAME", ["-ilc", ASK], None), ("NAME", ["-ic", ASK], None), ("-NAME", ["-c", ASK], None),
    ("NAME", ["-c", ASK], b""), ("-NAME", ["-c", "cat; exit 3"], b"over ssh\n"), ("NAME", ["-c", "exec cat"], b"copied\n"),
    ("-NAME", [], ASK.encode() + b"\nfalse\n"), ("NAME", ["-s", "a", "b"], b"print $# $2 $0\n"), ("NAME", ["-lc", "kill -TERM $$"], b""),
]


def plain(raw):
    return re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[ -/]*[0-~])", "", raw.decode(errors="replace")).replace("\r", "")


class Session:
    def __init__(self, path, argv, env, cwd):
        self.seen = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            os.execve(path, argv, env)

    def until(self, want, limit=30):
        """Reads until the text shows, or until the end with None."""
        end = time.time() + limit
        start = len(self.seen)
        while time.time() < end:
            if want is not None and want in plain(self.seen[start:]): return True
            if select.select([self.fd], [], [], .2)[0]:
                try: data = os.read(self.fd, 65536)
                except OSError: data = b""
                if not data: return want is None
                self.seen += data
        return False

    def type(self, line): os.write(self.fd, line.encode() + b"\r")

    def end(self):
        os.close(self.fd)
        return os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])


def start(shell, how, home):
    name, args, given = how
    argv0 = name.replace("NAME", os.path.basename(shell)).replace("PATH", shell)
    env = {"HOME": home, "TERM": "xterm-256color", "PATH": "/usr/bin:/bin", "SHELL": shell, "LANG": "en_US.UTF-8"}
    if given is not None:
        p = subprocess.run([argv0, *args], executable=shell, input=given, capture_output=True, env=env, cwd=home, timeout=60)
        out, status = plain(p.stdout) + "--\n" + plain(p.stderr), p.returncode
    else:
        s = Session(shell, [argv0, *args], env, home)
        if not args or args[-1] != ASK:
            s.until("ready> ")
            s.type(ASK)
            s.until("level=")
            s.until("ready> ")
            s.type("exit 4")
        ended = s.until(None)
        status = s.end()
        # What the line editor draws is compared elsewhere.
        out = "\n".join(l for l in plain(s.seen).split("\n") if re.match(r"\.z|0=", l)) + ("" if ended else "\nnever ended")
    return out.replace(shell, "PATH").replace("bzsh", "zsh"), status


def through_login(shell):
    user = getpass.getuser()
    run = lambda *a: subprocess.run(["sudo", "-n", *a], check=True)
    with open("/etc/shells") as f:
        listed = f.read().split()
    if shell not in listed:
        run("sh", "-c", 'printf "%s\\n" "$1" >> /etc/shells', "sh", shell)
    run("chsh", "-s", shell, user)
    s = Session("/usr/bin/sudo", ["sudo", "-n", "login", "-fp", user], {**os.environ, "TERM": "xterm-256color"}, "/")
    # `login` and macOS's own startup files choose the prompt.
    s.until("% ")
    s.type('print -r - "is=$options[login] $0 $SHELL $ZSH_VERSION" $((40 + 2))')
    ok = s.until(f"is=on -{os.path.basename(shell)} {shell} 5.9 42")
    s.type("exit")
    if not (s.until(None) and ok): return ["through login:\n" + plain(s.seen)]
    s.end()
    return []


def during(shell, command, home):
    env = {"HOME": home, "TERM": "xterm-256color", "PATH": os.environ["PATH"], "LANG": "en_US.UTF-8"}
    if "FPATH" in os.environ: env["FPATH"] = os.environ["FPATH"]
    s = Session(shell, ["-" + os.path.basename(shell)], env, home)
    s.until("ready> ")
    subprocess.run(command, shell=True, check=True)
    for line, want in [
        ("print still $((40 + 2))", "still 42"), ("autoload -Uz zmv; touch a.x; zmv -n '(*).x' '$1.y'", "mv -- a.x a.y"),
        ("zmodload zsh/datetime zsh/mathfunc; print $(( EPOCHSECONDS > 9 && floor(2.5) == 2 ))yes", "1yes"),
        ("(print sub $(print shell)); /bin/echo out | cat", "out"), ("sleep 30 & kill $!; wait $!; print $?=status", "143=status"),
        ("autoload -Uz compinit; compinit -u -D; print $+functions[_ls]=ready", "1=ready"),
        (f"{shell} -fc 'print new $((1 + 1))'", "new 2"),
    ]:
        s.type(line)
        if not s.until("\n" + want): return [f"after {command!r}, {line!r} didn't show {want!r}:\n{plain(s.seen)}"]
        s.until("ready> ")
    s.type("exit")
    s.until(None)
    s.end()
    return []


def main():
    bzsh, zsh = (os.path.abspath(p) for p in sys.argv[1:3])
    more = sys.argv[3:]
    home = os.path.realpath(tempfile.mkdtemp(dir="/tmp"))
    for f in FILES:
        with open(os.path.join(home, f), "w") as out: out.write(f"print {f}\n" + ("PROMPT='ready> '\n" if f == ".zshrc" else ""))
    bad = []
    for how in STARTS:
        got, want = start(bzsh, how, home), start(zsh, how, home)
        if got != want: bad.append(f"{how}\nzsh:  {want}\nbzsh: {got}")
    print(f"{len(STARTS)} ways to start, {len(bad)} differ")
    if "--during" in more: bad += during(bzsh, more[more.index("--during") + 1], home)
    if "--login" in more: bad += through_login(bzsh)
    shutil.rmtree(home, ignore_errors=True)
    for b in bad: print("---", b)
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
