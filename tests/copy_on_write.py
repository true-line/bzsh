#!/usr/bin/env python3
"""Checks `setopt copyonwrite` on macOS, where it matters: which copies share their blocks with the original,
and that what `cp` and `git worktree add` leave behind is otherwise the same as without the option.

    tests/copy_on_write.py BZSH
"""
import fcntl
import os
import pathlib
import stat
import struct
import subprocess
import sys
import tempfile
import time

F_LOG2PHYS_EXT = 65
GIT = "git -c user.name=t -c user.email=t@example.com -c init.defaultBranch=main "
problems = 0


def place(path):
    """Where the first byte of a file is on the disk."""
    with open(path, "rb") as f:
        os.fsync(f.fileno())
        return struct.unpack("=Iqq", fcntl.fcntl(f, F_LOG2PHYS_EXT, struct.pack("=Iqq", 0, 4096, 0)))[2]


def check(what, ok, more=""):
    global problems
    problems += not ok
    print("ok  " if ok else "BAD ", what, "" if ok else more)


def run(shell, script, where, option="setopt copy_on_write; "):
    p = subprocess.run([shell, "-fc", option + script], cwd=where, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return p.stdout + p.stderr + f"={p.returncode}"


def copies(shell, d):
    (d / "a").write_bytes(os.urandom(100000))
    os.utime(d / "a", (1e9, 1e9))
    (d / "dir/sub").mkdir(parents=True)
    (d / "dir/sub/x").write_bytes(os.urandom(50000))
    (d / "dir/link").symlink_to("sub/x")
    out = run(shell, "cp a b; (cp a c); cp a d | cat; print -n $(cp a e); f() { cp a g }; f; cp a h & wait; cp -R dir dir2; /bin/cp a i; exec cp a j", d)
    check("cp prints nothing", out == "=0", out)
    for name in "bcdeghij":
        check(f"cp shares {name}", place(d / "a") == place(d / name))
        check(f"the bytes of {name}", (d / "a").read_bytes() == (d / name).read_bytes())
    check("cp -R shares", place(d / "dir/sub/x") == place(d / "dir2/sub/x"))
    check("cp -R copies links", os.readlink(d / "dir2/link") == "sub/x")
    print("     a clone's age in seconds:", round(time.time() - (d / "b").stat().st_mtime))
    with open(d / "b", "r+b") as f:
        f.write(b"changed")
    check("a change stays in the copy", (d / "a").read_bytes()[:7] != b"changed")

    # What is there already is written to, not replaced.
    (d / "old").write_bytes(b"old")
    os.link(d / "old", d / "other_name")
    (d / "to_old").symlink_to("old")
    out = run(shell, "cp a to_old", d)
    check("cp writes through a link", out == "=0" and (d / "to_old").is_symlink() and (d / "other_name").read_bytes() == (d / "a").read_bytes(), out)
    # Modes and flags are those of a plain copy, also inside a folder.
    for name, mode, flags in [("usual", 0o644, 0), ("group", 0o664, 0), ("setuid", 0o4755, 0), ("locked", 0o644, stat.UF_IMMUTABLE), ("hidden", 0o644, stat.UF_HIDDEN)]:
        box = d / f"box_{name}"
        (box / "in").mkdir(parents=True)
        file = box / "in/f"
        file.write_bytes(os.urandom(9000))
        file.chmod(mode)
        os.chflags(file, flags)
        for how, source in [("", f"box_{name}/in/f"), ("-R", f"box_{name}")]:
            looks = []
            for option in ("", "setopt copy_on_write; "):
                to = d / f"to_{name}{how}{bool(option)}"
                out = run(shell, f"umask 022; cp {how} {source} {to}", d, option)
                copy = to / "in/f" if how else to
                st = copy.stat()
                looks.append((out, oct(st.st_mode), st.st_flags, copy.read_bytes() == file.read_bytes()))
            check(f"cp {how} of a {name} file looks like a plain copy", looks[0] == looks[1], str(looks))
            check(f"cp {how} of a {name} file shares only if it can", (place(copy) == place(file)) == (name == "usual"))
            os.chflags(copy, 0)
        os.chflags(file, 0)
    run(shell, "cp a plain", d, "")
    check("without the option nothing is shared", place(d / "a") != place(d / "plain"))


def worktrees(shell, d):
    repo = d / "repo"
    (repo / "src").mkdir(parents=True)
    for i in range(300):
        (repo / "src" / f"f{i}").write_bytes(os.urandom(9000))
    (repo / "run.sh").write_text("#!/bin/sh\necho hi\n" * 500)
    (repo / "run.sh").chmod(0o755)
    (repo / "crlf").write_text("a\n" * 5000)
    (repo / "changed").write_text("old\n" * 5000)
    (repo / "empty").touch()
    (repo / "link").symlink_to("run.sh")
    (repo / "naïve\nname").write_text("x" * 9000)
    subprocess.run(f"{GIT}init -q && {GIT}add . && {GIT}commit -qm one", shell=True, cwd=repo, check=True)
    (repo / "changed").write_text("new\n" * 5000)
    (repo / "crlf").write_text("b\n" * 5000)

    plain = run(shell, "git worktree add ../plain", repo, "")
    out = run(shell, "git worktree add ../shared", repo)
    check("git prints the same", out == plain.replace("plain", "shared"), out + plain)
    names = subprocess.run(["git", "ls-files", "-z"], cwd=repo, capture_output=True, text=True, check=True).stdout.split("\0")[:-1]
    shared = [n for n in names if (repo / n).stat().st_size and not (repo / n).is_symlink() and place(repo / n) == place(d / "shared" / n)]
    check("all files but the changed ones are shared", len(shared) == len(names) - 4, f"{len(shared)} of {len(names)}")
    check("none without the option", not any(place(repo / n) == place(d / "plain" / n) for n in names[:50] if (repo / n).stat().st_size))
    for n in names:
        a, b = (d / "plain" / n), (d / "shared" / n)
        if a.lstat().st_mode != b.lstat().st_mode or a.read_bytes() != b.read_bytes():
            check(f"{n!r} is as git made it", False)
    ages = [time.time() - (d / "shared" / n).stat().st_mtime for n in shared]
    check("files have the time git gave them", max(ages) < 60, str(max(ages)))
    look = lambda args: subprocess.run(["git", *args], cwd=d / "shared", capture_output=True, text=True).stdout
    check("git's index knows the files", look(["diff-files", "--name-only"]) == "", look(["diff-files", "--name-only"])[:200])
    check("git status is clean", look(["status", "--porcelain"]) == "")
    left = list((repo / ".git").rglob("bzsh-clone*"))
    check("nothing is left behind", not left, str(left))

    out = run(shell, "cd /; git -C repo worktree add -q -b two ../two & wait $!; print $?".replace("cd /", f"cd {d}"), repo)
    check("in the background, with -C", out == "0\n=0" and place(repo / "src/f1") == place(d / "two/src/f1"), out)
    out = run(shell, "print -n $(git worktree add -q -b three ../three)", repo)
    check("in a substitution", out == "=0" and place(repo / "src/f1") == place(d / "three/src/f1"), out)
    out = run(shell, "git worktree add -q ../two", repo)
    check("git's failure stays", "already" in out and out.endswith("=128"), out)
    subprocess.run(["git", "clone", "-q", "--bare", repo, d / "bare"], check=True)
    out = run(shell, "git worktree add -q ../b1 && git worktree add -q -b b2 ../b2", d / "bare")
    check("from a bare repository", out == "=0" and place(d / "b1/src/f1") == place(d / "b2/src/f1"), out)


def folders(shell, d):
    """`worktree_clones`, with and without the option."""
    repo = d / "repo"
    for name in ["node_modules/pkg", "app/node_modules/pkg", "target", "only_here/node_modules", "other"]:
        (repo / name).mkdir(parents=True)
        (repo / name / "file").write_bytes(os.urandom(9000))
    (repo / "node_modules/.bin").mkdir()
    (repo / "node_modules/.bin/tool").symlink_to("../pkg/file")
    os.utime(repo / "target/file", (1e9, 1e9))
    (repo / ".gitignore").write_text("node_modules/\ntarget/\nother/\n.trees/\n")
    (repo / "app/main").write_text("main\n" * 2000)
    subprocess.run(f"{GIT}init -q && {GIT}add . && {GIT}commit -qm one", shell=True, cwd=repo, check=True)
    shared = lambda new, name: (new / name).exists() and place(new / name) == place(repo / name)

    out = run(shell, "worktree_clones=(node_modules target/ nosuch); git worktree add -q ../w1", repo, "")
    w = d / "w1"
    check("folders come along without the option", out == "=0" and all(shared(w, f) for f in ["node_modules/pkg/file", "app/node_modules/pkg/file", "target/file"]), out)
    check("links and dates in them stay", os.readlink(w / "node_modules/.bin/tool") == "../pkg/file" and (w / "target/file").stat().st_mtime == 1e9)
    check("other ignored folders don't", not (w / "other").exists() and not (w / "only_here").exists())
    check("tracked files are git's own then", not shared(w, "app/main"))
    status = subprocess.run(["git", "status", "--porcelain"], cwd=w, capture_output=True, text=True).stdout
    check("git status is clean with folders", status == "", status)
    out = run(shell, "worktree_clones=(target node_modules .trees); git worktree add -q .trees/w2; print $?", repo)
    w = repo / ".trees/w2"
    check("a worktree inside the repository", out == "0\n=0" and shared(w, "target/file") and shared(w, "app/main") and not (w / ".trees").exists(), out)
    out = run(shell, "worktree_clones=(target); git worktree add -q ../w3", d / "w1")
    check("from another worktree", out == "=0" and shared(d / "w3", "target/file") and not (d / "w3/node_modules").exists(), out)
    left = list((repo / ".git").rglob("bzsh-clone*"))
    check("no part of a folder is left behind", not left, str(left))


def speed(shell, d):
    repo = d / "big"
    repo.mkdir()
    for i in range(10000):
        p = repo / f"d{i // 100}"
        p.mkdir(exist_ok=True)
        (p / f"f{i}").write_bytes(os.urandom(6000))
    subprocess.run(f"{GIT}init -q && {GIT}add . && {GIT}commit -qm one", shell=True, cwd=repo, check=True)
    for name, option in [("without", ""), ("with", "setopt copy_on_write; ")]:
        os.sync()
        free = os.statvfs(d)
        start = time.time()
        run(shell, f"git worktree add -q ../{name}", repo, option)
        took = time.time() - start
        os.sync()
        now = os.statvfs(d)
        print(f"     10,000 files of 6 KB {name} the option: {took:.1f} s, {(free.f_bfree - now.f_bfree) * free.f_frsize / 1e6:.0f} MB of disk")


def main():
    if sys.platform != "darwin":
        sys.exit("this needs macOS")
    shell = os.path.abspath(sys.argv[1])
    for test in (copies, worktrees, folders, speed):
        with tempfile.TemporaryDirectory() as t:
            test(shell, pathlib.Path(t).resolve())
    sys.exit(problems > 0)


if __name__ == "__main__":
    main()
