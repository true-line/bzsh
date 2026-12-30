#!/usr/bin/env python3
"""Compares the lists of matches that this shell shows with those of a real zsh, byte for byte, on random calls
of compadd.

    tests/compare_list.py ZSH TABCHECK [SEED] [COUNT] [COLUMNS]

TABCHECK is the built tools/tabcheck. $compstate[list_lines] is compared, too. With CASE=number, only that
one is run, and printed, and with CODE=script that script.

Left out: with only hidden matches that have a text to show, zsh counts lines for them that it doesn't print,
from memory that it never set. After `compadd -C -l`, it loses matches. These two it reports: zsh may cut the text of `-C` in
the middle of a character, and in an unsorted group it can hide both of two matches that look the same.

With COMPLIST=1, zsh/complist is loaded, with random colors. With ROWS=number too, that many lines are on the
screen, $LISTPROMPT is set, and KEYS are typed: a space for a page, and an l for a line. Left out: `^[` in
$ZLS_COLORS, which zsh reads as another character, and other than ASCII text with (#b). It also reports wrong line
numbers in zsh's $LISTPROMPT, after a match of several lines that (#b) colors.
"""
import fcntl, os, pty, random, re, select, struct, subprocess, sys, tempfile, termios, time
from pathlib import Path

ZSH, TABCHECK = sys.argv[1:3]
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else 1
COUNT = int(sys.argv[4]) if len(sys.argv) > 4 else 200
COLUMNS = int(sys.argv[5]) if len(sys.argv) > 5 else 80
ROWS = int(os.environ.get('ROWS', '400'))
COMPLIST = 'COMPLIST' in os.environ
PAGED = COMPLIST and 'ROWS' in os.environ
KEYS = os.environ.get('KEYS', ' l l') if PAGED else ''

def q(s):
    return "'" + s.replace("'", "'\\''") + "'"

WORDS = ['a', 'bb', 'ccc', 'alpha', 'alpine', 'beta', 'sp ace', '日本', 'é', 'a-much-longer-name', 'x\ny', 'tab\there', '-x', '--long-option', 'esc\x1b', 'e\u0301', 'zz', 'B1', 'B10', 'B9', '\x7f', 'ñandú', '\udcff']
FORMATS = ['first', 'matches: %n', '%Bbold%b plain', '%Sout %Uboth%u%s', '%F{red}red%f x', '%F{200}many%f', '%K{blue}%F{#ff0000}true%f%k', '%3Fnumber%f', '100%%', 'two\nlines', '%{\x1b[1m%}raw%2{x%}', 'end%', '日本語', '%d %1v', '', 'x' * 79, 'x' * 80, 'y' * 81, 'w' * 165, '%F{nope}n', '%F{red', '%300Fz']
SHOWN = ['one  -- the first', 'two  -- the second', 'thr  -- 日本語', '', 'x', 'longer line ' * 5, 'line\nbreak', '%B%n', 'very long ' * 20, 'q' * 80]

CODES = ['1', '31', '01;34', '7', '4;32', '38;5;200', '', '0', '\\e', '\\_x']
GROUPS = ['', '', '', '(one)', '(two)', '(t*)', '(-default-)', '(o|t)', '((one|two))']
TINTS = ['no', 'fi', 'di', 'ln', 'pi', 'or', 'mi', 'ex', 'tc', 'sp', 'ma', 'hi', 'du', 'ec', 'lc', 'rc', 'tw', 'zz', '*e', '*.x', '*ne', '=*', '=a*', '=(#b)(a)*(e)*', '=(#b)a(l(p)*)', '=(#b)(?)(?)*', '=[^a]*', '=(#i)B*', '=(#b)*(#e)(x|)', '=(#b)(one) #-- (the*)', '=(', 'ln=target']

def colors(r):
    out = []
    for _ in range(r.randint(0, 6)):
        t = r.choice(TINTS)
        if t == 'ln=target': out.append(t); continue
        k = r.randint(1, 4) if t[0] == '=' and '#b' in t else 1
        out.append(r.choice(GROUPS) + t + ''.join('=' + r.choice(CODES) for _ in range(k)))
    return ':'.join(out)

def make(n):
    r = random.Random(f'{SEED} {n}')
    out = 'local -a d; '
    if COMPLIST:
        c = random.Random(f'{SEED} {n} colors')
        out += 'typeset -g ZLS_COLORS=' + q(colors(c)) + '; ' if c.random() < .8 else 'unset ZLS_COLORS; '
        if PAGED: out += 'typeset -g LISTPROMPT=' + q(c.choice(['', '%Sat %p%s', '%l %m', '%L|%M|%P|', 'x' * 90, '%B%F{red}%l%f%b %n 100%%'])) + '; '
    if r.random() < .3: out += f'setopt list{r.choice(["packed", "rowsfirst", "types"])}; '
    if r.random() < .25: out += f'compstate[list]="list {r.choice(["packed", "rows", "packed rows", "rows packed"])}"; '
    for _ in range(r.choice([1, 1, 1, 2, 3, 4])):
        a = []
        if r.random() < .4: a += [r.choice(['-J', '-V']), r.choice(['one', 'two'])]
        if r.random() < .15: a += [r.choice(['-1', '-2'])]
        if r.random() < .4: a += [r.choice(['-X', '-X', '-x']), q(r.choice(FORMATS))]
        if r.random() < .1: a += ['-n']
        if r.random() < .1: a += ['-P', 'pre', '-S', 'suf']
        if r.random() < .15: a += ['-Q']
        if r.random() < .06: a += ['-C']
        k = r.choice([0, 1, 2, 5, 12, 30, 60])
        if r.random() < .2:
            a += ['-f']
            if r.random() < .5: a += ['-W', 'dir/']; names = ['one', 'two', 'up', 'none', 'pipe']
            else: names = ['alpha', 'dir', 'dir/', 'direct', 'exe', 'link', 'nope', 'sp ace', '.hid', 'pipe', 'broken']
            words = r.sample(names, min(k, len(names)))
        elif r.random() < .5: words = [r.choice(WORDS) for _ in range(min(k, 12))]
        else: words = [''.join(r.choice('abcdefgh') for _ in range(r.choice([1, 2, 3, 5, 8, r.randint(1, 30)]))) for _ in range(k)]
        if '-n' not in a and r.random() < .3:
            out += f'd=({" ".join(q(r.choice(SHOWN)) for _ in range(r.randint(0, len(words))))}); '
            a += ['-d', 'd'] + r.choice([[], [] if '-C' in a else ['-l']])
        out += f'compadd {" ".join(a)} -- {" ".join(q(w) for w in words)}; '
    # zsh counts bytes there, and the pattern characters.
    if COMPLIST and '(#b)' in out: out = re.sub('[^\0-\x7f]', 'u', out)
    return out

ONLY = os.environ.get('CASE')
numbers = [int(ONLY)] if ONLY else list(range(COUNT))
cases = [make(n) for n in numbers]
if 'CODE' in os.environ: ONLY, numbers, cases = '0', [0], [os.environ['CODE']]
FILES = ": > alpha; mkdir dir direct; : > dir/one; : > dir/two; ln -s .. dir/up; mkfifo pipe dir/pipe; : > exe; chmod +x exe; ln -s alpha link; ln -s nowhere broken; : > 'sp ace'; : > .hid\n"
SCRIPT = ''.join(f'case{i}() {{ emulate -L zsh; {c} }}\n' for i, c in enumerate(cases))
SCRIPT += 'integer turn=0\nfn() { case$turn; print -r -- $((turn++)) $compstate[list_lines] $compstate[nmatches] >> $OUT }\n'

LOAD = 'zmodload zsh/complist; alias -s x=y\n' if COMPLIST else ''

def ours():
    d = tempfile.mkdtemp()
    Path(d + '/s').write_bytes(f'cd {d}\n{FILES}{LOAD}OUT={d}/out\n{SCRIPT}'.encode(errors='surrogateescape'))
    Path(d + '/c').write_text('lcmd |\n' * len(cases))
    env = {'TERM': 'xterm', 'LANG': 'C.UTF-8', 'HOME': d, 'PATH': os.environ['PATH'], 'COLUMNS': str(COLUMNS), 'LINES': str(ROWS), 'LISTMAX': '100000', 'KEYS': KEYS}
    p = subprocess.run([TABCHECK, d + '/s', d + '/c', str(COLUMNS), str(ROWS)], capture_output=True, timeout=300, env=env)
    if p.returncode or p.stderr: print('ours:', p.returncode, p.stderr[-2000:].decode(errors='replace'))
    lists = [part.partition(b'\n') for part in p.stdout.split(b'\x1e')]
    return [(a.decode(), b) for a, _, b in lists], Path(d + '/out').read_text().split('\n')

def theirs():
    d = tempfile.mkdtemp()
    Path(d + '/s').write_bytes(f'cd {d}\n{FILES}{LOAD}OUT={d}/out\nPS1=; LISTMAX=100000; unsetopt beep promptsp promptcr\n{SCRIPT}zle -C w list-choices fn; bindkey "^X" w; : > {d}/ready\n'.encode(errors='surrogateescape'))
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(d)
        time.sleep(.2)
        os.execve(ZSH, ['zsh', '-f', '-i'], {'TERM': 'xterm', 'HOME': d, 'LANG': 'C.UTF-8', 'PATH': os.environ['PATH']})
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', ROWS, COLUMNS, 0, 0))
    def read(quiet, until=lambda: True):
        out, end = b'', time.time() + 30
        while time.time() < end:
            if select.select([fd], [], [], quiet)[0]:
                try: out += os.read(fd, 65536)
                except OSError: break
            elif until(): break
        return out
    read(.5)
    os.write(fd, f'source {d}/s\n'.encode())
    read(.2, lambda: os.path.exists(d + '/ready'))
    os.write(fd, b'cmd ')
    read(.2)
    lists = []
    count = lambda: Path(d + '/out').read_text().count('\n') if os.path.exists(d + '/out') else 0
    for i in range(len(cases)):
        os.write(fd, b'\x18')
        got = read(.03, lambda: count() > i)
        for k in KEYS + '\x07' if PAGED else '':
            os.write(fd, b'\r' if k == 'l' else k.encode())
            got += read(.03)
        if PAGED:
            os.write(fd, b'\x15cmd ')
            read(.03)
        lists.append(got)
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    return lists, Path(d + '/out').read_text().split('\n')

def cut(raw):
    """What zsh printed for the list itself, and how many lines it went back up."""
    # The terminal driver adds the carriage returns.
    raw = raw.replace(b'\r\n', b'\n')
    if COMPLIST: return cut_complist(raw)
    start = raw.rfind(b'\x1b[J')
    if start < 0: return '', b''
    raw = raw[start:]
    m = re.search(rb'((?:\x1b\[A)+|\x1b\[(\d+)A)[^\n]*$', raw)
    if not m: return '1', raw
    return m.group(2).decode() if m.group(2) else str(m.group(1).count(b'A')), raw[:m.start()]

def cut_complist(raw):
    """The same with zsh/complist, which clears the rest of the screen somewhere in between."""
    raw = raw.replace(b'\x1b[J', b'')
    # The editor goes to the next line first, and then the list comes.
    raw = re.sub(rb'^(?:\x1b\[[\d;]*m|\r)*\n', b'', raw)
    # After the last question the editor draws the line again, and otherwise it goes back up to it.
    m = re.search(rb'(?:\x1b\[A)+\x1b\[0m|\x1b\[(\d+)A\x1b\[0m|\x1b\[0m\x1b\[27m\x1b\[24m', raw)
    return '', raw[:m.start()] if m else raw

(a, x), (b, y) = ours(), theirs()
bad = 0
for i, c in enumerate(cases):
    got, want = a[i] if i < len(a) else ('none', b''), cut(b[i])
    if COMPLIST: got, want = [('', text.replace(b'\x1b[J', b'').rstrip(b'\n')) for _, text in (got, want)]
    n, m = (x[i] if i < len(x) else 'none'), (y[i] if i < len(y) else 'none')
    if m.split()[1:2] == ['0']: want = '', b''
    if ONLY: print(c, '\n--- zsh', want[0], m, '\n', b[i], '\n--- ours', got[0], n, '\n', got[1], sep='')
    if got[1] != want[1] or n != m or (got[0] or '0') != (want[0] or '0'):
        bad += 1
        if bad <= int(os.environ.get('SHOW', '3')) and not ONLY:
            print(f'---- case {numbers[i]}\n{c}\n---- zsh, {want[0]} lines, {m}\n{want[1]}\n---- ours, {got[0]} lines, {n}\n{got[1]}')
print(f'{len(cases)} lists, {bad} differ')
sys.exit(bad > 0)
