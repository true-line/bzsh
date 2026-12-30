# bzsh

Blood Z-Shell: a zsh-compatible shell for macOS, written in [Blood](https://blood-lang.org/).

Early work. There is no usable shell yet, only the layer it will stand on:

- `base/`: options, token bytes, character classes and the syntax tree, ported from zsh.
- `text/`: quoting, case, padding, sorting, splitting, path modifiers and brace expansion.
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
blood build bzdemo.main -o ./bzdemo
python3 tests/demo_jobs.py ./bzdemo   # Python 3.11 or later
```
