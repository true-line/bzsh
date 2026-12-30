#!/usr/bin/env python3
"""Runs zsh's own test suite (Test/*.ztst) against any shell.

zsh's runner, ztst.zsh, is itself a demanding zsh script, so a partial shell cannot run it. This one
does the parsing and comparing in Python. The shell under test only needs functions, eval and
redirection, and a crash costs the rest of one file, not the run.

    tests/ztst.py --source DIR --shell PATH [--reference /bin/zsh] [--json OUT] [NAME ...]

Files in INTERACTIVE type at an inner shell on a pseudo-terminal, through the zpty module. There the
reference shell runs the file and the shell under test is the inner one, so a failure is about the
editor or job control and not about zpty. Cases that don't use the inner shell run in the shell under
test, and `--driver self` makes it do both. If the inner shell doesn't answer, the file goes on with the
next case in a new one, up to three times in a row.

DIR is a zsh source tree. NAME picks files by prefix, such as A or C02. Lines that the suite
compares as patterns are matched by the reference shell.
"""
import argparse
import concurrent.futures
import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

STATUS = re.compile(r"^([-0-9]+)([A-Za-z]*)(?::(.*))?$")
LINE_MODES = {"<": "stdin", ">": "stdout", "?": "stderr"}


@dataclass
class Case:
    code: str
    want: str = "-"
    flags: str = ""
    message: str = ""
    stdin: str = ""
    stdout: str = ""
    stderr: str = ""
    patterns: set = field(default_factory=set)


def parse(text):
    """Splits a .ztst file into its prep chunks, cases and clean chunks."""
    prep, cases, clean = [], [], []
    section = None
    lines = [l for l in text.split("\n") if not l.startswith("#")]
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("%"):
            section = line[1:].strip()
            i += 1
        elif not line.strip():
            i += 1
        elif line[0] in " \t":
            start = i
            while i < len(lines) and lines[i].strip() and lines[i][0] in " \t":
                i += 1
            code = "\n".join(lines[start:i])
            if section == "prep":
                prep.append(code)
            elif section == "clean":
                clean.append(code)
            else:
                m = STATUS.match(lines[i])
                if not m:
                    raise ValueError(f"expected a status line, got {lines[i]!r}")
                case = Case(code, m[1], m[2], m[3] or "")
                i += 1
                while i < len(lines) and lines[i].strip() and lines[i][0] != "%":
                    line = lines[i]
                    i += 1
                    if line.startswith("F:"):
                        continue
                    if line[0] == "*":
                        line = line[1:]
                        case.patterns.add(LINE_MODES[line[0]])
                    mode = LINE_MODES[line[0]]
                    setattr(case, mode, getattr(case, mode) + line[1:] + "\n")
                cases.append(case)
        else:
            raise ValueError(f"unexpected line {line!r}")
    return prep, cases, clean


def quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


INTERACTIVE = {
    "W02jobs", "W03jobparameters", "X02zlevi", "X03zlebindkey", "X04zlehighlight",
    "Y01completion", "Y02compmatch", "Y03arguments",
}
INNER = re.compile(r"\b(zpty\w*|zletest|comptest\w*)\b")
STARTS_INNER = re.compile(r"^  if [^\n]*zmodload zsh/zpty.*?^  fi$", re.M | re.S)

# Reads config.modules from a compiled C zsh, so no other shell can run it.
NEEDS_C_BUILD = {"V01zmodload"}

# A case that types `rm` at an inner shell. Such a case never runs, with any shell, and counts as
# skipped: RM_STAR_SILENT in E01options types `rm *` and `rm /*` and relies on the question that zsh
# asks first, so with a shell that doesn't ask it would delete what is in `/`.
UNSAFE = re.compile(r"\bzpty -\S*w\S* [^\n]*\brm\b")
NEVER_RUN = "never run: it would delete real files if the shell didn't ask first"


PREAMBLE = """\
emulate -R zsh
[[ -n $LC_ALL ]] && LC_ALL=C
export LANG=C
typeset +x WORDCHARS
fpath=( $ZTST_srcdir/../Functions/*(/) $ZTST_srcdir/../Completion $ZTST_srcdir/../Completion/*/*(/) )
ZTST_testfailed() { print -r -- "$1" >>$ZTST_tmp/failed; return 1 }
ZTST_verbose() { : }
ZTST_hashmark() { : }
exec {ZTST_fd}>&1
ZTST_execchunk() { () { eval "$ZTST_code" } }
ZTST_test() { ZTST_execchunk }
"""


def script(prep, cases, clean, work, numbers):
    """One shell script for the cases `numbers` of a file, because cases share state."""
    out = [
        f"ZTST_testdir={quote(str(work / 'Test'))}",
        "ZTST_srcdir=$ZTST_testdir",
        "ZTST_exe=$ZTST_testdir/../Src/zsh",
        f"ZTST_tmp={quote(str(work / 'tmp'))}",
        "ZTST_unimplemented= ZTST_skip= ZTST_verbose=0 ZTST_continue=1",
        PREAMBLE,
    ]
    io = work / "io"
    for code in prep:
        out.append(f"() {{\neval {quote(code)}\n}} >/dev/null")
        out.append(f"[[ $? -eq 0 || -n $ZTST_unimplemented ]] || {{ echo prep >{io}/stop; exit 1 }}")
        out.append(f"[[ -z $ZTST_unimplemented ]] || {{ print -r -- $ZTST_unimplemented >{io}/skip; exit 0 }}")
    for n in numbers:
        c, base = cases[n], io / str(n)
        Path(f"{base}.in").write_bytes(raw(c.stdin))
        if "q" in c.flags and c.stdin:
            out.append(f"print -r -- \"${{(e)$(<{base}.in)}}\" >{base}.in2; command mv {base}.in2 {base}.in")
        out.append(f"ZTST_code={quote(c.code)}\nZTST_test <{base}.in >{base}.out 2>{base}.err")
        out.append(f"ZTST_status=$?\nbuiltin echo $ZTST_status >{base}.st")
        out.append(f"[[ -z $ZTST_skip ]] || {{ builtin echo $ZTST_skip >{base}.skip; ZTST_skip= }}")
        if "q" in c.flags:
            for mode in ("stdout", "stderr"):
                want = Path(f"{base}.{mode}")
                want.write_bytes(raw(getattr(c, mode)))
                out.append(f"builtin print -r -- \"${{(e)$(<{want})}}\" >{want}.q")
    for code in clean:
        out.append(f"() {{\neval {quote(code)}\n}} >/dev/null 2>&1")
    return "\n".join(out) + "\n"


def raw(s):
    return s.encode("utf-8", "surrogateescape")


def text(path):
    try:
        return Path(path).read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return ""


def pattern_match(reference, want, got):
    # Arguments cannot hold a NUL, so stand another byte in for it on both sides.
    want, got = (x.rstrip("\n").replace("\0", "\1").split("\n") for x in (want, got))
    if len(want) != len(got):
        return False
    code = "setopt extendedglob; while (( $# )); do [[ $2 = ${~1} ]] || exit 1; shift 2; done"
    pairs = [raw(x) for pair in zip(want, got) for x in pair]
    return subprocess.run([reference, "-fc", code, "ztst", *pairs]).returncode == 0


def judge(case, base, reference):
    """Returns (result, detail)."""
    if os.path.exists(f"{base}.skip"):
        return "skip", text(f"{base}.skip").strip()
    if os.path.exists(f"{base}.hung"):
        return "fail", "the inner shell never answered"
    if not os.path.exists(f"{base}.st"):
        return "fail", "not reached: the shell stopped earlier"
    problems = []
    status = text(f"{base}.st").strip()
    if case.want not in ("-", status):
        problems.append(f"status {status}, expected {case.want}")
    for mode, ext, off in (("stdout", "out", "d"), ("stderr", "err", "D")):
        if off in case.flags:
            continue
        want, got = getattr(case, mode), text(f"{base}.{ext}")
        if "q" in case.flags and want:
            want = text(f"{base}.{mode}.q")
        if mode in case.patterns:
            same = pattern_match(reference, want, got)
        else:
            same = want == got
        if not same:
            diff = difflib.unified_diff(want.split("\n"), got.split("\n"), "expected", mode, lineterm="", n=1)
            problems.append("\n".join(diff))
    if "f" in case.flags:  # a known zsh bug, recorded as such by the suite
        return ("xfail", "") if problems else ("xpass", "")
    return ("fail", "\n".join(problems)) if problems else ("pass", "")


def run_file(path, args):
    source = path.parent.parent
    prep, cases, clean = parse(text(path))
    if path.stem in NEEDS_C_BUILD:
        reason = "needs a C build of zsh"
        cases = [{"n": n, "name": c.message.strip(), "result": "skip", "detail": reason} for n, c in enumerate(cases, 1)]
        return {"file": path.stem, "note": reason, "cases": cases}
    with tempfile.TemporaryDirectory(prefix="ztst.") as tmp:
        work = Path(tmp).resolve()
        shutil.copytree(source / "Test", work / "Test")
        for d in ("Src", "io", "tmp"):
            (work / d).mkdir()
        for d in ("Functions", "Completion", "Misc"):
            (work / d).symlink_to(source / d)
        (work / "config.h").write_text("#define PATH_DEV_FD 1\n")  # lets process substitution run
        (work / "Src/zsh").symlink_to(args.shell)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "ZTST_", "ZDOTDIR"))}
        env["TMPPREFIX"] = str(work / "tmp/zsh")
        note = ""

        def run(shell, prep, clean, numbers, stall=None):
            """Runs one script, for `args.timeout` or as long as no case takes more than `stall`.
            Returns the place in `numbers` of a case that did."""
            nonlocal note
            (work / "run.zsh").write_bytes(raw(script(prep, cases, clean, work, numbers)))
            with open(work / "log", "ab") as log:
                p = subprocess.Popen(
                    [shell, "+Z", "-f", work / "run.zsh"], cwd=work / "Test", env=env,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                )
                done, last, stuck = 0, time.monotonic(), None
                while stuck is None:
                    try:
                        p.wait(0.2 if stall else args.timeout)
                        break
                    except subprocess.TimeoutExpired:
                        now = time.monotonic()
                    while stall and done < len(numbers) and (work / f"io/{numbers[done]}.st").exists():
                        done, last = done + 1, now
                    if not stall:
                        note = f"timed out after {args.timeout:g}s"
                        break
                    if now - last > stall:
                        if done == len(numbers):
                            break  # only cleaning up
                        stuck = done
                try:  # leftovers from a test, or everything after a timeout
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass  # nothing was left; macOS reports a zombie-only group as EPERM
                p.wait()
            return stuck

        def run_inner(shell, numbers):
            """A case whose inner shell never answers would block the rest, so start again after it."""
            row = 0
            while numbers:
                stuck = run(shell, prep, clean, numbers, args.stall)
                if stuck is None:
                    return
                row = row + 1 if stuck == 0 else 1
                (work / f"io/{numbers[stuck]}.hung").touch()
                numbers = numbers[stuck + 1:]
                if row == 3:
                    return

        every = [n for n, c in enumerate(cases) if not UNSAFE.search(c.code)]
        for n in set(range(len(cases))).difference(every):
            (work / f"io/{n}.skip").write_text(NEVER_RUN)
        if path.stem in INTERACTIVE and args.driver != "self":
            inner = [n for n in every if INNER.search(cases[n].code)]
            run_inner(args.driver or args.reference, inner)
            own = [n for n in every if n not in inner]
            if own and not (work / "io/skip").exists():
                run(work / "Src/zsh", [STARTS_INNER.sub("", p) for p in prep], [], own)
        else:
            run(work / "Src/zsh", prep, clean, every)
        io = work / "io"
        if (io / "skip").exists():
            reason = text(io / "skip").strip()
            results = [("skip", reason)] * len(cases)
        else:
            results = [judge(c, io / str(n), args.reference) for n, c in enumerate(cases)]
        if (io / "stop").exists():
            note = "preparation failed"
        if any(r == "fail" and d.startswith("not reached") for r, d in results):
            note = (note + "\n" + text(work / "log")[-600:]).strip()
    return {
        "file": path.stem,
        "note": note,
        "cases": [
            {"n": n, "name": c.message.strip(), "result": r, "detail": d}
            for n, (c, (r, d)) in enumerate(zip(cases, results), 1)
        ],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, type=Path)
    ap.add_argument("--shell", required=True, type=os.path.abspath)
    ap.add_argument("--reference", default=shutil.which("zsh") or "/bin/zsh")
    ap.add_argument("--driver", help="runs the files that type at an inner shell; the reference by default, or self")
    ap.add_argument("--expect", type=Path, help="fail only on cases that this earlier --json run passed")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--timeout", type=float, default=60, help="seconds per file")
    ap.add_argument("--stall", type=float, default=20, help="seconds for one case that types at an inner shell")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count())
    ap.add_argument("-v", "--verbose", action="store_true", help="show why cases failed")
    ap.add_argument("names", nargs="*")
    args = ap.parse_args()

    files = sorted((args.source.resolve() / "Test").glob("*.ztst"))
    if args.names:
        files = [f for f in files if f.name.startswith(tuple(args.names))]
    if not files:
        sys.exit("no test files match")
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        reports = list(pool.map(lambda f: run_file(f, args), files))

    total = {}
    for rep in reports:
        counts = {}
        for c in rep["cases"]:
            counts[c["result"]] = counts.get(c["result"], 0) + 1
            total[c["result"]] = total.get(c["result"], 0) + 1
        print(f"{rep['file']:18}", "  ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        if args.verbose:
            if rep["note"]:
                print("   ", rep["note"].replace("\n", "\n    "))
            for c in rep["cases"]:
                if c["result"] == "fail":
                    print(f"  #{c['n']} {c['name']}\n    " + c["detail"].replace("\n", "\n    "))
    print("total             ", "  ".join(f"{k} {v}" for k, v in sorted(total.items())))
    if args.json:
        args.json.write_text(json.dumps(reports, indent=1) + "\n")
    if args.expect:
        before = {
            (r["file"], c["n"]) for r in json.loads(args.expect.read_text()) for c in r["cases"] if c["result"] == "pass"
        }
        now = {(r["file"], c["n"]): c for r in reports for c in r["cases"]}
        lost = [(f, n) for f, n in sorted(before) if (f, n) in now and now[f, n]["result"] == "fail"]
        for f, n in lost:
            print(f"regressed: {f} #{n} {now[f, n]['name']}")
        sys.exit(bool(lost))


if __name__ == "__main__":
    main()
