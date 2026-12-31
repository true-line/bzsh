# bzsh

Blood Z-Shell: a zsh-compatible shell for macOS, written in [Blood](https://blood-lang.org/).

`bzsh` runs scripts and interactive sessions, with zsh's line editor, completion, history, job control
and startup files. Still missing: the module `zsh/db/gdbm`, which Apple's zsh doesn't have either.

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

[docs/architecture.md](docs/architecture.md) has the plan and the rules the port follows.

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
python3 tests/copy_on_write.py ./bzsh                  # `copyonwrite`, on macOS
```

## Copies that take no space

`copyonwrite` is an option that zsh doesn't have, and it is off until you set it. Copies on an APFS volume then
share their blocks with the original, and only what you change takes space. In `~/.zshrc`:

```sh
setopt copy_on_write 2>/dev/null   # zsh doesn't know it, and says so without the last part
```

- `cp` runs as `cp -c` when every copy is a new file. When it would write into a file that is there, it runs as
  always, because `cp -c` replaces that file, and links to it would lose it. It does so too for files that are
  locked or hidden, or whose mode the umask changes. Clones keep the date of the original.
- `git worktree add` runs as always. Then each tracked file that is the same in another worktree of the
  repository becomes a clone of it. Dates, modes and `git status` stay as git left them. It reads the files
  once more for that, which took 4.5 seconds for 10,000 files on CI's Mac.
- It only works for what this shell starts itself, also in functions and `$(...)`. Scripts, editors and other
  programs that run `cp` or `git` aren't affected, nor is another `cp` than `/bin/cp`, or a git alias.

New worktrees have no `node_modules` or build output, because git ignores those. To bring some of them along as
clones, name them:

```sh
worktree_clones=(node_modules target)
```

- After `git worktree add`, each folder with such a name that git ignores is cloned from another worktree, also
  deeper in the tree. `some/place` means only that one. This works with or without `copy_on_write`.
- They are as they were there, so run the install command again if the new branch needs other versions. Tools that
  store absolute paths, such as Python's `.venv`, may still point to the old place.
- Where clones aren't possible, nothing is copied.

## Skills for coding agents

`skills` is a builtin that zsh doesn't have. It shows the skills that coding agents can use from the current
directory: those that come with bzsh, your own, and those of the project. A skill is a folder with a `SKILL.md`,
as in [Agent Skills](https://agentskills.io/specification).

```sh
skills                  # bzsh's own, and how many others there are
skills bzsh-scripting   # prints one
skills git worktree     # lists those with both words in the name or description
skills -a               # lists all with their paths; `skills -l` with full descriptions
skills -i               # tells agents that `skills` is there
skills -h               # short help; `man skills` has more
```

The short forms keep what an agent has to read small: it mostly knows the skills in its own folders already.

bzsh's own skills explain to agents what it adds and where habits from bash fail. Agents only know what is in
their own folders, so run `skills -i` once: it writes one short skill to `~/.agents/skills/bzsh`, and to
`~/.claude/skills/bzsh` if you have a `~/.claude`. That one sends them to `skills`, so it rarely
changes, and `skills` says when it has. `skills -i FOLDER` writes it to another agent's folder instead, such as
`~/.config/goose/skills`. Nothing is written until you ask.

- It looks for `skills` and `agent/skills` in the folders in your home that start with a dot, for `skills` in
  those in `~/.config`, and for the same in the current directory and those above it, up to the top of the
  repository. Skills in plugins, and those built into an agent, aren't listed.
- Skills of a project are by its authors, so read them before you trust them. `skills` runs nothing and shows
  control and invisible characters as `?`.
- A program or function called `skills`: `command skills` runs the program, `disable skills` turns the builtin
  off, and a function goes before it.

## Licence

Code written for bzsh is under [MIT No Attribution](LICENSE) (MIT-0): do what you like with it, with no need
to credit anyone or to keep the notice.

Most of the shell is ported from zsh and stays under [zsh's licence](LICENSE-zsh), including our changes to
it. Those files name `LICENSE-zsh` at the top. zsh's licence asks you to keep its notices, and those of
[single files](LICENSE-zsh-notices), in every copy.

`posix/` is under [the MIT licence](posix/LICENSE).
