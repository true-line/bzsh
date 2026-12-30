#!/usr/bin/env python3
"""Types into two shells with popular plugins and shell hooks loaded, and compares the screens, colors
and the messages to the terminal program included.

usage: compare_plugins.py BZSH ZSH DIR

Downloads the plugins into DIR on first use. Needs `pyte`, a terminal emulator."""
import concurrent.futures, fcntl, hashlib, os, pty, re, select, shutil, struct, subprocess, sys, tempfile, termios, time, urllib.request
import pyte

PLUGINS = {
    "zsh-autosuggestions": "85919cd1ffa7d2d5412f6d3fe437ebdbeeec4fc5",
    "zsh-syntax-highlighting": "018091c7374aaa1ff5dd352e9c180fbe3dcdab28",
}
# Shell integration of terminal programs, and nvm. The file is checked against the start of its SHA-256.
SCRIPTS = {
    "iterm2": ("gnachman/iTerm2-shell-integration/ce269a25e2555bc16b12b42d3f8cc1250e86eab2/shell_integration/zsh", "0ca563c38837a8b6"),
    "vscode": ("microsoft/vscode/1.151.1/src/vs/workbench/contrib/terminal/common/scripts/shellIntegration-rc.zsh", "28d0dac4b0b7deac"),
    "ghostty": ("ghostty-org/ghostty/v1.4.0/src/shell-integration/zsh/ghostty-integration", "c2a73f255d55fa2a"),
    "nvm": ("nvm-sh/nvm/v0.42.0/nvm.sh", "8c0bc6548cde5770"),
}
ROWS, COLUMNS = 12, 60
SUGGEST = [b"echo hello world\r", b"ech", b"\x1b[C", b"\r", b"echo h", b"\x05", b"\x15ls"]
COLOR = [b'echo "a b" $HOME', b"\x15nosuchcmd x", b"\x15ls /tmp | grep a", b"\x15for i in 1", b"\x15echo 'open"]
MARKS = [b"echo hi\r", b"false\r", b"cd /\r", b"for i in 1; do\r", b"echo $i; done\r", b"print -r -- $PS1\r"]
NVM = [b"clear; nvm ls\r", b"clear; nvm use 18\r", b"clear; node -v; nvm current\r", b"clear; nvm use 99\r"]
# The inner shells are one Terminal window that is opened again.
AGAIN = [b"clear; $ME -d -i\r", b"echo first\r", b"exit\r", b"clear; $ME -d -i\r", b"\x1b[A\x1b[A", b"\x15echo $HISTFILE:t\r", b"exit\r"]
CASES = [
    (["zsh-autosuggestions"], SUGGEST, {}),
    (["zsh-syntax-highlighting"], COLOR, {}),
    (list(PLUGINS), SUGGEST + COLOR, {}),
    (["iterm2"], MARKS, {"TERM_PROGRAM": "iTerm.app"}),
    (["vscode"], MARKS, {"TERM_PROGRAM": "vscode", "VSCODE_INJECTION": "1", "VSCODE_NONCE": "n"}),
    (["ghostty"], MARKS, {"TERM_PROGRAM": "ghostty", "GHOSTTY_SHELL_FEATURES": "cursor,title"}),
    (["nvm"], NVM, {}),
]
if os.path.exists("/etc/zshrc_Apple_Terminal"):
    CASES.append((["/etc/zshrc"], MARKS + AGAIN, {"TERM_PROGRAM": "Apple_Terminal", "TERM_SESSION_ID": "TEST-1"}))


def fetch(top):
    for name, commit in PLUGINS.items():
        path = os.path.join(top, name)
        if not os.path.isdir(path):
            subprocess.run(["git", "init", "-q", path], check=True)
            subprocess.run(["git", "-C", path, "fetch", "-q", "--depth", "1", f"https://github.com/zsh-users/{name}", commit], check=True)
            subprocess.run(["git", "-C", path, "checkout", "-q", "FETCH_HEAD"], check=True)
        head = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        if head != commit:
            sys.exit(f"compare_plugins: {path} is not at {commit}")
    for name, (path, digest) in SCRIPTS.items():
        to = os.path.join(top, name + ".zsh")
        if not os.path.exists(to):
            with urllib.request.urlopen(f"https://raw.githubusercontent.com/{path}", timeout=60) as r:
                data = r.read()
            with open(to, "wb") as f:
                f.write(data)
        with open(to, "rb") as f:
            if not hashlib.sha256(f.read()).hexdigest().startswith(digest):
                sys.exit(f"compare_plugins: {to} is not the pinned one")


def source_of(top, plugin):
    if plugin.startswith("/"):
        return plugin
    return f"{top}/{plugin}.zsh" if plugin in SCRIPTS else f"{top}/{plugin}/{plugin}.zsh"


def install_nodes(home):
    """Two versions of node as nvm keeps them, with programs that only say which one they are."""
    for version in ("v18.1.0", "v20.11.0"):
        path = f"{home}/.nvm/versions/node/{version}/bin"
        os.makedirs(path)
        for name, said in (("node", version), ("npm", "10.2.4")):
            with open(f"{path}/{name}", "w") as f:
                f.write(f"#!/bin/sh\necho {said}\n")
            os.chmod(f"{path}/{name}", 0o700)


def picture(screen):
    lines = []
    for y in range(ROWS):
        row = [screen.buffer[y][x] for x in range(COLUMNS)]
        text = "".join(c.data for c in row).rstrip()
        runs, last = [], None
        for c in row[:len(text)]:
            look = c.fg + ("+bold" if c.bold else "") + ("+underline" if c.underscore else "")
            if look != last:
                runs.append(look + ":")
            runs[-1] += c.data
            last = look
        if text:
            lines.append(f"{y}: " + " ".join(runs))
    return "\n".join(lines + [f"cursor {screen.cursor.y},{screen.cursor.x}"])


def session(shell, top, plugins, steps, more):
    home = os.path.realpath(tempfile.mkdtemp(prefix="plugins."))
    install_nodes(home)
    with open(home + "/.zshrc", "w") as rc:
        rc.write("PS1='%% '\nHISTFILE=~/.h HISTSIZE=100 SAVEHIST=100\n")
        rc.writelines(f"source '{source_of(top, p)}'\n" for p in plugins)
        if "/etc/zshrc" in plugins:
            rc.write("PS1='%% '\n")
    env = {"HOME": home, "TERM": "xterm-256color", "PATH": os.environ["PATH"], "LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8", "ME": shell, "NVM_DIR": home + "/.nvm"}
    env.update(more)
    if "FPATH" in os.environ:
        env["FPATH"] = os.environ["FPATH"]
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home)
        os.execve(shell, ["zsh", "-d", "-i"], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))
    screen = pyte.Screen(COLUMNS, ROWS)
    stream = pyte.ByteStream(screen)
    seen = [b""]

    def settle(quiet, limit=15.0):
        """Reads until nothing has come for `quiet` seconds."""
        end = time.time() + limit
        while time.time() < end and select.select([fd], [], [], quiet)[0]:
            try:
                got = os.read(fd, 65536)
            except OSError:
                return
            seen[0] += got
            stream.feed(re.sub(rb"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", b"", got))

    def messages():
        """What the terminal program was told, without what differs from one run to the next."""
        told = b"\n".join(re.findall(rb"\x1b\]([^\x07\x1b]*)", seen[0])).decode("utf-8", "replace")
        seen[0] = b""
        return re.sub(r"\d{5,}", "N", told)

    settle(3.0)
    out = []
    for keys in steps:
        os.write(fd, keys)
        settle(3.0 if "nvm" in plugins else 1.0)
        shown = picture(screen) + "\n" + messages()
        out.append(re.sub(r"(?<=Restored session: ).*", "...", shown.replace(home, "~")))
    os.close(fd)
    os.waitpid(pid, 0)
    shutil.rmtree(home, ignore_errors=True)
    return out


def main():
    ours, theirs, top = (os.path.abspath(p) for p in sys.argv[1:4])
    fetch(top)
    bad = total = 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        runs = [[pool.submit(session, shell, top, *case) for shell in (ours, theirs)] for case in CASES]
    for (plugins, steps, _), (first, second) in zip(CASES, runs):
        got, want = first.result(), second.result()
        for keys, a, b in zip(steps, got, want):
            total += 1
            if a != b:
                bad += 1
                print(f"--- {' and '.join(plugins)}, after {keys!r}\nzsh shows:\n{b}\nbzsh shows:\n{a}")
    print(f"{total} screens, {bad} differ")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
