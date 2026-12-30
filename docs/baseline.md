# Baseline: `/bin/zsh` on macOS 15 (arm64)

What bzsh has to match, then beat. Measured on GitHub's `macos-15` runner on 2026-12-30.
Runner speed varies, so compare shells within one run and not against these absolute times.

## Test suite

`tests/ztst.py`: 2,001 pass, 3 fail, 81 skipped, 25 known zsh bugs.

The failures are not targets as they stand:

- `V06parameter` 1 and 2 need the module directory of a C build.
- `E02xtrace` 6 prints part of a non-ASCII function name unescaped on macOS.

## Speed

`tests/bench.py`, in milliseconds:

| workload | time |
| --- | ---: |
| startup | 6.1 |
| arith-loop | 140.9 |
| while-test | 77.0 |
| function-calls | 397.8 |
| string-append | 311.9 |
| expansion | 127.6 |
| array | 113.3 |
| assoc | 60.0 |
| pattern | 119.4 |
| glob | 422.0 |
| read-lines | 435.3 |
| command-subst | 162.6 |
| external | 561.2 |
| pipeline | 323.5 |
| parse | 29.6 |
