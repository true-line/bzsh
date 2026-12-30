#!/usr/bin/env python3
"""Compares the builtins of zsh/computil in this shell with a real zsh, on random calls.

    tests/compare_computil.py ZSH TABCHECK [SEED] [COUNT] [KINDS]

TABCHECK is the built tools/tabcheck. All the calls are made in one completion. KINDS are letters: a for
comparguments, d compdescribe, f compfiles, q compquote, t comptags and comptry, v compvalues.
With CASE=number, only that one is run, and printed.

zsh itself runs out of memory or crashes on about one comparguments call in 3,000, where an option after a
set has several arguments; what follows is then "not reached". Another SEED goes on.
"""
import os, pty, random, select, subprocess, sys, tempfile, time
from pathlib import Path

ZSH, TABCHECK = sys.argv[1:3]
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else 1
COUNT = int(sys.argv[4]) if len(sys.argv) > 4 else 400
KINDS = sys.argv[5] if len(sys.argv) > 5 else 'adfqtv'

def q(s):
    return "'" + s.replace("'", "'\\''") + "'"

def words(items):
    return ' '.join(q(i) for i in items)

def some(r, items, least, most):
    return [r.choice(items) for _ in range(r.randint(least, most))]

SHOW = '; say "$?"'

def arguments(r):
    opts = ['-a', '-b', '-c', '-ab', '-abc', '--long', '--lo', '--other', '+a', '+x', '-+x', '+-y', '-d', '--', '-o', '-x']
    def arg():
        kind = r.choice([':', ':', ':', '::', '::', ':*:', ':*::', ':*:::', ':*e*:', ':*x::'])
        return kind + r.choice(['msg', 'file', 'm\\:n', '', ' ']) + r.choice([':act', ':_files', ':(a b)', ':', '', ':->st'])
    def excl():
        if r.random() < .7: return ''
        return '(' + ' '.join(some(r, ['-a', '-b', '--long', '1', '2', ':', '*', '-', 'one', 'two', 'grp', 'one--a', 'two-1', 'grp-:', 'grp-*', 'one--'], 1, 3)) + ')'
    def spec():
        t = r.random()
        hidden = '!' if r.random() < .05 else ''
        if t < .6:
            s = hidden + excl() + r.choice(['', '', '', '*']) + r.choice(opts) + r.choice(['', '', '-', '+', '=', '=-'])
            s += r.choice(['', '[about]', '[a b\\]c]'])
            for _ in range(r.choice([0, 0, 1, 1, 2, 3])): s += arg()
            return s
        if t < .85: return hidden + excl() + r.choice(['', '', '1', '2', '3']) + r.choice([':', '::']) + r.choice(['one', 'two', 'thr']) + r.choice([':x', ':y', ''])
        if t < .97: return hidden + excl() + r.choice(['*:', '*::', '*:::']) + r.choice(['rest', 'more']) + r.choice([':z', ''])
        return r.choice(['*', '-', 'abc', '(a', '-a[b', '*x:y', '-a]', ':'])
    flags = r.choice([[], [], ['-s'], ['-s'], ['-S'], ['-s', '-S'], ['-sS'], ['-A', '-*'], ['-s', '-A', '-*'], ['-M', 'm:a=b'], ['-sMx'], ['-sA', '-?*']])
    specs = []
    if r.random() < .3:
        for n in range(r.randint(1, 3)):
            specs += [r.choice(['-', '-', '+']), r.choice(['one', 'two', '(one)', '(grp)', 'grp', 'thr'])] + [spec() for _ in range(r.randint(1, 3))]
        if r.random() < .5: specs = [spec()] + specs
    else: specs = [spec() for _ in range(r.randint(1, 6))]
    line = ['cmd'] + some(r, ['-a', '-b', '-ab', '-ba', '-abc', '-abfoo', '-afoo', '-a=foo', '-a=', '--long', '--long=x', '--long=', '--longer', '--', '-', '+a', '+x', '-x', '-y', '+yz', 'one', 'two', 'x', 'e', 'abe', '', '--other', '-d', '-ob', '-o', '\\-a', '-a\\=b'], 1, 6)
    current = r.randint(2, len(line))
    word = line[current - 1]
    at = r.choice([len(word), len(word), r.randint(0, len(word))])
    out = f'words=({words(line)}); CURRENT={current}; PREFIX={q(word[:at])}; SUFFIX={q(word[at:])}\n'
    out += f'comparguments -i {q(r.choice(["", "auto %d.", "%d"]))} {words(flags)} {r.choice([":", "", ""])} {words(specs)}{SHOW}\n'
    queries = [
        'a=(); b=(); c=(); comparguments -D a b c' + SHOW + ' $a / $b / $c "[$PREFIX|$IPREFIX|$CURRENT|$words]"',
        'a=(); b=(); c=(); d=(); comparguments -O a b c d' + SHOW + ' $a / $b / $c / $d',
        f'a=(); b=(); c=(); comparguments -L {q(r.choice(opts))} a b c' + SHOW + ' $a / $b / $c',
        'x=none; comparguments -s x' + SHOW + ' $x', 'comparguments -M x' + SHOW + ' $x', 'comparguments -a' + SHOW,
        f'a=(); h=(); comparguments -W a h {r.choice([0, 1])}' + SHOW + ' "$a" "${#a}"; for k in ${(ok)h}; do say $k=${(V)h[$k]}; done',
        'comparguments -n x' + SHOW + ' $x',
    ]
    if r.random() < .3: r.shuffle(queries)
    return out + '\n'.join(queries)

def values(r):
    names = ['a', 'b', 'ab', 'abc', 'foo', 'x', 'a\\:b', 'no-x']
    def spec():
        s = ('(' + ' '.join(some(r, names, 1, 2)) + ')' if r.random() < .25 else '') + r.choice(['', '', '*']) + r.choice(names)
        return s + r.choice(['', '', '[about]', '[d\\]e]']) + r.choice(['', '', '', ':m:act', '::m:act', ':m', ':'])
    flags = r.choice([[], ['-s', ','], ['-s', ','], ['-s', ''], ['-s', ',', '-S', ':'], ['-S', ''], ['-s', ',', '-S', ''], ['-w'], ['-s', ',', '-w'], ['-w', '-s', '.', '-S', ':']])
    def text(): return ''.join(some(r, ['a', 'b', 'ab', 'abc', 'foo', 'x', ',', ',', ',', '=', '=', ':', '.', 'q', '\\', "'"], 0, 7))
    line = ['cmd', text(), text(), text()]
    specs = [spec() for _ in range(r.randint(1, 6))] if r.random() < .97 else []
    out = f'words=({words(line)}); CURRENT={r.randint(2, 4)}; PREFIX={q(text())}; SUFFIX={q(text() if r.random() < .4 else "")}\n'
    out += f'compvalues -i {words(flags)} desc {words(specs)}{SHOW} "[$PREFIX|$IPREFIX|$SUFFIX|$ISUFFIX]"\n'
    return out + '\n'.join([
        'x=; y=; compvalues -D x y' + SHOW + ' "$x" "$y"', 'x=; compvalues -C x' + SHOW + ' "$x"', 'a=(); b=(); c=(); compvalues -V a b c' + SHOW + ' $a / $b / $c',
        'x=no; compvalues -s x' + SHOW + ' "$x"', 'x=no; compvalues -S x' + SHOW + ' "$x"', 'compvalues -d x' + SHOW + ' $x',
        f'x=; y=; z=; compvalues -L {q(r.choice(names))} x y {r.choice(["", "z"])}' + SHOW + ' "$x" "$y" "$z"',
        'h=(); compvalues -v h' + SHOW + '; for k in ${(ok)h}; do say "$k=$h[$k]"; done'])

def describe(r):
    names = ['a', 'bb', 'ccc', '-a', '--long', '--longer-one', '+x', 'é', '日本', 'x\\:y', 'zebra', 'Alpha', '-b', 'word word', 'c^A'.replace('^A', '\x01')]
    abouts = ['first', 'second', 'a much longer description that goes on for quite a while and then some more', 'first', '日本語', '', 'x\\y']
    out, args = '', []
    if r.random() < .5: args.append('-g')
    for n in range(r.randint(1, 3)):
        items = r.sample(names, r.randint(1, 7))
        out += f's{n}=({words([i + (":" + r.choice(abouts) if r.random() < .8 else "") for i in items])})\n'
        args.append(f's{n}')
        if r.random() < .3:
            out += f'm{n}=({words(["m" + str(i) for i in range(r.randint(1, 8))])})\n'
            args.append(f'm{n}')
        args += r.choice([[], [], ['-J', 'grp'], ['-V', 'g2'], ['-Jx'], ['-Q', '-Vy'], ['-o', 'nosort']])
        args.append('--')
    if r.random() < .5: args.pop()
    # In fewer columns, zsh shows what was in its buffer before.
    out += f'COLUMNS={r.choice([80, 80, 40, 26, 30, 120])}; o=({r.choice(["", "-J def", "-X expl", "-M m:a=b"])})\n'
    # Not by default: where it hides a dash, zsh loses the description. This shell keeps it.
    hide = r.choice(["''", "''", "''", 'a' if HIDE else "''"])
    if r.random() < .3: out += f'compdescribe -i {hide} {r.choice([0, 20, 1000])} {words(args)}{SHOW}\n'
    else: out += f'compdescribe -I {hide} {r.choice([20, 40, 1000, 8])} {q(r.choice(["-- ", " -- ", "# "]))} o {words(args)}{SHOW}\n'
    return out + 'while compdescribe -g x a b c; do say "$x" ${(q)a} / ${(q)b} / ${(q)c}; done' + SHOW

HIDE = 'HIDE' in os.environ

def tags(r):
    names = ['files', 'dirs', 'users', 'hosts', 'all-files', 'local-dirs', 'x:y']
    out = f'comptags -i ctx {words(r.sample(names, r.randint(1, 6)))}{SHOW}\n'
    for _ in range(r.randint(1, 4)):
        t = r.random()
        if t < .4: out += f'comptry {r.choice(["", "", "-s"])} {words(some(r, names + ["nope", "files:lab"], 1, 4))}{SHOW}\n'
        else: out += f'comptry -m {words([" ".join(some(r, ["files", "dirs", "*", "*-*", "{files,dirs}", "f*:label", "users:my\\ users", "*files:-x", "hosts:a:b", "{a,b}*", "nope", "\\{x"], 1, 3)) for _ in range(r.randint(1, 2))])}{SHOW}\n'
    out += 'comptags -T' + SHOW + '; comptags -C x' + SHOW + ' $x\n'
    out += 'n() { a=(); comptags -S- a' + SHOW + ' $a; }; '
    return out + f'while comptags -N; do n; for t in files dirs users hosts; do comptags -R $t; say $t $?; while comptags -A $t x y; do say $x $y; done; done; comptags -A {r.choice(names)} x' + SHOW + '; done' + SHOW

def files(r):
    names = r.choice([[''], ['dir/'], ['', 'dir/', 'direct/'], ['./'], ['/usr/'], ['di[r]*/'], ['dir/', 'other/']])
    pre = r.choice(['', 'a', 'al', '.h', 'd', 'on', 'be', 'a*', 'a\\*b', 'A-b', 'x.y', 'sp\\ a', '[a', 'a1b'])
    pats = some(r, ['*', '*', '*.c', '*(-/)', '^*.o', '*.[ch]', '*.(a|b)', 'x*', '*<1-9>', '*~*.o', '*a', '*\\.b', '*.[a-c]'], 1, 3)
    match = r.choice(['', '', 'm:{a-z}={A-Z}', 'm:{[:lower:]}={[:upper:]}', 'r:|[._-]=* r:|=*', 'm:a=b', 'm:{a-zA-Z}={A-Za-z} r:|.=*', 'm:a=[^b]', 'm:?=?', 'm:[ab]=[xyz]', 'l:|=* r:|=*', 'm:ab=c', 'r:[a]||[b]=*', 'm:l=?', 'bad'])
    acc = r.choice([[], [], ['true'], ['false'], ['*'], ['*pha'], ['1', '2']])
    fake = r.choice([[], [], ['dir/:one\\ x two'], ['*:star'], [':here there'], ['dir\\:x'], ['./dir/:same']])
    t = r.random()
    out = f'PREFIX={q(pre)}; SUFFIX={q(r.choice(["", "", "x", "pha"]))}\n'
    if r.random() < .2: out += 'compstate[pattern_match]="*"\n'
    if t < .7:
        o = r.choice(['-p', '-p', '-p', '-p-', '-P'])
        out += f'a=({words(names)}); acc=({words(acc)}); fk=({words(fake)}); compfiles {o} a acc {q(r.choice(["", "", "one", "/"]))} {q(match)} {q(r.choice(["", "yes", ".."]))} fk {words(pats) if o != "-P" else ""}'
        return out + SHOW + '; say -l "[$^a]"'
    if t < .85:
        ns = some(r, ['dir/x/dir', 'dir', 'a/b', 'a/c', 'b/c', 'a', 'ab/c'], 0, 4)
        return out + f'a=({words(ns)}); compfiles -r a {q(r.choice(["a", "a/x", "b/", "dir/o", "q/"]))}' + SHOW + ' "$a"'
    ns = some(r, ['dir', '.', './dir/..', 'dir/..', 'nope', 'dir/../dir/.', 'alpha', 'dir/up', "sp ace"], 1, 4)
    return out + f'a=({words(ns)}); ig=(old); compfiles -i a ig {q(r.choice(["parent", "pwd", "parent pwd", "other"]))} {q(r.choice(["", "dir/", "./"]))}' + SHOW + ' "$ig"'

def quote(r):
    texts = ['=a b', "it's", 'a"b', 'x$y', '', '~u', 'é*', 'a\\b']
    return f'x={q(r.choice(texts))}; a=({words(some(r, texts, 0, 3))}); integer n=3; h=(a b); compquote {r.choice(["", "-p"])} x a {r.choice(["", "n", "h", "nope"])}' + SHOW + ' "$x" "$a" $n'

def errors(r):
    b = r.choice(['comparguments', 'compdescribe', 'compfiles', 'comptags', 'comptry', 'compvalues', 'compquote'])
    first = r.choice(["-i", "-D", "-x", "-", "", "a", "-O", "-C", "-p", "-r", "-g", "-I", "-V", "-L", "ii", "-n", "-T", "-p-", "-ix"])
    return f'{b} {words([first] + some(r, ["a", "b", "c"], 0, 7))}' + SHOW

KIND = dict(a=arguments, v=values, d=describe, t=tags, f=files, q=quote)

def make(n):
    r = random.Random(f'{SEED} {n}')
    return (errors if r.random() < .06 else KIND[r.choice(KINDS)])(r)

ONLY = os.environ.get('CASE')
numbers = [int(ONLY)] if ONLY else range(COUNT)
cases = {n: make(n) for n in numbers}
FILES = "mkdir w; cd w; : > alpha; : > alpine; : > beta; : > 'sp ace'; mkdir dir direct; : > dir/one; : > dir/two; : > .hid; ln -s .. dir/up\n"
SCRIPT = 'say() { print -r -- "$@" >> $OUT }\n'
SCRIPT += ''.join(f'case{n}() {{ local -a a b c d o s0 s1 s2 m0 m1 m2 acc fk ig; local -A h; local x y z k t\n{c}\n}}\n' for n, c in cases.items())
SCRIPT += 'fn() { local i; for i in ' + ' '.join(str(n) for n in numbers) + '; do say "== $i"; case$i 2>> $OUT; done }\n'

def split(s):
    out = {}
    for part in s.split('== ')[1:]:
        n, _, rest = part.partition('\n')
        out[n] = rest
    return out

def ours():
    d = tempfile.mkdtemp()
    Path(d + '/s').write_text(f'PATH={q(os.environ["PATH"])}; LANG=C.UTF-8; COLUMNS=80; HOME={d}; OUT={d}/out\ncd {d}\n{FILES}{SCRIPT}')
    Path(d + '/c').write_text(f'c{"cmd "}|\n')
    p = subprocess.run([TABCHECK, d + '/s', d + '/c'], capture_output=True, text=True, timeout=300, errors='replace')
    if p.returncode or p.stderr: print('ours:', p.returncode, p.stderr[-2000:])
    return split(Path(d + '/out').read_text(errors='replace').replace(d, 'D')) if os.path.exists(d + '/out') else {}

def theirs():
    d = tempfile.mkdtemp()
    Path(d + '/s').write_text(f'OUT={d}/out; cd {d}\n{FILES}{SCRIPT}zle -C w complete-word fn\ngo() {{ BUFFER="cmd "; CURSOR=4; zle w; BUFFER=; : > {d}/done }}\nzle -N go; bindkey "^X" go; : > {d}/ready\n')
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(d)
        os.execve(ZSH, ['zsh', '-f', '-i'], {'TERM': 'xterm', 'HOME': d, 'LANG': 'C.UTF-8', 'PATH': os.environ['PATH'], 'COLUMNS': '80'})
    def wait(name, seconds):
        end = time.time() + seconds
        while time.time() < end and not os.path.exists(d + name):
            if select.select([fd], [], [], .05)[0]:
                try: os.read(fd, 65536)
                except OSError: return
    wait('/none', .4)
    os.write(fd, f'source {d}/s\n'.encode())
    wait('/ready', 20)
    wait('/none', .2)
    os.write(fd, b'\x18')
    wait('/done', 120)
    if not os.path.exists(d + '/done'): print('zsh did not finish')
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    return split(Path(d + '/out').read_text(errors='replace').replace(d, 'D')) if os.path.exists(d + '/out') else {}

a, b = ours(), theirs()
bad = missing = 0
for n, c in cases.items():
    x, y = a.get(str(n)), b.get(str(n))
    if ONLY: print(c, '\n--- zsh\n', y, '\n--- ours\n', x, sep='')
    if y is None: missing += 1; continue
    if x != y:
        bad += 1
        if bad <= int(os.environ.get('SHOW', '3')) and not ONLY: print(f'---- case {n}\n{c}\n---- zsh\n{y}---- ours\n{x}')
print(f'{len(cases)} calls, {bad} differ, {missing} not reached by zsh')
sys.exit(bad > 0)
