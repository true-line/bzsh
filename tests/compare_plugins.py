#!/usr/bin/env python3
"""Types into two shells with popular plugins loaded, and compares the screens, colors included.

usage: compare_plugins.py BZSH ZSH DIR

Downloads the plugins into DIR on first use. Needs `pyte`, a terminal emulator."""
import fcntl, os, pty, select, shutil, struct, subprocess, sys, tempfile, termios, time
import pyte

PLUGINS = {
    "zsh-autosuggestions": "85919cd1ffa7d2d5412f6d3fe437ebdbeeec4fc5",
    "zsh-syntax-highlighting": "018091c7374aaa1ff5dd352e9c180fbe3dcdab28",
}
ROWS, COLUMNS = 12, 60
SUGGEST = [b"echo hello world\r", b"ech", b"\x1b[C", b"\r", b"echo h", b"\x05", b"\x15ls"]
COLOR = [b'echo "a b" $HOME', b"\x15nosuchcmd x", b"\x15ls /tmp | grep a", b"\x15for i in 1", b"\x15echo 'open"]
CASES = [(["zsh-autosuggestions"], SUGGEST), (["zsh-syntax-highlighting"], COLOR), (list(PLUGINS), SUGGEST + COLOR)]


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


def session(shell, top, plugins, steps):
    home = tempfile.mkdtemp(prefix="plugins.")
    with open(home + "/.zshrc", "w") as rc:
        rc.write("PS1='%% '\nHISTFILE=~/.h HISTSIZE=100 SAVEHIST=100\n")
        rc.writelines(f"source '{top}/{p}/{p}.zsh'\n" for p in plugins)
    env = {"HOME": home, "TERM": "xterm-256color", "PATH": os.environ["PATH"], "LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"}
    if "FPATH" in os.environ:
        env["FPATH"] = os.environ["FPATH"]
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home)
        os.execve(shell, ["zsh", "-d", "-i"], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))
    screen = pyte.Screen(COLUMNS, ROWS)
    stream = pyte.ByteStream(screen)

    def settle(quiet, limit=15.0):
        """Reads until nothing has come for `quiet` seconds."""
        end = time.time() + limit
        while time.time() < end and select.select([fd], [], [], quiet)[0]:
            try:
                stream.feed(os.read(fd, 65536))
            except OSError:
                return

    settle(3.0)
    out = []
    for keys in steps:
        os.write(fd, keys)
        settle(1.0)
        out.append(picture(screen))
    os.close(fd)
    os.waitpid(pid, 0)
    shutil.rmtree(home, ignore_errors=True)
    return out


def main():
    ours, theirs, top = (os.path.abspath(p) for p in sys.argv[1:4])
    fetch(top)
    bad = total = 0
    for plugins, steps in CASES:
        got, want = session(ours, top, plugins, steps), session(theirs, top, plugins, steps)
        for keys, a, b in zip(steps, got, want):
            total += 1
            if a != b:
                bad += 1
                print(f"--- {' and '.join(plugins)}, after {keys!r}\nzsh shows:\n{b}\nbzsh shows:\n{a}")
    print(f"{total} screens, {bad} differ")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
