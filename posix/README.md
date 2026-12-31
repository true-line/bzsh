# posix

Processes, job control, signals, descriptors, terminals and pseudo terminals for Blood programs on macOS
and Linux. It uses no other package. A small C file holds what must be safe between `fork` and `exec` or
inside a signal handler; the rest is Blood that calls the C library directly.

## Adding it

```sh
blood pkg add github:true-line/bzsh@v0.1.0-posix --path posix --allow-ffi
```

`main` provides the raw operations, and every function that uses them says `needs { posix.Sys }`:

```blood
namespace app

pub fn main() fails { std.os.Errno } {
    provide { posix.Sys } {
        let child = posix.spawn(posix.Spawn { path: "/bin/echo", argv: ["echo", "hello"] })?
        let ended = posix.wait(child)?
        posix.exit_now(ended.change.status())
    }
}
```

## What is in it

| file | for |
| --- | --- |
| `process.blood` | `spawn`, `fork`, `exec`, `wait`, `poll_child`, `reap` with what the child used, process groups |
| `signals.blood` | `on_signal`, `kill`, `take_signals`, `signal_fd`, names and numbers |
| `descriptors.blood` | `pipe`, `dup2`, `read`, `write_all`, closing on exec |
| `waiting.blood` | `ready`, `wait_any`, `wait_many`, `poll`, `pause` |
| `terminal.blood` | settings, size, and which group has the terminal |
| `pty.blood` | `open_pty`, `enter_pty` |
| `limits.blood` | resource limits, for this process or only for those it starts |

`examples_tests.blood` has short programs that run as tests: the output of a program, a time limit for a
whole job, waiting for input or a signal, and a program on a terminal of its own.

## Good to know

- **Errors** are `std.os.Errno`. A program that can't start fails in `spawn` itself, with `ENOENT` or
  `EACCES`, and leaves no child behind.
- **No `PATH` search.** `spawn` and `exec` take the path of the program.
- **Paths are plain bytes or `str` without a NUL at the end.** One with a NUL inside fails with `EINVAL`.
- **New descriptors close on exec.** Those of `pipe`, `dup_high`, `signal_fd` and `open_pty` are also
  numbered 10 or higher, so that 0 to 9 stay free.
- **A caught signal is only recorded.** `.Catch` interrupts a blocking `read`, `wait` or `wait_any` with
  `EINTR`. A signal that comes just before such a call doesn't, so wait for `signal_fd` as well, and then
  call `take_signals`.
- **Signals in children.** What this process catches or ignores with `on_signal` is back at its default in
  what it starts. What was ignored when this process started, as by `nohup`, stays ignored.
- **After `fork`** the child goes on running Blood code. It must end with `exit_now` or `exec`, so that it
  doesn't run the parent's cleanup. Fork only while the program has one thread.
- **Signal state is one per process**, so only one part of a program should set handlers.

## Licence

MIT, see [LICENSE](LICENSE). It covers this folder, not the rest of the repository.
