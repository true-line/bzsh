# Temporary: runs OpenCode from two shells on macOS. usage: tmp_opencode.py OPENCODE_DIR SHELL...
import fcntl, os, pty, pyte, re, select, signal, struct, subprocess, sys, termios, time
folder, shells = sys.argv[1], sys.argv[2:]


def ps():
    return subprocess.run(["ps", "-axo", "pid,ppid,pgid,tpgid,stat,tty,command"], capture_output=True, text=True).stdout.splitlines()


def stop_servers():
    out = subprocess.run(["pgrep", "-f", folder + "/opencode serve"], capture_output=True, text=True).stdout
    for p in map(int, out.split()):
        try: os.kill(p, signal.SIGTERM)
        except OSError: pass
    time.sleep(1.5)


def run(shell, how, answers, home, label):
    os.makedirs(home, exist_ok=True)
    open(home + "/.zshrc", "w").write("PROMPT='ready> '\n")
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home)
        env = {"HOME": home, "TERM": "xterm-256color", "LANG": "en_US.UTF-8", "PATH": folder + ":" + os.environ["PATH"], "TERM_PROGRAM": "Apple_Terminal", "B": shell}
        first = shell if how == "direct" else "/bin/zsh"
        os.execve(first, ["-" + os.path.basename(first)], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 41, 112, 0, 0))
    screen = pyte.Screen(112, 41)
    stream = pyte.ByteStream(screen)

    def read(seconds):
        end = time.time() + seconds
        while time.time() < end:
            if select.select([fd], [], [], 0.05)[0]:
                try: new = os.read(fd, 65536)
                except OSError: return
                if answers:
                    for ask, answer in ((b"\x1b[6n", b"\x1b[1;1R"), (b"\x1b[c", b"\x1b[?1;2c")):
                        os.write(fd, answer * new.count(ask))
                try: stream.feed(re.sub(rb"\x1b_.*?\x1b\\|\x1bP.*?\x1b\\|\x1b\[[<>=?][0-9;$]*[upqm]", b"", new))
                except Exception: pass

    text = lambda: "\n".join(l.rstrip() for l in screen.display if l.strip())
    read(3)
    if how != "direct":
        os.write(fd, (b"exec " if how == "exec" else b"") + b"$B -l\r")
        read(3)
    os.write(fd, b"opencode\r")
    end = time.time() + 40
    while "Ask anything" not in text() and time.time() < end: read(0.5)
    drawn = "Ask anything" in text()
    read(2)
    os.write(fd, b"hello there")
    read(3)
    typed = drawn and "hello there" in text()
    print("ok  " if typed else "FAIL", label, f"drawn={drawn} typed={typed} lflag={hex(termios.tcgetattr(fd)[3])} foreground={os.tcgetpgrp(fd)}", flush=True)
    if not typed:
        print(text()[-1500:])
        print("\n".join("  " + l[:150] for l in ps() if "opencode" in l or "zsh" in l), flush=True)
    os.write(fd, b"\x03")
    read(1)
    os.write(fd, b"\x03")
    read(1)
    os.close(fd)
    try: os.kill(pid, signal.SIGHUP)
    except OSError: pass
    os.waitpid(pid, 0)


n = 0
for how in ("direct", "nested", "exec"):
    for shell in shells:
        for answers in (True, False):
            n += 1
            home = os.environ["RUNNER_TEMP"] + f"/home{n}"
            stop_servers()
            for state in ("fresh server", "server running"):
                run(shell, how, answers, home, f"{os.path.basename(shell)} {how} answers={answers} {state}")
stop_servers()
