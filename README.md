# bzsh

Blood Z-Shell: a zsh-compatible shell for macOS, written in [Blood](https://blood-lang.org/).

Early work. `bzsh` runs many scripts, but it has no line editor, job control on a terminal, traps or
completion yet. What is missing says `not ported yet`.

- `bzsh/`: the program. `shell/` is what it runs: parameters, expansion, execution and builtins.
- `base/`: options, token bytes, character classes and the syntax tree, ported from zsh.
- `syntax/`, `pattern/`, `glob/`, `math/`, `text/`, `format/`, `prompt/`, `history/`: parts of zsh that
  work on their own.
- `jobs/`: the job table. Every pipeline goes through it, and `time` reports from it. It does not control a
  terminal in `bzsh` yet; `tools/jobcheck/` is a tiny shell that shows it doing so.
- `sys/` (`bzsys`): processes, job control, signals, descriptors and terminals. The rest of the shell
  goes through it and never calls the OS for these directly. `bzsys.c` holds the parts that need C
  headers or run between `fork` and `exec`.
- `demo/` (`bzdemo`): a throwaway job-control shell that proves `bzsys` on a real terminal.

[docs/architecture.md](docs/architecture.md) has the plan and the rules the port follows. Code ported
from zsh is under [its licence](LICENSE-zsh).

## Build and test

Needs the Blood version pinned in `workspace.blood`, and on macOS the Xcode Command Line Tools.

```sh
blood check && blood lint && blood test
blood build bzsh -o ./bzsh
blood build bzdemo.main -o ./bzdemo
python3 tests/demo_jobs.py ./bzdemo   # Python 3.11 or later
blood build jobcheck.main -o ./jobcheck
python3 tests/compare_jobs.py ./jobcheck /bin/zsh
```
