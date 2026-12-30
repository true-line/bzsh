#!/usr/bin/env python3
"""Checks which path a login shell can use while Homebrew upgrades it, and after an upgrade fails.

usage: brew_upgrade.py BZSH

Installs BZSH as a small formula of its own, `zprobe`, whose build waits until it is told to go on.
It needs sudo and changes this user's login shell, so it is for a machine that is thrown away."""
import os, pathlib, shutil, signal, subprocess, sys, tempfile, time
from login_shell import through_login

FORMULA = '''class Zprobe < Formula
  desc "Shell to upgrade"
  homepage "https://example.com"
  head "file://REPO", using: :git, branch: "main"

  def install
    touch "/private/tmp/zprobe-building"
    600.times do
      break if File.exist?("/private/tmp/zprobe-go")

      sleep 0.2
    end
    system "false" if File.exist?("fail")
    bin.install "zprobe"
  end
end
'''
BUILDING, GO = (pathlib.Path("/private/tmp/zprobe-" + n) for n in ("building", "go"))
os.environ.update(HOMEBREW_NO_AUTO_UPDATE="1", HOMEBREW_NO_ASK="1", HOMEBREW_NO_ENV_HINTS="1")
bad = []


def out(*args): return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, text, fail=False):
    (repo / "text").write_text(text)
    (repo / "fail").unlink(missing_ok=True)
    if fail: (repo / "fail").touch()
    out("git", "-C", repo, "add", "-A")
    out("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", text)


def look(when, paths, must):
    """Prints which paths work, and logs in through those that must."""
    print(f"  {when}: " + ", ".join(f"{n} {'works' if os.access(p, os.X_OK) else 'is missing'}" for n, p in paths.items()), flush=True)
    for n in must:
        # `login` says nothing useful if the shell is missing.
        problem = through_login(str(paths[n])) if os.access(paths[n], os.X_OK) else ["no such file"]
        if problem: bad.append(f"{when}, {n}: {problem[0]}")


def upgrade(name, paths, args, building=("opt",), after=("opt",), meanwhile=None, kill=False):
    print(name, flush=True)
    BUILDING.unlink(missing_ok=True)
    GO.unlink(missing_ok=True)
    with tempfile.TemporaryFile("w+") as log:
        p = subprocess.Popen(["brew", *args], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        end = time.time() + 120
        while not BUILDING.exists() and p.poll() is None and time.time() < end: time.sleep(.1)
        if not BUILDING.exists(): bad.append(f"{name}: never built")
        look("while it builds", paths, building)
        if meanwhile: meanwhile()
        if kill: os.killpg(p.pid, signal.SIGKILL)
        GO.touch()
        gaps = 0
        while p.poll() is None:
            gaps += not os.access(paths["opt"], os.X_OK)
            time.sleep(.01)
        log.seek(0)
        print("  brew ended with", p.returncode, "and opt was missing in", gaps, "looks\n   |", "\n   | ".join(log.read().splitlines()[-12:]))
    look("afterwards", paths, after)


def main():
    prefix = pathlib.Path(out("brew", "--prefix"))
    paths = {"bin": prefix / "bin/zprobe", "opt": prefix / "opt/zprobe/bin/zprobe"}
    repo = pathlib.Path(tempfile.mkdtemp(dir="/private/tmp"))
    out("git", "init", "-qb", "main", repo)
    shutil.copy(sys.argv[1], repo / "zprobe")
    commit(repo, "one")
    out("brew", "tap-new", "--no-git", "local/zprobe")
    (pathlib.Path(out("brew", "--repository", "local/zprobe")) / "Formula/zprobe.rb").write_text(FORMULA.replace("REPO", str(repo)))
    fetch = ["upgrade", "--fetch-HEAD", "local/zprobe/zprobe"]

    upgrade("install", paths, ["install", "--HEAD", "local/zprobe/zprobe"], building=(), after=("bin", "opt"))
    commit(repo, "two")
    upgrade("upgrade", paths, fetch, after=("bin", "opt"))
    commit(repo, "three", fail=True)
    upgrade("upgrade whose build fails", paths, fetch)
    commit(repo, "four")
    upgrade("upgrade that is killed", paths, fetch, kill=True)
    # Homebrew only links the new version if the old one was linked, and the killed upgrade had unlinked it.
    commit(repo, "five")
    upgrade("upgrade after the killed one", paths, fetch)
    out("brew", "link", "--overwrite", "zprobe")
    look("after brew link", paths, ("bin", "opt"))
    commit(repo, "six")
    upgrade("upgrade that can't link", paths, fetch, meanwhile=lambda: (paths["bin"].unlink(missing_ok=True), paths["bin"].write_text("in the way\n")))
    paths["bin"].unlink(missing_ok=True)
    # A reinstall moves the old version away first, so nothing is promised while it builds.
    upgrade("reinstall", paths, ["reinstall", "local/zprobe/zprobe"], building=())
    for b in bad: print("---", b)
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
