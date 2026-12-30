#!/usr/bin/env python3
"""Compares what completion keys do in the whole shell with a real zsh.

    tests/compare_tab.py ZSH TABCHECK

TABCHECK is the built tools/tabcheck. Each case is a script and then keys: the letter of a widget, and
the line that it starts with, where `|` is the cursor. Without a line the key goes on from the last one.
Small letters use the completion function `fn` of the script. What `fn` prints is compared, too.

Left out, because zsh is wrong or needs compctl: `expand-word` deletes "$HOME"x and an empty "$x".
"""
import difflib, os, pty, select, subprocess, sys, tempfile, time

ZSH, TABCHECK = sys.argv[1:3]

CASES = [
    (r'''fn() { say "${(t)PREFIX} ${(t)QIPREFIX} ${(t)words} ${(t)CURRENT} ${(t)compstate} [$PREFIX|$SUFFIX|$IPREFIX|$CURRENT|$words]"
 for k in ${(ok)compstate}; do say "$k=$compstate[$k]"; done
 g; say "$PREFIX $?" 
 [[ -prefix a* ]]; say $?;  [[ -prefix 'a*' ]]; say $?; [[ -prefix 2 a* ]]; say $?; [[ -suffix a ]]; say $?;[[ -after ls ]]; say $?; [[ -between ls x ]]; say $?
 compadd alpha alpine beta; say $? $compstate[nmatches] $compstate[unambiguous] $compstate[unambiguous_cursor]
 compstate[foo]=3; say "$compstate[foo] $+compstate[bar] $+compstate[vared] $+compstate[context]"
 (( compstate[list_max] = 7 )); say $compstate[list_max]; compstate[list_max]=2+3;  say $compstate[list_max]
 }
g() { say in $PREFIX; compset -P '?'; say "$? $IPREFIX/$PREFIX"; h; say $IPREFIX/$PREFIX }
h() { compset -P '?'; PREFIX=zzz; compstate[restore]= ; }''', r'''
cls al|x foo
o
'''.strip().split('\n')),
    (r'''fn() { compadd -- alpha alpine beta 'sp ace' "q'r"; }''', r'''
cal|
c
c
cls s|p
c
cls be|
c
m
m
m
r
a
mx a|x
m
a
la|
oecho $HO|
oecho $HOME|
oecho *a|
oecho al*|
eecho al*|
eecho ~/|
oecho ~/|
eecho {a,b}c|
eecho x{a,b}|c d
eecho $(echo a b)|
eecho =ls|
eecho nothing|
eecho $(echo|
eecho nomatch*|
Oecho nomatch*|
Eecho $[1+2]|
oecho sp|ace
pecho al|zzz
pecho alzzz|x
'''.strip().split('\n')),
    (r'''fn() { compadd -f -- alpha alpine dir direct ; }''', r'''
Cls al|
C
Cls b|
Cls d|
C
M
M
R
Cls dir/|
M
M
A
Cls ./b|
Cls ~/w/b|
Cls di|r
Oecho $HOM|
Oecho ${HOM|
Oecho $HOME/w/be|
Cls > be|
Cls sp|
Cls .h|
Cls /et|
Oecho b|; ls
Mls al|
A
M
Cprintenv; ls 'be|
Cls "sp|
'''.strip().split('\n')),
    (r'''fn() { say "$PREFIX/$SUFFIX $CURRENT $words"; compadd -- alpha alpine ; compadd "$@"; }''', r'''
pecho al|zzz
pecho alpin|zzz
pecho alzzz|x
pecho |
pecho alpin| b
Eecho "a b"|x
Eecho "a b"$HOME|x
Eecho $HOME|x
Eecho 'a'*|
Eecho \$HOME|
Eecho sp*|
Eecho ~nosuch|
Eecho {al,sp}*|
Eecho $nope|
Eecho $nope*|
Eecho `echo hi`|
Eecho $[1+2]|
Eecho =nosuch|
'''.strip().split('\n')),
    (r'''fn() { : }''', r'''
Eecho $(echo|
Eecho a|
Eecho nomatch*|
oecho nomatch*|
oecho $((1+|
oecho "a|
Eecho "$HOME|
Eecho $HOME[1,2]|
Eecho ${HOME|
Eecho a{b|
'''.strip().split('\n')),
    (r'''fn() { : }
XX=foo; YY=''', r'''
Eecho "$XX"|
Eecho "$XX|
Eecho "$XX"/b|
Eecho "$XX$XX"|
Eecho "a$XX"|
Eecho x"$XX"|
Eecho "${XX}"|
Eecho '$XX'|
Eecho "$XX" b|
oecho "$XX"|
Eecho ${(q)XX}|
Eecho "$(echo hi)"|
Eecho "`echo hi`"|
'''.strip().split('\n')),
    (r'''fn() { : }
mkdir -p 'a dir/sub' '$x'; : > 'a dir/file one'; : > '$x/yy'; : > 'a dir/sub/z' ''', r'''
Cls a\ dir/|
Cls a\ dir/f|
Cls 'a dir/f|
Cls "a dir/s|
Cls a\ dir/sub/|
Cls \$x/|
Cls '$x/|
Cls ~/w/a\ d|
Oecho $HOME/w/be|
Oecho "$HOME/w/be|
Cls dir/o|
Cls /u|
Cls /usr/bi|
Cls /usr/bin/lesskeyx|
Cprintenv|
C/usr/bin/printen|
C./di|
Oprint $PAT|
Oprint "$PATH|
Oprint ${(q)HOM|
CHOM|
CHOME=be|
Cx=(be|
Cls;ls be|
Cls dir/one be|
Cwhile tru|
Cbe|
Cexpor|
Cls <be|
Cls $(cat be|
'''.strip().split('\n')),
]

FILES="mkdir w; cd w; : > alpha; : > alpine; : > beta; : > 'sp ace'; mkdir dir direct; : > dir/one; : > dir/two; : > .hid\n"

def zq(s):
    return "'"+s.replace("'","'\\''")+"'"

def ours(code, steps):
    d=tempfile.mkdtemp()
    open(d+'/s','w').write(f'PATH={zq(os.environ["PATH"])}; LANG=C.UTF-8; LISTMAX=100000; HOME={d}\ncd {d}\n{FILES}say() {{ print -ru9 -- "$@" }}\n{code}\nexec 9>{d}/out 2>&9\n')
    open(d+'/c','w').write('\n'.join(steps)+'\n')
    p=subprocess.run([TABCHECK,d+'/s',d+'/c'],capture_output=True,text=True,timeout=60,errors='replace')
    if p.returncode: print('OURS rc',p.returncode,p.stderr[-2000:])
    return open(d+'/out',errors='replace').read().replace(d,'D') if os.path.exists(d+'/out') else '', p.stdout.replace(d,'D')

W = dict(c='complete-word',m='menu-complete',r='reverse-menu-complete',a='accept-and-menu-complete',l='list-choices',e='expand-word',o='expand-or-complete',p='expand-or-complete-prefix',x='menu-expand-or-complete')

def theirs(code, steps):
    d=tempfile.mkdtemp()
    run=''
    for s in steps:
        if len(s)>1:
            a,_,b=s[1:].partition('|'); run+=f'zle .beginning-of-line; BUFFER={zq(a+b)}; CURSOR={len(a)}\n'
        k=s[0]; name='w_'+k if k.islower() and k not in 'ea' else '.'+W[k.lower()]
        run+=f'zle {name} -N; r=$?; print -r -- "${{BUFFER[1,CURSOR]}}|${{BUFFER[CURSOR+1,-1]}}|$r" >> {d}/res\n'
    wid=''.join(f'zle -C w_{k} {v} fn\n' for k,v in W.items())
    open(d+'/s','w').write(f'cd {d}\n{FILES}unsetopt beep; PS1=; LISTMAX=100000\n{wid}say() {{ print -ru9 -- "$@" }}\n{code}\nrun() {{\n{run}}}\ngo() {{ exec 9>{d}/out; run 2>&9; exec 9>&-; BUFFER=; : > {d}/done }}\nzle -N go; bindkey "^X" go; : > {d}/ready\n')
    pid,fd=pty.fork()
    if pid==0:
        os.chdir(d); os.execve(ZSH,['zsh','-f','-i'],{'TERM':'xterm','HOME':d,'LANG':'C.UTF-8','PATH':os.environ['PATH']})
    def wait(f,t):
        e=time.time()+t
        while time.time()<e and not os.path.exists(d+f):
            if select.select([fd],[],[],.05)[0]:
                try: os.read(fd,65536)
                except OSError: return
    wait('/none',.4); os.write(fd,f'source {d}/s\n'.encode()); wait('/ready',5); wait('/none',.2); os.write(fd,b'\x18'); wait('/done',15)
    os.kill(pid,9); os.waitpid(pid,0)
    g=lambda f: open(d+f,errors='replace').read().replace(d,'D') if os.path.exists(d+f) else ''
    return g('/out'),g('/res')

bad = 0
for code, steps in CASES:
    a, b = ours(code, steps), theirs(code, steps)
    if a[0] != b[0]:
        print('\n'.join(difflib.unified_diff(b[0].split('\n'), a[0].split('\n'), 'zsh', 'ours', lineterm='', n=1)))
        bad += 1
    x, y = a[1].split('\n'), b[1].split('\n')
    for i, s in enumerate(steps):
        p, q = (x[i] if i < len(x) else 'none'), (y[i] if i < len(y) else 'none')
        if p != q:
            bad += 1
            print(f'{s:24} zsh: {q:28} ours: {p}')
print(f'{sum(len(s) for _, s in CASES)} keys, {bad} differ')
sys.exit(bad > 0)
