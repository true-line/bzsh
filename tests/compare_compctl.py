#!/usr/bin/env python3
"""Types the same keys into two shells that complete with `compctl`, or with nothing set up at all, and
compares what the screens show.

usage: compare_compctl.py BZSH ZSH [NAME...]
       compare_compctl.py BZSH ZSH --random SEED COUNT

ZSH is a zsh 5.9 with its zsh/compctl module. Needs `pyte`. See compare_interactive.py. A word in capital
letters in a line of keys, such as TAB, is that key."""
import os, random, sys
from concurrent.futures import ThreadPoolExecutor
import compare_interactive as base

SETUP = r"""
mkdir -p dir/sub other/deep; touch dir/a.c dir/b.c dir/b.h other/deep/x.c 'one file' two.c two.h three.o .hidden '~odd' 'q$uote'
echo >run1; echo >run2; chmod +x run1 run2
mkdir bin; for i in cmdone cmdtwo cmdtwin; do echo >bin/$i; done; chmod +x bin/*; PATH=$HOME/bin
hash -d proj=$HOME/other
typeset -a listvar listing; typeset -i intvar=3 intval=4; export EXPVAR=1; typeset -A hsh; hsh=(alpha 1 beta 2 'al pha' 3)
funone() { : }; funtwo() { : }; alias alone=x alto=y; alias -g GLOB1=z; PROMPT='%% '
unset ASAN_OPTIONS; disable log private 2>/dev/null; unset watch WATCH LOGCHECK WATCHFMT
words=(red green 'light blue' greenish)
"""
def case(rc, *lines):
    keys = {"TAB": b"\t", "UNDO": b"\x1f", "LEFT": b"\x1b[D", "LIST": b"\x04", "KILL": b"\x15", "HOME": b"\x01", "MENU": b"\x18m", "BACK": b"\x18b"}
    steps = []
    for l in lines:
        out, word = [b""], ""
        for part in l.split("|"):
            if part in keys: out.append(keys[part])
            else: out.append(part.encode())
        steps += [x for x in out if x]
        steps.append(b"\x15" if not l.endswith("|") else b"")
        steps.append(b"\x0b\x0c")
    return ([s for s in steps if s], SETUP + "bindkey '^Xm' menu-complete; bindkey '^Xb' reverse-menu-complete\n" + rc)

CASES = {
    "commands": case("", "cmdo|TAB", "cmdt|TAB|TAB", "fun|TAB|TAB|TAB", "al|TAB", "whil|TAB", "autol|TAB", "nosuch|TAB", "sudo cmdo|TAB"),
    "commands with a path": case("", "./r|TAB|TAB", "dir/|TAB", "bin/cmdo|TAB", "$HOME/bin/cmdo|TAB"),
    "command as a file": case("", "=cmdo|TAB", "ls =cmdt|TAB|TAB", "ls =al|TAB"),
    "files": case("", "ls t|TAB|TAB|TAB", "ls on|TAB", "ls dir/|TAB|TAB|TAB", "ls dir/a|TAB", "ls .h|TAB", "ls q|TAB", "ls nosuch|TAB", "ls |TAB|TAB"),
    "files in quotes": case("", "ls 'on|TAB", 'ls "on|TAB', "ls $'on|TAB", "ls one\\ |TAB", "ls 'dir/a|TAB", "ls \"$HOME/tw|TAB|TAB"),
    "files deeper": case("", "ls o/d/x|TAB", "ls other/d|TAB|TAB|TAB", "ls $HOME/di|TAB", "ls ${HOME}/di|TAB", "ls //et|TAB"),
    "named directories": case("", "ls ~pr|TAB", "ls ~proj/|TAB|TAB", "ls ~roo|TAB", "ls ~/di|TAB", "ls ~nosu|TAB", "ls ~/tw|TAB|TAB|TAB"),
    "parameters": case("", "echo $intv|TAB|TAB|TAB", "echo $EXPV|TAB", "echo ${intva|TAB", "echo ${intvar}x$EXPV|TAB", "echo a$EXP|TAB", "echo ${(U)EXPV|TAB", "echo $dir/|TAB"),
    "arithmetic": case("", "echo $((intva|TAB", "(( 1+EXPV|TAB", "(( intv|TAB|TAB", "let intvar|TAB"),
    "subscripts": case("", "echo $hsh[al|TAB|TAB|TAB", "echo ${hsh[be|TAB", "hsh[be|TAB", "echo $listvar[intva|TAB", "echo $hsh[|TAB|TAB", "(( hsh[$intv|MENU|MENU|MENU", "(( hsh[$EXPV|TAB", "(( hsh[1+${intv|MENU|MENU", "(( hsh[al|TAB"),
    "backquotes": case("", "echo `prin|TAB", "echo \"`prin|TAB", "echo `print $lon|TAB"),
    "options": case("", "setopt autol|TAB|TAB", "unsetopt noauto|TAB", "set -o autoli|TAB"),
    "conditions": case("", "[[ -f tw|TAB|TAB", "[[ a -nt tw|TAB", "[[ intva|TAB", "[[ -n tw|TAB|TAB"),
    "values": case("", "x=di|TAB", "x=(di|TAB", "x=~pr|TAB", "EXPVAR=dir/a|TAB", "export x=di|TAB", "x=di|TAB| cmdo|TAB"),
    "redirections": case("", "cat <tw|TAB|TAB", "cat > di|TAB", "cmdone 2>dir/a|TAB"),
    "cursor in the word": case("setopt completeinword", "ls twx.c|LEFT|LEFT|LEFT|TAB", "ls dir/a|LEFT|LEFT|LEFT|LEFT|TAB", "ls t.c|LEFT|LEFT|TAB", "ls di/b.h|LEFT|LEFT|LEFT|LEFT|TAB"),
    "cursor in the word, not completeinword": case("", "ls tw.c|LEFT|LEFT|TAB", "ls dir/a|LEFT|LEFT|LEFT|TAB"),
    "braces": case("", "ls {t|TAB", "ls {two.c,di|TAB", "ls dir/{a.c,b|TAB|TAB", "ls {two.c,on}|LEFT|TAB", "ls x{a,dir/a|TAB"),
    "wildcards": case("", "ls t*|TAB", "ls no*such|TAB", "ls [|TAB", "ls *.zzz|TAB"),
    "wildcards with globcomplete": case("setopt globcomplete", "ls *.c|TAB|TAB|TAB", "ls t*o|TAB|TAB", "ls d*/a|TAB", "ls *e|TAB|TAB", "fun*o|TAB|TAB"),
    "menu": case("", "ls tw|MENU|MENU|MENU", "ls tw|BACK|BACK|MENU", "cmdt|MENU|MENU"),
    "menu options": case("setopt menucomplete", "ls t|TAB|TAB|TAB|TAB", "ls dir/|TAB|TAB| x"),
    "fignore": case("fignore=(.h .o)", "ls tw|TAB", "ls th|TAB", "ls dir/b|TAB", "ls t|TAB|TAB", "ls t|LIST"),
    "listing": case("bindkey '^D' list-choices", "ls t|LIST", "cmdt|LIST", "ls ~|LIST", "echo $intv|LIST", "ls dir/|LIST"),
    "listing options": case("setopt listpacked listrowsfirst nolisttypes; bindkey '^D' list-choices", "ls |LIST", "fun|LIST"),
    "autocd": case("setopt autocd cdablevars; dirvar=/tmp", "di|TAB", "dirv|TAB"),

    "-k": case("compctl -k words paint; compctl -k '(one two \"x y\" $HOME)' lit", "paint r|TAB", "paint g|TAB|TAB|TAB", "paint li|TAB", "paint 'li|TAB", "paint z|TAB", "lit |TAB|TAB|TAB|TAB|TAB"),
    "-Q": case("compctl -Q -k '(a\\ b $HOME x\\$y)' q; compctl -k '($HOME)' p", "q a|TAB", "q $|TAB", "q x|TAB", "p |TAB", "p '|TAB"),
    "-g": case("compctl -g '*.c' cc; compctl -g '*.c *.h' + -g '*(-/)' cc2; compctl -/ cd2; compctl -g '~/dir/*.c' abs; compctl -g '=cmdone' eq",
               "cc |TAB|TAB", "cc d|TAB", "cc dir/|TAB|TAB|TAB", "cc2 |TAB|TAB|TAB", "cc2 d|TAB", "cc2 dir/|TAB|TAB", "cd2 |TAB|TAB|TAB", "cd2 dir/|TAB", "abs |TAB|TAB", "abs ~/dir/|TAB|TAB", "eq |TAB"),
    "-W": case("compctl -W dir -f w1; compctl -W '(dir other/deep)' -g '*.c' w2; compctl -W $HOME/other -/ w3; dirs=(dir other); compctl -W dirs -f w4", "w1 |TAB|TAB|TAB", "w2 |TAB|TAB|TAB", "w3 |TAB|TAB", "w4 |TAB|TAB", "w1 a|TAB"),
    "-s": case("compctl -s 'dir/*.c $words[1] ~/tw*' s1; compctl -s '$(echo sub1 sub2)' s2", "s1 |TAB|TAB|TAB|TAB|TAB", "s2 |TAB|TAB|TAB", "s1 r|TAB"),
    "-K": case("fn() { reply=(\"<$1>\" \"[$2]\" $# ab ac) }; compctl -K fn k1; compctl -U -K fn k2; compctl -K nofn k3; rl() { read -l a; read -ln b; read -c c d e; read -cn f; read -Ac g; reply=(\"$a|$b|$c|$d|$e|$f|$#g\") }; compctl -U -K rl k4; compctl -K rl k5",
                "k1 a|TAB|TAB|TAB", "k1 |TAB|TAB|TAB", "k2 xy|TAB|TAB|TAB", "k3 a|TAB", "k4 one 'two' x|TAB", "k5 a b |TAB", "k2 ab|LEFT|TAB|TAB"),
    "-K in the middle": case("setopt completeinword; fn() { reply=(\"${1}mid$2\" zz) }; compctl -K fn k1; compctl -U -K fn k2", "k1 ab|LEFT|TAB", "k2 ab|LEFT|TAB"),
    "-P -S": case("compctl -k words -P '[' -S ']' ps; compctl -k words -S ', ' sp; compctl -f -P x: pf; compctl -k words -S '' no; compctl -k words -qS , rm; compctl -f -S '\\ ' es",
                  "ps r|TAB", "ps [r|TAB", "ps gr|TAB|TAB|TAB", "ps [red]|LEFT|LEFT|TAB", "sp r|TAB|x", "pf tw|TAB|TAB", "pf x:dir/a|TAB", "no r|TAB|x", "rm r|TAB| x", "rm r|TAB|x", "es on|TAB"),
    "-X -Y": case("compctl -k words -X 'pick %d' x1; compctl -k words -Y '$intvar colors %n' x2; compctl -X 'only text' x3; compctl -k words -J a -X first + -k words -X second x4; compctl -k '(zz)' -X %Bbold%b x5",
                  "x1 |TAB|TAB", "x1 g|TAB|TAB", "x2 |TAB", "x3 |TAB", "x4 |TAB", "x5 y|TAB", "x5 |TAB"),
    "-J -V": case("compctl -k '(b a c b)' -V v v1; compctl -k '(b a c b b)' -V v -1 v2; compctl -k '(b a c b b)' -V v -2 v3; compctl -k '(b a c)' -J x -t+ + -k '(z y b)' -J y v4; compctl -k '(b a)' -J x -X one -t+ + -k '(z y)' -V y -X two v5",
                  *(f"v{i} |TAB|TAB|TAB|TAB" for i in range(1, 6))),
    "-y": case("ex() { reply=(\"<$#>\" $@) }; compctl -k words -y '(line1 line2 li)' y1; compctl -k words -y ex y2; lines=($'a\\nb' c); compctl -k words -y '$lines' y3; compctl -k words -y '(one)' -J g -X expl y4; long=(${(l:90::x:)}); compctl -k words -y '$long' y5; compctl -k words -y '$nosuch' y6",
               *(f"y{i} |TAB|TAB|TAB" for i in range(1, 7))),
    "-y with complist": case("zmodload zsh/complist; lines=($'a\\nb' c); compctl -k words -y '$lines' y3; compctl -k words -y '(line1 line2 li)' y1", "y1 |TAB|TAB|TAB", "y3 |TAB|TAB"),
    "-M": case("compctl -M 'm:{a-z}={A-Z}' m0; compctl -k '(FooBar foobaz Foo.Bar)' -M 'm:{a-z}={A-Z}' m1; compctl -k '(foo.bar foo.baz f.b)' -M 'r:|.=* r:|=*' m2; compctl -f -M 'm:{a-z}={A-Z}' m3; touch UPPER", "m1 foob|TAB|TAB", "m1 fo|TAB|TAB|TAB", "m2 f.b|TAB|TAB|TAB", "m3 upp|TAB", "m1 zz|TAB"),
    "global matchers": case("compctl -M '' 'm:{a-z}={A-Z}' 'r:|[.]=* r:|=*'; touch UPPER U.v.w; compctl -k words -M 'l:|=*' m1", "ls upp|TAB", "ls u.w|TAB", "ls U.w|TAB", "ls tw|TAB", "m1 een|TAB|TAB", "ls zzz|TAB"),
    "-x": case("compctl -x 's[--]' -k '(help version)' -P -- - 's[-]' -k '(a b c)' -P - - 'p[1]' -k '(sub1 sub2)' - 'p[2,3]' -k '(second)' -- -f x1", "x1 |TAB|TAB", "x1 --|TAB|TAB", "x1 --h|TAB", "x1 -|TAB|TAB", "x1 sub1 |TAB", "x1 a b |TAB", "x1 a b c tw|TAB|TAB"),
    "-x with words": case("compctl -x 'c[-1,-o]' -k '(opt)' - 'C[-1,-[ab]*]' -k '(pat)' - 'w[1,go]' -k '(gone)' - 'W[1,x*]' -k '(xs)' - 'm[4]' -k '(four)' -- -k '(rest)' x2", "x2 -o |TAB", "x2 -a |TAB", "x2 -bcd |TAB", "x2 go 1 |TAB", "x2 xyz 1 |TAB", "x2 q |TAB", "x2 1 2 |TAB", "x2 1 2 3 |TAB"),
    "-x with parts": case("compctl -x 'n[1,=]' -k '(val1 val2)' - 'n[-1,:]' -k '(last)' - 'N[1,@%]' -k '(host1)' - 'S[pre]' -k '(prefix preset)' - 'n[2,/]' -f -- -k '(key=)' -S '' x3", "x3 k|TAB|v|TAB|TAB", "x3 a:b:|TAB", "x3 me@|TAB", "x3 me%ho|TAB", "x3 pre|TAB|TAB", "x3 a=|TAB"),
    "-x with ranges": case("compctl -x 'r[-exec,;]' -l '' - 'R[-b*]' -k '(after)' - 'q[s]' -k '(single)' , -k '(x)' - 'q[d]' -k '(double)' -- -k '(none)' fnd; compctl -k '(arg)' cmdone", "fnd -exec cmdo|TAB", "fnd -exec cmdone |TAB", "fnd -exec cmdone a \\; |TAB", "fnd '|TAB", 'fnd "|TAB', "fnd |TAB"),
    "-x with and, or": case("compctl -x 's[-] p[1], s[+] p[2]' -k '(-one +two)' - 's[-],s[+]' -k '(-x +x)' -- -k '(no)' ao; compctl -x 'p[1]' -k '(aa)' -t- - 'p[1,2]' -k '(ab)' -tx - 'p[1]' -k '(ac)' -- -k '(ad)' ao2", "ao -|TAB", "ao +|TAB", "ao a +|TAB", "ao a -|TAB", "ao z|TAB", "ao n|TAB", "ao2 |TAB|TAB|TAB|TAB", "ao2 1 |TAB|TAB"),
    "retry": case("compctl -k '(aa ab)' -t+ + -k '(ac)' + -k '(ad)' r1; compctl -k '(aa)' -tn r2; compctl -k '(aa)' + -k '(ba)' + -f r3; compctl -k '(aa)' + r4; compctl -k '(aa)' -tq r5", "r1 a|TAB|TAB|TAB|TAB", "r1 ad|TAB", "r2 b|TAB", "r2 t|TAB", "r3 b|TAB", "r3 tw|TAB", "r4 tw|TAB"),
    "-l -h": case("compctl -l '' sudo; compctl -k '(arg1 arg2)' cmdone; compctl -l cmdone lc; compctl -h '' hh; compctl -h 'cmdone' h2; compctl -x 'p[1]' -h 'sub' -- hx; compctl -k '(deep)' sub", "sudo cmdo|TAB", "sudo cmdone |TAB|TAB", "sudo ls tw|TAB|TAB", "lc |TAB", "hh cmdo|TAB", "hh 'cmdone a|TAB", "hh 'cmdone |TAB|TAB", 'hh "ls tw|TAB|TAB', "hh cmdone\\ |TAB", "h2 a|TAB", "h2 'x a|TAB", "hx de|TAB", "hh 'ls \"on|TAB"),
    "-D -C -T": case("compctl -D -k words; compctl -C -k '(comm1 comm2)' + -c; compctl -T -x 'S[@]' -k '(@home @work)' -- + -tn", "ls r|TAB", "comm|TAB|TAB", "cmdo|TAB", "ls @|TAB|TAB", "x=r|TAB", "ls @h|TAB", "ls > r|TAB"),
    "patterns": case("compctl -k '(pat)' 'cmd*'; compctl -k '(second)' -tn '*two'; compctl -k '(path)' '*/bin/*win'; compctl -k '(alone)' cmdone", "cmdone |TAB", "cmdtwo |TAB", "cmdtwin |TAB", "./cmdx |TAB", "cmdone a|TAB"),
    "names with a path": case("compctl -k '(arg)' cmdone; compctl -k '(eq)' foo", "bin/cmdone |TAB", "=cmdone |TAB", "/x/y/foo |TAB"),
    "shell things": case("compctl -F f1; compctl -a a1; compctl -R a2; compctl -G a3; compctl -B b1; compctl -m m1; compctl -w w1; compctl -A p1; compctl -I p2; compctl -E p3; compctl -p p4; compctl -v p5; compctl -n nn; compctl -o oo; compctl -b bb; compctl -u uu; compctl -N n1; compctl -Fd fd; disable -f funtwo; disable while; compctl -wd wd; compctl -O o1; compctl -Z z1; compctl -Bde bde; disable -a alto; compctl -ad ad; compctl -c c1",
                         "f1 fun|TAB", "a1 al|TAB", "a2 |TAB", "a3 |TAB", "b1 autol|TAB", "m1 cmdt|TAB|TAB", "w1 whi|TAB", "w1 un|TAB", "p1 lis|TAB|TAB", "p2 int|TAB|TAB", "p3 EXP|TAB", "p4 EXP|TAB", "p4 intva|TAB|TAB", "p5 EXPV|TAB", "nn pro|TAB", "oo autol|TAB", "oo auto|TAB|TAB", "bb self-ins|TAB", "bb backward-kill|TAB|TAB", "uu roo|TAB", "n1 EXPV|TAB", "fd |TAB", "wd |TAB", "ad |TAB", "c1 cmdo|TAB", "c1 dir/|TAB"),
    "jobs and history": case("compctl -j jj; compctl -z zz; compctl -r rr; compctl -H 0 '' h0; compctl -H 1 '' h1; print -s 'one two three'; print -s \"tea 'coffee' tomato\"; print -s last\nzmodload zsh/zselect; { zselect -t 6000 } &", "jj |TAB", "zz |TAB", "rr |TAB", "h0 |TAB|TAB", "h1 |TAB", "h0 to|TAB"),
    "changing rules": case("fn() { compctl -k '(new)' ch; reply=(old) }; compctl -K fn ch", "ch |TAB", "ch |TAB"),
    "compcall": case("c() { compcall }; zle -C cc complete-word c; bindkey '^Xm' cc; c2() { compcall -D || compadd none }; zle -C cb complete-word c2; bindkey '^Xb' cb; compctl -k words paint; compctl -K fn pk; fn() { reply=(\"got$1\" go2) }; compctl -T -x 'S[@]' -k '(@home)' -tn --",
                    "paint r|MENU", "ls tw|MENU", "ls 'on|MENU", "ls on|MENU", "pk go|MENU", "cmdo|MENU", "ls dir/a|MENU", "ls @|MENU", "paint gr|BACK", "ls n|BACK", "cmdo|BACK", "echo $EXPV|MENU", "ls ~pr|MENU", "cat < tw|MENU", "paint 'li|MENU"),
    "compcall after compset": case("c() { compset -P '*:'; compcall }; zle -C cc complete-word c; bindkey '^Xm' cc; c2() { compset -q; compcall }; zle -C cb complete-word c2; bindkey '^Xb' cb; c3() { words=(paint x); CURRENT=2; compcall -T }; zle -C cd complete-word c3; bindkey '^Xn' cd; compctl -k words paint",
                    "paint a:r|MENU", "ls a:tw|MENU", "ls 'paint r|BACK", "ls r|\x18n"),
    "read elsewhere": case("", "read -l x\r|", "read -c x\r|", "echo $?\r|"),
}

# What pyenv, rbenv and npm set up, with functions in place of the programs.
TOOLS = r"""
pyenv() { case $1 in commands) print -l install local versions;; completions) shift; print -l -- --help $#-$1;; esac }
npm() { print -rl -- in$COMP_CWORD-$COMP_POINT-$#words "run $COMP_LINE" }
compctl -K _pyenv pyenv
_pyenv() {
  local words completions
  read -cA words
  if [ "${#words}" -eq 2 ]; then completions="$(pyenv commands)"; else completions="$(pyenv completions ${words[2,-2]})"; fi
  reply=(${(ps:\n:)completions})
}
_npm_completion () {
  local cword line point words si
  read -Ac words
  read -cn cword
  let cword-=1
  read -l line
  read -ln point
  si="$IFS"
  if ! IFS=$'\n' reply=($(COMP_CWORD="$cword" COMP_LINE="$line" COMP_POINT="$point" npm completion -- "${words[@]}" 2>/dev/null)); then
    local ret=$?
    IFS="$si"
    return $ret
  fi
  IFS="$si"
}
compctl -K _npm_completion npm
"""
# Set $ZSH_FUNCTIONS to the directories of zsh's own completion functions if a shell doesn't find them.
FUNCTIONS = f"fpath=({os.environ['ZSH_FUNCTIONS']} $fpath)\n" if 'ZSH_FUNCTIONS' in os.environ else ''
TYPED = ("pyenv |TAB|TAB", "pyenv i|TAB", "pyenv install |TAB|TAB", "pyenv local x -|TAB", "npm |TAB|TAB", "npm install i|TAB", "npm r|TAB", "echo a; npm i|TAB", "ls t|TAB")
CASES["tools"] = case(TOOLS, *TYPED)
CASES["tools after compinit"] = case(FUNCTIONS + base.COMPINIT + TOOLS, *TYPED)
CASES["tools before compinit"] = case(TOOLS + FUNCTIONS + base.COMPINIT, *TYPED)

def random_case(seed):
    """Definitions with random options, and lines for them."""
    r = random.Random(seed)
    q = lambda t: "'" + t.replace("'", "'\\''") + "'"
    def options(deep):
        out = []
        for _ in range(r.choice([1, 1, 2, 2, 3])):
            out.append(r.choice([
                lambda: "-f", lambda: "-/", lambda: "-c", lambda: "-F", lambda: "-a", lambda: "-v", lambda: "-U", lambda: "-Q", lambda: "-q -S " + r.choice([",", "/", "' '"]),
                lambda: "-k words", lambda: "-k " + q(r.choice(["(aa ab a.b)", "(red t1 two)", "(x=1 x=2 y)", "(-a -b --all)", "(a\\ b c'd)", "(Foo foO FOO)", "(a/b a/c b/c)"])),
                lambda: "-g " + q(r.choice(["*.c", "*.h t*", "*(/)", "d*", "~/dir/*", ".*"])), lambda: "-W " + r.choice(["dir", "other", "'(dir other)'"]),
                lambda: "-s " + q(r.choice(["a1 'b 2'", "*.c", "$words", "{p,q}r"])), lambda: "-K " + r.choice(["fn", "gn"]),
                lambda: "-P " + r.choice(["x", "'['", "dir/", "-"]), lambda: "-S " + r.choice(["y", "']'", "/", "' '", "''"]),
                lambda: "-X " + r.choice(["title", "'two words'"]), lambda: "-Y '<$intvar>'", lambda: "-J " + r.choice(["g1", "g2"]), lambda: "-V " + r.choice(["g1", "g2"]), lambda: r.choice(["-1", "-2"]) + " -V g3",
                lambda: "-y " + r.choice(["'(l1 l2)'", "ln"]), lambda: "-M " + q(r.choice(["m:{a-z}={A-Z}", "r:|.=* r:|=*", "l:|=* r:|=*", "m:{a-zA-Z}={A-Za-z}"])),
                lambda: "-t" + r.choice(["+", "n", "-", "x"]), lambda: "-l " + r.choice(["''", "c1", "ls"]), lambda: "-h " + r.choice(["''", "c1"]), lambda: "-H " + r.choice(["0", "1", "2"]) + " ''",
            ])())
        return " ".join(out)
    def condition():
        one = lambda: r.choice(["s[-]", "s[x]", "s[a]", "S[a]", "p[1]", "p[2,-1]", "p[-1]", "c[-1,a]", "c[0,re]", "C[-1,-*]", "w[1,a]", "W[1,a*]", "n[1,/]", "n[-1,=]", "N[1,=:]", "m[2]", "m[3,9]", "r[a,b]", "r[-a]"[:4] + ",z]", "R[-*,;]", "q[s]", "q[d]", "s[a][x][-]"])
        return q(r.choice([one, one, lambda: one() + " " + one(), lambda: one() + ", " + one()])())
    rules = []
    for i in range(1, 6):
        d = f"compctl {options(0)}"
        if r.random() < 0.4: d += " -x " + " - ".join(f"{condition()} {options(1)}" for _ in range(r.choice([1, 2, 3]))) + " --"
        for _ in range(r.choice([0, 0, 0, 1, 1, 2])): d += " + " + options(0)
        rules.append(f"{d} c{i}")
    if r.random() < 0.2: rules.append("compctl -M '' 'm:{a-z}={A-Z}'")
    if r.random() < 0.2: rules.append("compctl -T " + options(0) + " -tn")
    if r.random() < 0.2: rules.append("compctl -D " + options(0))
    setup = r.choice(["", "", "setopt completeinword", "setopt globcomplete", "setopt menucomplete", "setopt noautolist", "setopt recexact", "setopt listambiguous", "setopt alwaystoend", "setopt noautomenu", "setopt listpacked"])
    words = ["", "", "a", "t", "tw", "r", "g", "d", "dir/", "dir/a", "other/d", "x", "x=", "-", "--", "f", "A", "'a", '"', "'t", "o", "*", "t*", "l", ".", "a.", "[", "$HOME/t", "~/d", "=", "=cmd", "a/", "\\"]
    lines = []
    for _ in range(9):
        before = "".join(r.choice(["a", "-a", "x y", "red", "b", "-b -c", ";z"]).replace(";", "\\;") + " " for _ in range(r.choice([0, 0, 1, 2])))
        l = f"c{r.randint(1, 5)} {before}{r.choice(words)}"
        if r.random() < 0.2: l += "|LEFT"
        lines.append(l + "|TAB" * r.choice([1, 2, 2, 3]))
    return case("fn() { reply=(\"$1\" a${2}b ab re) }; gn() { reply=(one two 'th ree') }; ln() { reply=(\"<$#>\" $1) }; print -s 'first line'; print -s second\n" + setup + "\n" + "\n".join(rules), *lines)

def same_but_order(x, y):
    """zsh lists unsorted names in the order of its hash tables."""
    return bool(x and y) and x[1] == y[1] and sorted(" ".join(x[0]).split()) == sorted(" ".join(y[0]).split())

def check(name, shells):
    """Unlike the one in compare_interactive.py this goes on after a difference, with the next line."""
    steps = [b"start"] + CASES[name][0]
    a, b = (base.run(shell, CASES[name], 0.25)[0] for shell in shells)
    out, line, differs = [], b"", False
    for i, step in enumerate(steps):
        x, y = (r[i] if i < len(r) else None for r in (a, b))
        # The option `copyonwrite` is only in bzsh.
        if x: x = ([l.replace("all 198 possibilities", "all 197 possibilities") for l in x[0]], x[1])
        line += b"<TAB>" if step == b"\t" else step
        if x != y and not differs and not same_but_order(x, y):
            differs = True
            out.append(f"  {line!r}")
            for who, shown in (("ours", x), ("zsh ", y)):
                out += [f"    {who}: had ended"] if shown is None else [f"    {who}|{l}" for l in shown[0] if l] + [f"    {who} cursor {shown[1]}"]
        if step.endswith(b"\x0c"): line, differs = b"", False
    return out

if __name__ == "__main__":
    shells = [os.path.abspath(p) for p in sys.argv[1:3]]
    if sys.argv[3:4] == ["--random"]:
        first, count = int(sys.argv[4]), int(sys.argv[5])
        CASES = {str(i): random_case(i) for i in range(first, first + count)}
        del sys.argv[3:]
    names = [n for n in CASES if not sys.argv[3:] or n in sys.argv[3:]]
    bad = 0
    with ThreadPoolExecutor(8) as pool:
        for name, out in zip(names, pool.map(lambda n: check(n, shells), names)):
            if out:
                bad += 1
                print(f"{name}: differs")
                if name.isdigit(): print(CASES[name][1].split("menu-complete\n", 1)[1])
                print("\n".join(out))
    print(f"{len(names)} cases, {bad} differ")
    sys.exit(bad > 0)
