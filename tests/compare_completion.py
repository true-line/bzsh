#!/usr/bin/env python3
"""Compares `complete` with a real zsh on random completions.

    tests/compare_completion.py ZSH COMPCHECK [COUNT] [SEED] [KIND]

ZSH must be built with tests/zsh-completion-dump.patch, which writes down what zsh found out about
the word at the cursor, and corrects the mistakes that join.blood describes. COMPCHECK is the built
tools/compcheck. KIND is plain, odd, brace, param, simple, folded or words. SHOW=N shows N differences, and
CASE a single completion: (LINE, CURSOR, [OPTIONS], [[COMMAND, ...], ...], {ARRAY: [...]}).

About 1 in 1,000 differ because of zsh: `insert=all` when only the match for all others is there, a
word that ends in an unfinished $'', and braces that `-U` replaces.
"""
from concurrent.futures import ProcessPoolExecutor
import ast, os, pty, random, select, subprocess, sys, tempfile, time
from pathlib import Path

RUN = r'''
unsetopt beep; PS1=; LISTMAX=100000; ORFRESH=1
typeset -ga oa ob dd ops cs
zle -C w complete-word fn
show() { print -rn -- "$1=" >&9; print -rn -- "${2//[^[:print:]]/?}" >&9; print -u9 }
wrap() { local n=$1 s= x; shift; for x; do s+="<$x>"; done; show $n "$s" }
fn() {
  local op st= k
  show context "$compstate[context]"
  for op in "$ops[@]"; do eval "$op"; st+="$?,"; done 2>>$CERR
  show status "$st"
  show PREFIX "$PREFIX"; show SUFFIX "$SUFFIX"; show IPREFIX "$IPREFIX"; show ISUFFIX "$ISUFFIX"
  show QIPREFIX "$QIPREFIX"; show QISUFFIX "$QISUFFIX"; show CURRENT "$CURRENT"
  wrap words "$words[@]"
  for k in nmatches unambiguous unambiguous_cursor unambiguous_positions insert_positions exact_string ignored all_quotes insert list; do
    show $k "${compstate[$k]-!}"
  done
  for k in $outs; do wrap $k "${(@P)k}"; done
  return 0
}
drive() {
  local _n _r _f
  exec 9>$COUT
  for _f in $CASES; do
    ORLOG=
    ops=() outs=() oa=() ob=() dd=()
    source $_f
    zle w; _r=$?
    show BUFFER "$BUFFER"; show cursor $CURSOR; show failed $_r; show suffix "$ORLOG"
    print -u9 -- $'\x01'
    eval "$undo"
  done
  exec 9>&-
  print -n DONE >$COUT.done
  BUFFER=
}
zle -N drive; bindkey '^X' drive
print READY
'''

def q(s):
    return "$'" + ''.join(c if c.isalnum() and ord(c) < 128 else ''.join('\\x%02x' % b for b in c.encode()) for c in s) + "'"

def hx(s):
    return '!' if s is None else '=' + meta(s).hex()

def meta(s):
    out = bytearray()
    for b in s.encode():
        if b == 0 or 0x83 <= b <= 0xa2:
            out += bytes([0x83, b ^ 32])
        else:
            out.append(b)
    return bytes(out)

OPTS = {'completeinword': .5, 'alwaystoend': .1, 'automenu': .8, 'listambiguous': .8, 'recexact': .1, 'menucomplete': .1,
        'globcomplete': .1, 'autoremoveslash': .8, 'autoparamslash': .8, 'autoparamkeys': .8, 'extendedglob': .3,
        'numericglobsort': .2, 'rcquotes': .1, 'autolist': .8, 'bashautolist': .1, 'listbeep': .8}
SPECS = ['m:{a-z}={A-Z}', 'm:{a-zA-Z}={A-Za-z}', 'r:|.=*', 'r:|[._-]=* r:|=*', 'l:|=* r:|=*', 'm:{a-z-}={A-Z_}', 'M:|=a',
         'B:[nN][oO]=', 'L:|[nN][oO]=', 'r:|[-_./]=** r:|=*', 'r:[^A-Z]||[A-Z]=* r:|=*', 'm:a=b', 'm:ab=c', 'M:_=', 'M:[-_]=',
         'l:|foo=', 'b:=-', 'e:=x', 'r:[a]||[.]=*', 'l:.|=*', 'l:[-]||[a]=*', 'R:x|=*', 'L:|a=*', 'm:_=-', 'l:|=*', 'r:|=*', 'E:x=', 'b:a=']

def word(r, a='abfo'):
    return ''.join(r.choice(a) for _ in range(r.randint(0, 4)))

def simple(r):
    """Small cases for one kind of specification, to find out why something differs."""
    keep = [s for s in SPECS if s[0] in 'MLRBE']
    cs = list({''.join(r.choice('abf') for _ in range(r.randint(1, 4))) for _ in range(r.randint(1, 3))})
    w = ''.join(r.choice('abf') for _ in range(r.randint(0, 3)))
    a = ['compadd', '-M', r.choice(['L:|a=*', 'L:a|=*', 'R:a|=*', 'R:|a=*', 'M:|=a', 'M:a=', 'B:a=', 'E:a=', 'M:a=b', 'l:|a=*', 'b:a=', 'm:a='] + keep), '--'] + cs
    opts = dict.fromkeys(OPTS, False); opts['completeinword'] = True
    return dict(line='ls ' + w, cursor=3 + r.randint(0, len(w)), opts=opts, ops=[a], arrays={}, outs=[])

def folded(r):
    """Matching without regard to case, with the cursor inside the word."""
    w = ''.join(r.choice('abf') for _ in range(r.randint(1, 3)))
    cur = r.randint(0, len(w))
    def one():
        s = w[:cur] + ''.join(r.choice('abf') for _ in range(r.randint(0, 3))) + w[cur:]
        return ''.join(r.choice((c, c.upper())) for c in s) + ''.join(r.choice('abf') for _ in range(r.choice((0, 0, 1))))
    opts = dict.fromkeys(OPTS, False); opts['completeinword'] = True
    a = ['compadd', '-M', r.choice(['m:{a-zA-Z}={A-Za-z}', 'm:{a-z}={A-Z}', 'm:{a-z}={A-Z} r:|[._-]=* r:|=*']), '--'] + sorted({one() for _ in range(r.randint(1, 4))})
    return dict(line='ls ' + w, cursor=3 + cur, opts=opts, ops=[a], arrays={}, outs=[])

BITS = ['ls', 'x', 'foo', 'a', 'a=', 'b+=', 'a=b', 'arr=(', '(', ')', '((', '))', '[[', ']]', '[', ']', '{', '}', '{a,', ',b}', ',', '$', '${', '$(', '$((', '`', '"',
        "'", "$'", '\\', '\\\n', '\n', ';', ';;', '&&', '||', '|', '&', '|&', '&!', '>', '>>', '2>', '<', '<<<', '>&', '<(', '=(', '=', '~', '#', '*', '?', '^', '!', '-', '1',
        'if', 'then', 'fi', 'for', 'in', 'do', 'done', 'while', 'case', 'esac', 'repeat', 'time', 'typeset', 'export', 'function', '()', '{fd}>', '${(k)', '$x', '$a[', '${a}', 'a[', '$?', '\u00e9', '\u65e5', ' # c', '\\!', "''", '<1-2>', ':', '%', '@', '/']
COMMON = ['ls ', 'ls -l fo', 'a=fo', 'typeset a=b c=d', 'a=(x y ', 'for i in a b; do ls ', 'if [[ -f a && b', 'ls > a b', 'ls 2>a >', 'echo $(ls a b', 'echo "a $(ls b', 'echo `ls a', 'echo "a b', "echo 'a b", "echo $'a\\nb",
          'ls $((a+b', '((a[1', 'ls x{a,b', 'ls {a,b}c', 'ls ${a', 'ls "${a', 'ls $a[b', 'a[b]=c', 'case a in b) ls ', 'repeat 3 ls ', 'while ls; do x', 'x | y a', 'x && y a', 'ls <(cat a', "ls 'a''b'c", 'ls a\\ b', 'ls "a"b', 'ls ~a', 'ls =a', 'ls {fd}>a', 'x "$a']

def words(r):
    """Any line, to find the word at the cursor."""
    s = r.choice(COMMON) if r.random() < .6 else ''
    for _ in range(r.choice([0, 1, 1, 2, 3, 5, 8]) if s else r.randint(1, 8)): s += r.choice(BITS) + r.choice(['', '', ' '])
    s = s.lstrip('\n') or 'x'
    opts = {o: r.random() < p for o, p in dict(completeinword=.5, rcquotes=.15, ignorebraces=.05, interactivecomments=.5, equals=.9, extendedglob=.3, automenu=.5).items()}
    return dict(line=s, cursor=r.choice([len(s), r.randint(0, len(s))]), opts=opts, ops=[], arrays={}, outs=[])

def cand(r, kind):
    parts = [word(r) for _ in range(r.randint(1, 3))]
    s = r.choice(['', '', '.', '-', '_', '/']).join(parts)
    if kind == 'odd' and r.random() < .5:
        s = list(s); s.insert(r.randint(0, len(s)), r.choice([' ', "'", '"', '\\', '$', '~', 'é', '日', '*', '[', '{', ',', 'A', 'B', 'F', '=', '!'])); s = ''.join(s)
    if kind == 'brace' and r.random() < .3: i = r.randint(0, len(s)); s = s[:i] + ',' + s[i:]
    if r.random() < .25: s = ''.join(c.upper() if r.random() < .4 else c for c in s)
    return s

def case(r, kind):
    if kind == 'simple': return simple(r)
    if kind == 'folded': return folded(r)
    if kind == 'words': return words(r)
    cs = [cand(r, kind) for _ in range(r.randint(1, 6))]
    if r.random() < .3:
        p = word(r) or 'a'
        cs = [p + c for c in cs]
    base = r.choice(cs)
    w = base[:r.randint(0, len(base))]
    if r.random() < .4: w = ''.join(c for c in base if r.random() < .6)
    if r.random() < .3: w = w.swapcase() if r.random() < .5 else w.lower()
    opts = {o: r.random() < p for o, p in OPTS.items()}
    if kind == 'odd':
        qu = r.choice(['', '', "'", '"', "$'"])
        if not qu: w = ''.join('\\' + c if c in ' \'"\\$*[]{}~,=!' else c for c in w)
        w = qu + w + (qu[-1:] if r.random() < .4 else '')
    if kind == 'brace':
        i = r.randint(0, len(w))
        w = w[:i] + '{' + r.choice(['', word(r) + ',', 'x,y,']) + w[i:]
        if r.random() < .5:
            j = r.randint(i + 1, len(w)); w = w[:j] + r.choice(['}', ',b}']) + w[j:]
    if kind == 'param':
        w = r.choice(['', '', 'a', '"']) + r.choice(['$', '${', '${(k)', '${#', '${${']) + w.replace('/', '').replace('.', '')
    pre = r.choice(['ls ', 'ls ', 'ls x ', 'ls > ', 'a=', 'x a=', '', '[[ '])
    cur = r.randint(0, len(w)) if r.random() < .5 else len(w)
    line = pre + w + r.choice(['', '', ' y', ' '])
    ops = []
    if r.random() < .2:
        ops.append(['compset'] + r.choice([['-p', '1'], ['-P', '*.'], ['-P', '?'], ['-s', '1'], ['-S', '.*'], ['-P', '1', '*a'], ['-P', '-1', '*'],
                    ['-n', '2'], ['-N', 'ls'], ['-n', '1', '-1'], ['-S', '2', '*'], ['-p', '9'], ['-P', '-2', '*b'], ['-q'], ['-q'], ['-q']]))
    if r.random() < .15:
        ops.append(['set'] + r.choice([['insert', 'menu'], ['insert', 'all'], ['insert', '2'], ['insert', '1 '], ['insert', ''], ['to_end', 'always'], ['to_end', ''],
                    ['exact', 'accept'], ['pattern_match', '*'], ['insert', 'unambiguous'], ['insert', 'automenu'], ['list', ''], ['list', 'list force'], ['insert', 'menu:2'], ['insert', '-1']]))
    arrays, outs, all_ = {}, [], False
    for _ in range(r.choice([1, 1, 1, 2, 3])):
        a = ['compadd']
        mine = r.sample(cs, r.randint(1, len(cs)))
        def opt(p, *x):
            if r.random() < p: a.extend(x)
        for _ in range(r.choice([0, 0, 1, 1, 1, 2])): a += ['-M', ' '.join(r.sample(SPECS, r.choice([1, 1, 2])))]
        opt(.1, '-Q'); opt(.06, '-U'); opt(.15, '-f'); opt(.12, '-q'); opt(.05, '-C'); all_ |= '-C' in a; opt(.05, '-l'); opt(.05, '-n')
        opt(.12, '-P', r.choice(['pp', 'a', ''])); opt(.15, '-S', r.choice(['', 'ss', '/', ':', '=x']))
        opt(.12, '-p', r.choice(['dir/', 'a', 'fo', ''])); opt(.1, '-s', r.choice(['/x', 'b', '']))
        opt(.1, '-i', r.choice(['ii', 'a'])); opt(.07, '-I', r.choice(['jj', 'b'])); opt(.08, '-W', 'dir/')
        opt(.15, r.choice(['-J', '-V']), r.choice(['g1', 'g2'])); opt(.07, '-1'); opt(.07, '-2'); opt(.1, '-X', 'expl'); opt(.05, '-x', 'mesg')
        opt(.07, '-F', r.choice(['(*b)', '(*?o a*)', '(?*.a)'])); opt(.08, '-r', r.choice([' ', 'ab'])); opt(.03, '-R', 'rf')
        opt(.05, '-E', '2'); opt(.1, '-o', r.choice(['nosort', 'match', 'numeric', 'reverse', 'match,reverse']))
        if kind == 'param': opt(.8, '-e')
        if r.random() < .1: a += ['-d', 'disp']; arrays['disp'] = ['d%d' % (i % 3) for i in range(r.randint(1, 5))]
        if r.random() < .06: a += ['-O', 'oa']; outs.append('oa')
        if r.random() < .06: a += ['-A', 'ob']; outs.append('ob')
        if r.random() < .06: a += ['-D', 'dd']; outs.append('dd'); arrays['dd'] = ['x%d' % i for i in range(r.randint(0, 6))]
        if r.random() < .15:
            n = 'arr%d' % len(arrays); arrays[n] = mine; a += ['-a', '--', n]
        else: a += ['--'] + mine
        ops.append(a)
    # Here zsh also deletes what comes after the word.
    if all_: line = pre + w
    return dict(line=line, cursor=len(pre) + cur, opts=opts, ops=ops, arrays=arrays, outs=sorted(set(outs)))

def zsh_case(c):
    out = ['BUFFER=%s CURSOR=%d' % (q(c['line']), c['cursor'])]
    on = [o for o, v in c['opts'].items() if v]; off = [o for o, v in c['opts'].items() if not v]
    out.append('setopt ' + ' '.join(on)); out.append('unsetopt ' + ' '.join(off))
    for n, v in c['arrays'].items(): out.append('%s=(%s)' % (n, ' '.join(map(q, v))))
    ops = []
    for o in c['ops']:
        if o[0] == 'set': ops.append('compstate[%s]=%s' % (o[1], q(o[2])))
        else: ops.append(' '.join([o[0]] + [q(x) for x in o[1:]]))
    out.append('ops=(%s)' % ' '.join(q(o) for o in ops))
    out.append('outs=(%s)' % ' '.join(c['outs']))
    out.append('undo=%s' % q('unsetopt extendedglob rcquotes numericglobsort globcomplete recexact menucomplete bashautolist; unset ' + ' '.join(c['arrays'] or ['zz'])))
    return '\n'.join(out) + '\n'

def ours_case(c):
    out = []
    names = [('' if v else 'no') + o for o, v in c['opts'].items()]
    out.append(str(len(names))); out += [hx(n) for n in names]
    out.append(str(len(c['arrays'])))
    for n, v in c['arrays'].items(): out += [hx(n), str(len(v))] + [hx(x) for x in v]
    out.append(str(len(c['ops'])))
    for o in c['ops']: out += [str(len(o))] + [hx(x) for x in o]
    out.append('1')
    return out

FILES = ['dir/', 'dir/a/', 'dir/fo', 'a/', 'ab/', 'fo', 'b/']

def run_zsh(zsh, cases, d):
    """zsh crashes on some cases, so begin again after each of those."""
    ctx, out, crashes, k = [], [], [], 0
    while len(out) < len(cases):
        a, b = run_part(zsh, cases[len(out):], d + '/' + str(k)); k += 1
        b = blocks(b)
        n = len(cases) - len(out)
        ctx += a[:sum('context' in x for x in b)]; out += b
        if len(b) < n:
            crashes.append(cases[len(out)]); out.append({})
    return ctx, out, crashes

def run_part(zsh, cases, d):
    work = d + '/work'; os.makedirs(work)
    for f in FILES:
        if f.endswith('/'): os.makedirs(work + '/' + f, exist_ok=True)
        else: open(work + '/' + f, 'w').close()
    os.makedirs(d + '/c')
    for i, c in enumerate(cases): Path(d + '/c/%07d' % i).write_text(zsh_case(c))
    Path(d + '/run.zsh').write_text(RUN)
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(work)
        env = dict(PATH='/usr/bin:/bin', TERM='xterm', LC_ALL='C.UTF-8', HOME=d, CTXFILE=d + '/ctx', COUT=d + '/out', CERR=d + '/err')
        os.execve(zsh, [zsh, '-f', '-i'], env)
    os.write(fd, b'source %s/run.zsh; CASES=(%s/c/*)\n' % (d.encode(), d.encode()))
    seen = b''; end = time.time() + 60; sent = False
    while time.time() < end and not os.path.exists(d + '/out.done'):
        if select.select([fd], [], [], .05)[0]:
            try: seen += os.read(fd, 65536)
            except OSError: break
        if not sent and seen.count(b'READY') >= 1:
            time.sleep(.3); os.write(fd, b'\x18'); sent = True
    try: os.write(fd, b'\x03exit\n\x04')
    except OSError: pass  # zsh has already gone
    os.close(fd)
    os.kill(pid, 9); os.waitpid(pid, 0)
    return Path(d + '/ctx').read_bytes().split(b'\n')[:-1], Path(d + '/out').read_bytes()

def blocks(b):
    out = []
    for part in b.decode('utf8', 'replace').split('\x01\n')[:-1]:
        x = {}
        for l in part.split('\n'):
            k, s, v = l.partition('=')
            if s: x[k] = v
        out.append(x)
    return out

def compare(zsh, mine, cases):
    with tempfile.TemporaryDirectory() as d:
        ctx, theirs, crashes = run_zsh(zsh, cases, d)
        # zsh doesn't complete at all where it finds no word.
        used, lines, i = [], [str(len(FILES))] + [hx(f) for f in FILES], 0
        for c, t in zip(cases, theirs):
            if 'context' not in t: continue
            used.append((c, t)); lines += ours_case(c) + ctx[i].decode().split()[1:]; i += 1
        Path(d + '/in').write_text('\n'.join(lines) + '\n')
        p = subprocess.run([mine, d + '/in'], capture_output=True)
        if p.returncode: print('compcheck failed', p.returncode, p.stderr[-2000:].decode('utf8', 'replace'))
        ours = blocks(p.stdout)
    return [(c, t, ours[j] if j < len(ours) else {}) for j, (c, t) in enumerate(used)], crashes

FIELDS = 'task word offs wb we cursor line old_cursor old quote backtick pre post qiprefix qisuffix autoq place is_command redirecting redirect command name subscript in_array menu glob tab'.split()

def parse(ctx, in_word):
    """What was written about one word, by name."""
    w = ctx.split()[1:]
    if not w: return dict(found='no')
    def text(s): return None if s == '!' else ''.join(chr(b) if 32 < b < 127 else '\\x%02x' % b for b in bytes.fromhex(s[1:]))
    x = {k: text(v) if v[0] in '=!' else int(v) for k, v in zip(FIELDS, w)}
    rest = w[len(FIELDS):]
    def take(n): out = rest[:n]; del rest[:n]; return out
    for k in 'before', 'after':
        x[k] = [(text(a), int(b), int(c)) for a, b, c in (take(3) for _ in range(int(take(1)[0])))]
    x['at'] = int(take(1)[0])
    for k in 'words', 'redirections': x[k] = [text(v) for v in take(int(take(1)[0]))]
    # zsh's may lie outside the word.
    x['offs'] = min(max(x['offs'], 0), len(w[1]) // 2)
    if x['place'] != 4: del x['in_array']
    x['subscript'] = min(x['subscript'], 1)
    # These only count in some places.
    if not x['redirecting']: del x['redirect']
    if not (x['subscript'] or x['place'] in (4, 5)): del x['name']
    for k in 'menu', 'glob', 'tab': del x[k]
    # zsh also counts braces after the cursor.
    if not in_word and x['before']: del x['offs']
    return x

def compare_words(zsh, mine, cases):
    with tempfile.TemporaryDirectory() as d:
        ctx, theirs, crashes = run_zsh(zsh, cases, d)
        lines, i, want = [], 0, []
        for c, t in zip(cases, theirs):
            lines += ours_case(c)[:1 + len(c['opts'])] + [hx(c['line']), str(len(meta(c['line'][:c['cursor']])))]
            if 'context' in t: want.append(parse(ctx[i].decode(), c['opts']['completeinword'])); i += 1
            else: want.append(None if not t else dict(found='no'))
        Path(d + '/in').write_text('\n'.join(lines) + '\n')
        p = subprocess.run([mine, d + '/in', 'find'], capture_output=True)
        if p.returncode: print('compcheck failed', p.returncode, p.stderr[-2000:].decode('utf8', 'replace'))
        ours = p.stdout.decode().split('\n')
    def same(c):
        # History expansion comes first in zsh. With a backslash and newline, zsh is wrong about the cursor.
        return not ('!' in c['line'] or c['line'][0] == '^' or '\\\n' in c['line'])
    return [(c, t, parse(o, c['opts']['completeinword']) if o else {}) for c, t, o in zip(cases, want, ours) if t and same(c)], crashes

def main():
    zsh, mine = sys.argv[1:3]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    kinds = sys.argv[5].split(',') if len(sys.argv) > 5 else ['plain', 'odd', 'brace', 'param']
    r = random.Random(seed)
    cases = [case(r, kinds[i % len(kinds)]) for i in range(n)]
    if 'CASE' in os.environ:
        # LINE CURSOR OPTIONS OPERATIONS ARRAYS, as a tuple
        line, cursor, on, ops, arrays = ast.literal_eval(os.environ['CASE'])
        n = 1
        cases = [dict(line=line, cursor=cursor, opts={k: k in on for k in OPTS}, ops=ops, arrays=arrays, outs=[x[x.index(o) + 1] for x in ops for o in ('-A', '-D', '-O') if o in x])]
    size = max(1, (n + 31) // 32)
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        done = list(pool.map(compare_words if kinds == ['words'] else compare, *zip(*[(zsh, mine, cases[i:i + size]) for i in range(0, n, size)])))
    used = [x for a, _ in done for x in a]
    crashes = [x for _, b in done for x in b]
    bad, fields = 0, {}
    if kinds == ['folded']:
        def lost(c, x):
            it = iter(x.get('BUFFER', '').lower())
            return not all(ch in it for ch in c['line'])
        print('letters lost: zsh %d, ours %d' % (sum(lost(c, t) for c, t, _ in used), sum(lost(c, o or {}) for c, _, o in used)))
        for c, t, o in [x for x in used if lost(x[0], x[2] or {})][:3]: print('  ', c['line'], c['cursor'], c['ops'], t.get('BUFFER'), (o or {}).get('BUFFER'))
    for c, t, o in used:
        # zsh compares places in the word with places on the line for these.
        if '{' in c['line']: t.pop('insert_positions', 0)
        diff = [k for k in t if o.get(k) != t[k]] if o else ['missing']; t.setdefault('missing', '')
        if not diff: continue
        bad += 1
        for k in diff: fields[k] = fields.get(k, 0) + 1
        if bad <= int(os.environ.get('SHOW', '6')):
            print('case', repr(c['line']), c['cursor'], [k for k, v in c['opts'].items() if v])
            for x in c['ops']: print('   ', x)
            if c['arrays']: print('   ', c['arrays'])
            if 'word' in t and 'found' in (o or {}): diff = ['word', 'wb', 'we', 'place', 'words']
            if t.get('found') and o: print('  ours only:', [o.get(k) for k in ('word', 'wb', 'we', 'place', 'words')])
            for k in diff: print('  %s: zsh %r, ours %r' % (k, t[k], (o or {}).get(k)))
    for c in crashes[:int(os.environ.get('CRASHES', '0'))]: print('zsh crashed:', repr(c['line']), c['cursor'], c['ops'])
    print('%d cases, zsh crashed on %d, %d compared, %d differ' % (n, len(crashes), len(used), bad), dict(sorted(fields.items(), key=lambda x: -x[1])))

main()
