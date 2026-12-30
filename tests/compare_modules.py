#!/usr/bin/env python3
"""Compares the modules with a real zsh where the answer depends on the system.

    tests/compare_modules.py BZSH ZSH
"""
import subprocess
import sys

SCRIPTS = r"""
zmodload zsh/datetime; TZ=UTC; for f in %400d %5Y %-d %e %k %l %N %6. %. %s %E %Oy %Q %; do strftime $f 86399; print $?; done
zmodload zsh/datetime; TZ=UTC; strftime -r %Y-%m-%d 1970-01-02; strftime -r '%Y %H' '1970 x'; print $?; strftime -r %s 12; strftime -r '%d %b %Y %T' '3 Feb 2020 04:05:06'
zmodload zsh/datetime; TZ=America/New_York; strftime -r '%F %T' '2024-07-01 12:00:00'; strftime '%F %T %Z %z' 1719849600
zmodload -F zsh/stat b:zstat; zstat /nonexist; print $?; zstat -L /nonexist; print $?; zstat +mode /dev/null; zstat -s +mode /; zstat -n +size /dev/null
zmodload -F zsh/stat b:zstat; zstat -l; zstat -H h /; print ${(ok)h}
zmodload zsh/system; print $#errnos $errnos; syserror 200; print $?; syserror EBADF; syserror ENOTCAPABLE; print $?
zmodload zsh/system; sysopen -r -u 7 /etc/passwd; sysread -i 7 -s 4 v; print -r $? $v; sysopen -r -u 7 /nonexist; print $?; sysread -i 77 v; print $?
zmodload zsh/system; sysopen -o cloexec,nofollow,sync,noatime -r -u f /dev/null; print $?; sysseek -u 0 5; print $?
zmodload zsh/mathfunc; print $(( gamma(5) )) $(( lgamma(10.5) )) $(( erf(.5) )) $(( j0(1) )) $(( yn(2, 3) )) $(( cbrt(27) )) $(( ilogb(1000) )) $(( rint(2.5) )) $(( nextafter(1, 2) )) $(( scalb(1, 4) ))
RANDOM=42; print $RANDOM $RANDOM $RANDOM; print $OSTYPE $VENDOR $CPUTYPE; print $signals; print $UID $EUID $GID $EGID $USERNAME
printf '%05c|%-5c|%5c|%05s|%05d\n' a b c d 7; print $?
for LC_ALL in en_US.UTF-8 C; do print '\u00e9|\u20ac|\U0001f600'; print $?; printf '\ud800|\uffff|\U00110000\n' | od -An -tx1; print $?; done
LC_ALL=en_US.UTF-8; print -o b A a B _ 10 9 é z Z .x -- -y; print -O b A a B _ 10 9 é z; print -io b A a B; LC_ALL=C; print -o b A a B _ 10 9
zmodload zsh/zselect; zselect -t 1; print $?
ulimit -a; limit; limit -h; ulimit -v 99999999; print $?; limit stack 1m; sh -c 'ulimit -s'; ulimit -n 50; ulimit -n; ulimit -N 7
disable log; print $?; enable log; TZ=UTC; watch=(all); log; print $?; WATCHFMT='%n|%a|%l|%m|%M|%T|%t|%W|%w|%D{%H}|%(l.%(m.<%m>.-).none)'; log; watch=(notme); log
zmodload zsh/langinfo; for LC_ALL in C en_US.UTF-8 fr_FR.UTF-8; do print -r -- "${(qqqq@kv)langinfo}"; done
[[ abc =~ 'b(c)(x)?' ]]; print $? $MATCH $match $mbegin $mend; zmodload | grep regex; [[ abc -regex-match '(' ]]; print $?
zmodload zsh/net/socket zsh/net/tcp; ztcp -l 45382; l=$REPLY; ztcp 127.0.0.1 45382; c=$REPLY; ztcp -a $l; a=$REPLY; print hello >&$c; read -r x <&$a; print $x; ztcp -a $c; ztcp -c $c; print $?; ztcp -c; zsocket -l /nonexist/x; zsocket /nonexist/x; ztcp nosuch.invalid 80; print $?
zmodload zsh/attr; f=$(mktemp); zlistattr $f; zsetattr $f user.a 'one two' && zsetattr $f user.b x && zgetattr $f user.a v && zlistattr $f l; print $? $v ${(o)l}; zdelattr $f user.a; print $?; zlistattr $f; zgetattr $f user.a w 2>/dev/null; print $? ${w-unset}
TERM=xterm-256color; zmodload zsh/nearcolor; for c in '#123456' '#8b8b8b' '#ff8800' '#c0ffee' '#0000ff'; do print -rP "%F{$c}x%K{$c}y"; done
zmodload zsh/zpty; zpty c 'print $LINENO; stty -a | grep -o ".echo "; nosuch; cat'; zpty -r c v '*found*'; print -r -- $? ${(q)v}; zpty -r c v; zpty -w c 'a b' c; zpty -rm c v '*c'; print -r -- $? ${(q)v}; zpty -w c $'\x04'; zpty -r c; print $?; zpty -d c; zpty -t c
"""

# Only macOS's zsh is sure to have this one.
if sys.platform == "darwin":
    SCRIPTS += r"""
zmodload zsh/pcre; print $?; pcre_compile '('; pcre_compile 'b(c)?(d)'; pcre_match -b abdx; print $? $MATCH "${(qq@)match}" $ZPCRE_OP; setopt rematchpcre; [[ xay =~ 'a(b)?(y)' ]]; print $? $MATCH $mbegin / $mend; [[ xay =~ '*' ]]; [[ a =~ $'a\0b' ]]; pcre_match -n 9 a; print $?
"""


def run(shell, script):
    p = subprocess.run([shell, "-fc", script], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    text = (p.stdout + b"--\n" + p.stderr).decode(errors="replace")
    return f"{text}={p.returncode}\n".replace(shell, "zsh").replace("bzsh:", "zsh:")


def main():
    bzsh, zsh = sys.argv[1:]
    scripts = SCRIPTS.strip().splitlines()
    bad = 0
    for script in scripts:
        want, got = run(zsh, script), run(bzsh, script)
        if want != got:
            bad += 1
            print(f"--- {script}\nzsh prints:\n{want}bzsh prints:\n{got}")
    print(f"{bad} of {len(scripts)} scripts differ")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
