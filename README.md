# bzsh

Blood Z-Shell: a zsh-compatible shell for macOS, written in [Blood](https://blood-lang.org/).

`bzsh` runs scripts and interactive sessions, with zsh's line editor, completion, history, job control
and startup files. Still missing: the `(p)` flag in subscripts, some assignments to a single character
of a parameter, and the modules `zsh/newuser` and `zsh/db/gdbm`.

- `bzsh/`: the program. `shell/` is what it runs: parameters, expansion, execution and builtins.
- `base/`: options, token bytes, character classes and the syntax tree, ported from zsh.
- `syntax/`, `pattern/`, `glob/`, `math/`, `text/`, `format/`, `prompt/`, `history/`,
  `term/`, `zle/`, `screen/`, `listing/`, `complete/`: parts of zsh that work on their own.
- `jobs/`: the job table, for scripts and terminals. `tools/jobcheck/` is a tiny shell that tests it.
- `posix/`: processes, job control, signals, descriptors and terminals, for any Blood program (MIT licence,
  see `posix/LICENSE`).
- `sys/` (`bzsys`): what else bzsh needs from the system, such as folders, users and times. The rest of the
  shell goes through these two and never calls the OS for such things directly. Most calls go from Blood straight to
  the C library. The C files hold what runs between `fork` and `exec` or needs C headers.
- `demo/` (`bzdemo`): a throwaway job-control shell that proves `posix` on a real terminal.

[docs/architecture.md](docs/architecture.md) has the plan and the rules the port follows. Code ported
from zsh is under [its licence](LICENSE-zsh).

## Install

On a Mac with Apple silicon and macOS 15 or later:

```sh
brew tap true-line/bzsh https://github.com/true-line/bzsh
brew install --HEAD true-line/bzsh/bzsh
```

This builds from source. `brew update && brew upgrade --fetch-HEAD bzsh` updates it; open sessions go
on working. If a build fails, `brew link bzsh` puts `/opt/homebrew/bin/bzsh` back.
CI also keeps the program of each run as `bzsh-macos-arm64`.

To make it your login shell, use the path that works during an upgrade. Homebrew removes
`/opt/homebrew/bin/bzsh` while it builds, and any path with `Cellar` in it for good:

```sh
echo /opt/homebrew/opt/bzsh/bin/bzsh | sudo tee -a /etc/shells
chsh -s /opt/homebrew/opt/bzsh/bin/bzsh
```

Don't update it with `brew reinstall`, which removes both paths while it builds.

Before you uninstall it, switch back with `chsh -s /bin/zsh`.

bzsh finds Homebrew's completions without any setup, after those of macOS. To prefer Homebrew's where
both have one, put this in `~/.zshrc` before `compinit`:

```sh
fpath=(/opt/homebrew/share/zsh/site-functions $fpath)
```

### Work in progress

`bzsh-dev` builds the branch `claude/next`, which can be broken. It has its own command and folder, so it
never touches an installed `bzsh`:

```sh
brew install --HEAD true-line/bzsh/bzsh-dev
bzsh-dev -l
brew upgrade --fetch-HEAD bzsh-dev
brew uninstall bzsh-dev
```

It shares `~/.zshrc` and the history file with your own shell; `bzsh-dev -f` starts without them.

## Build and test

Needs the Blood version pinned in `workspace.blood`, and on macOS the Xcode Command Line Tools.
`sh tests/fetch-blood.sh DIR` downloads that version into `DIR`, after checking it against the checksum
in the script.

```sh
blood check && blood lint && blood test
blood build bzsh -o ./bzsh
blood build bzdemo.main -o ./bzdemo
python3 tests/demo_jobs.py ./bzdemo   # Python 3.11 or later
blood build jobcheck.main -o ./jobcheck
python3 tests/compare_jobs.py ./jobcheck /bin/zsh
python3 tests/login_shell.py ./bzsh /bin/zsh          # each way to start a shell
python3 tests/compare_interactive.py ./bzsh /bin/zsh   # needs `pyte`
python3 tests/compare_programs.py ./bzsh /bin/zsh      # what a full-screen program gets
python3 tests/compare_sessions.py ./bzsh /bin/zsh      # history files
```
