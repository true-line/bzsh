# How the port is put together

bzsh is a port of zsh 5.9 with Apple's patches (`apple-oss-distributions/zsh`, tag `zsh-118`;
`tests/fetch-zsh.sh` on the test branch fetches it). It is a new Blood program, ported one subsystem
at a time, and zsh's own test suite decides when a subsystem is done.

## Packages

| package | ports | may use |
| --- | --- | --- |
| `base` | `options.c`, `ztype.h`, token bytes and metafying from `zsh.h` and `utils.c`, the syntax tree | nothing |
| `posix` | processes, job control, signals, descriptors and terminals, for any program | nothing |
| `bzsys` | the rest of the OS layer, for bzsh alone | `posix` |
| `pattern` | `pattern.c` | `base` |
| `glob` | file name generation from `glob.c` | `base`, `pattern`, `bzsys`, `posix` |
| `math` | `math.c` | `base` |
| `text` | string helpers from `utils.c`, `hist.c`, `subst.c` and `sort.c`, and brace expansion from `glob.c` | `base` |
| `format` | `bin_print` from `builtin.c`, `getkeystring` and `quotestring` (backslashes only) from `utils.c` | `base` |
| `syntax` | `lex.c`, `parse.c`, `input.c`, and `text.c` to print a tree again | `base` |
| `prompt` | `prompt.c`, `wcwidth9.h`, `ztrftime` from `utils.c` | `base` |
| `history` | `hist.c`: the history list, `!` expansion and the history file | `base`, `bzsys`, `posix` |
| `jobs` | `jobs.c`: the job table, what `jobs` prints, and moving jobs between front and background | `base`, `bzsys`, `posix` |
| `term` | the terminal parts of `init.c`, `termcap.c`, `terminfo.c`, `zle_main.c` and `zle_refresh.c`, and the terminfo reading that zsh leaves to curses | `bzsys`, `posix` |
| `zle` | the line editor: `zle_move.c`, `zle_misc.c`, `zle_word.c`, `zle_vi.c`, `zle_keymap.c`, `zle_utils.c`, `textobjects.c` and the key reading and widget parts of `zle_main.c` | `base`, `pattern`, `prompt`, `text`, `format` |
| `screen` | `zle_refresh.c`: what the line editor shows, and the shortest way there | `base`, `format`, `prompt`, `term` |
| `complete` | completion: `compcore.c`, `compmatch.c`, `compresult.c`, `compadd` and `compset` from `complete.c`, finding the word at the cursor from `zle_tricky.c`, and `computil.c` | `base`, `text`, `pattern`, `syntax` |
| `listing` | the list of matches: its layout, colors, pages and menu, and what to print, from `compresult.c`, `complist.c` and `printfmt` | `base`, `complete`, `format`, `pattern`, `prompt`, `term` |
| `shell` | parameters, expansion, execution, builtins | all of the above |
| `bzsh` | the program | `shell`, `bzsys`, `posix` |

`pattern`, `math`, `text`, `format`, `syntax` and `prompt` never touch the OS or each other, so they
can be ported at the same time and tested without a shell. `glob` reads directories through `bzsys`,
and runs shell code in qualifiers through a closure from its caller. `zle` works on an `Editor` and
asks its caller for keys, widgets that are functions, history and completion through one closure
(`Ask` and `Answer`), so it can be tested without a terminal. `complete` asks its caller the same way.
`shell/interactive.blood` answers `zle` and draws with `screen`; it has the loop of an interactive shell.
`shell/complete.blood` answers `complete`: the line editor gives it a line and a key
(`Shell.complete_line`) and gets the new line back. `tests/compare_tab.py` compares it with zsh, and
`tests/compare_computil.py` does the same for the builtins that zsh's completion functions are made of.
`tests/compare_compctl.py` does it for `compctl`, and for Tab when nothing is set up: `shell/compctl.blood` keeps
the definitions, `shell/older.blood` finds what they offer, and `complete/older.blood` adds it to the matches.
`Shell.show_matches` gives the bytes of the list, or the question to ask before a long one.
`tests/compare_list.py` compares those bytes with zsh's.

## Shared rules

- **Strings are metafied bytes**, as in zsh: `[u8]` to read, `Vec<u8>` to own. `base.tok` explains
  the encoding. Convert at the edges only: input, output, `argv`, file names.
- **`bzsys` and `posix` take plain bytes.** Turn a path into real bytes with `base.tok.unmetafy`, and add no NUL: the
  library does, and a path with one inside fails with `EINVAL`. Only `argv` and `env` blocks hold NULs.
- **Both check their numbers.** A constant or a struct layout of the system that Blood code relies on
  needs a line in the package's `numbers.c`, which stops the build if the headers disagree.
- **The tree replaces word code.** `base.ast` is the contract between `syntax` and `shell`. It is
  plain data with no hidden state, so a function body can be shared while it runs.
- **No global state.** What C keeps in globals is a field of a struct passed as `mut`. A package that
  needs something from the shell declares a small trait and takes any type that has it, for example
  `math` reading and assigning parameters.
- **Errors are values.** C sets `errflag` and prints. Here a function `fails` with a type that holds
  zsh's exact message, and the shell prints it, because the tests compare messages.
- **Options are passed in**, as `base.Options`. No package reads the environment.
- **Better than the original where it is cheap:** bounds are checked, recursion has a limit, and a
  pattern must not take exponential time where zsh's matcher does. Don't change visible behavior.
- **What zsh doesn't have is an option that starts off**, like `copyonwrite` in `shell/sharing.blood`.
  The one new builtin is `skills`. A new feature that agents should know of needs a line in
  `shell/own_skills.blood`.
- **Name the C file you ported from** at the top of each file, and mention `LICENSE-zsh`. Keep extra
  notices that a C file carries, such as the one in `pattern.c`: if it names a copyright holder that
  `LICENSE-zsh` doesn't, copy it to `LICENSE-zsh-notices` and mention that file too.
