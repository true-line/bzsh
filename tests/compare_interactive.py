#!/usr/bin/env python3
"""Types the same keys into two shells on terminals, and compares what the screens show.

usage: compare_interactive.py BZSH ZSH [NAME...]

ZSH is a zsh 5.9 built with zle. Needs `pyte`, a terminal emulator. After each step both screens must
show the same text with the cursor in the same place, and at the end both shells must have the same
exit status. A step is keys to type, or a new `(rows, columns)` for the window."""
import fcntl, os, pty, re, select, shutil, struct, sys, tempfile, termios, time
from concurrent.futures import ThreadPoolExecutor
import pyte

UP, DOWN, LEFT = b"\x1b[A", b"\x1b[B", b"\x1b[D"
C, D, L, Z = b"\x03", b"\x04", b"\x0c", b"\x1a"
WAIT = [b""] * 4
LONG = b"echo " + b"abcdefghi " * 9

FPATH = ""
EVENTS = "".join(f"print -s {e!r}\n" for e in ["echo one", "echo two", "ls one two", "echo one", "Echo One", "echo three one", "cat x", "echo two one; ls", "true"]) + "unsetopt flowcontrol\n"
WIDGETS = r"""
show() { zle -M "[$BUFFER|$LBUFFER|$RBUFFER|$CURSOR|$MARK|$WIDGET|$LASTWIDGET|$KEYS|$KEYMAP|${NUMERIC-none}|$HISTNO|$CONTEXT|$PREBUFFER|$CUTBUFFER|$REGION_ACTIVE|$ZLE_STATE|$#]" }
zle -N show; bindkey '^Xs' show
w() { zle -N $1; bindkey $2 $1 }
"""
FILES = "touch 'one file' two1 two2; mkdir dir; touch dir/a dir/b\n"
COMPINIT = "autoload -Uz compinit; compinit -u -D\n"

# Name: (steps, .zshrc, more settings)
CASES = {
    "one command": ([b"echo hi\r", b"\r", b"false\r", b"echo $?\r", D], ""),
    "history": ([b"echo one\r", b"echo two\r", UP, UP, DOWN, DOWN, DOWN, UP + b"X", UP, DOWN, b"\r", UP + UP], ""),
    "edits in history go away": ([b"echo one\r", UP + b"X", DOWN, b"echo 2\r", UP, UP], ""),
    "history ends": ([UP, b"echo a\r", UP, UP, UP, b"\x1b<", b"\x1b>"], ""),
    "history without duplicates": ([b"echo a\r", b"echo b\r", b"echo b\r", b"echo b", UP, UP], "setopt histignoredups"),
    "several lines": ([b"for i in 1 2; do\r", b"echo $i\r", b"done\r", UP, UP, b"\r"], ""),
    "continuation prompts": ([b"echo 'a\r", b"b'\r", b"if true\r", b"then\r", b"(echo x |\r", b"cat)\r", b"fi\r", b"cat <<E\r", b"x\r", b"E\r"], ""),
    "backslash": ([b"echo a \\\r", b"b\r", UP], ""),
    "interrupt": ([b"abc", C, b"echo $?\r", b"echo 'a\r", b"b", C, UP, C], ""),
    "interrupt a command": ([b"sleep 20\r", C, b"echo $?\r"], ""),
    "syntax errors": ([b"echo )\r", b"echo $?\r", b"fi\r", b"echo a; done\r", UP], ""),
    "unknown command": ([b"nosuchthing\r", b"echo $?\r"], ""),
    "exit": ([b"exit 3\r"], ""),
    "exit status at the end": ([b"false\r", D], ""),
    "end of file elsewhere": ([b"ab", LEFT, D, b"\x02" + D, D], ""),
    "ignoreeof": ([D, D, b"echo a\r"] + [D] * 11, "setopt ignoreeof"),
    "no newline": ([b"printf abc\r", b"echo $?\r", b"printf 'a\\nb'\r"], ""),
    "no mark": ([b"printf abc\r", b"printf %80s x\r"], "unsetopt promptsp"),
    "own mark": ([b"printf abc\r"], "PROMPT_EOL_MARK='<%F{red}no%f>'"),
    "wrapping": ([LONG, b"\x01", b"\x05", b"\r", UP, b"\x17" * 4], ""),
    "clear": ([b"echo a\r", b"echo b", L, b"c\r", L], ""),
    "resize": ([LONG, (24, 60), b"x", (24, 100), b"\r", b"echo $COLUMNS $LINES\r"], ""),
    "small window": ([(5, 30), b"for i in 1; do\r", b"echo a b c d e f g h i j k l m n o p q\r", b"done\r", UP, b"\x01"], ""),
    "right prompt": ([b"echo hi\r", b"x" * 60, b"\x15", b"a\r"], "RPS1='[right]'"),
    "right prompt goes": ([b"echo hi\r", b"echo ho\r"], "RPROMPT='%F{blue}r%f'; setopt transientrprompt"),
    "second right prompt": ([b"echo 'a\r", b"b'\r"], "RPS2='<%^'"),
    "prompt with colors": ([b"cd /\r", b"false\r", b"echo a\r"], "PS1='%F{green}%~%f %B%(?.ok.%?)%b %% '"),
    "prompt on two lines": ([b"echo a\r", b"bcd", L, b"\r", UP], "PS1=$'%~\\n> '"),
    "prompt with commands": ([b"x=2\r", b"x=3\r"], "setopt promptsubst; x=1; PS1='$x$(echo y) '"),
    "event numbers": ([b"echo a\r", b"echo b\r", b"\r"], "PS1='%! '"),
    "precmd and preexec": ([b"echo   a\r", b"\r", b"echo b; echo c\r"], "precmd() { echo pre $? }; preexec() { print -rl - \"$@\" }"),
    "hook lists": ([b"echo a\r"], "f() { echo f }; g() { echo g }; precmd_functions=(f g); preexec_functions=(g)"),
    "history references": ([b"echo a b\r", b"echo !$\r", b"!!:s/b/c\r", b"echo !nosuch\r", UP], ""),
    "histverify": ([b"echo a b\r", b"echo !$\r", b"X\r"], "setopt histverify"),
    "ignored commands": ([b"echo a\r", b" echo b\r", UP, DOWN, b"echo c\r", UP, UP], "setopt histignorespace"),
    "input for a command": ([b"cat\r", b"line\r", b"mo\x7fre\r", D, b"echo a\r"], ""),
    "settings for a command": ([b"stty -a | grep -o ' -*icanon\\| -*echo\\b\\|-*icrnl\\|susp = [^;]*'\r"], ""),
    "typed ahead": ([b"sleep 1\recho b\r", b"", b"", b"", b""], ""),
    "read": ([b"read x\r", b"some words\r", b"echo $x\r"], ""),
    "without zle": ([b"unsetopt zle\r", b"echo a\r", b"echo 'b\r", b"c'\r", C, b"setopt zle\r", b"echo ab\x02X\r"], ""),
    "exit after jobs and an empty line": ([b"sleep 9 &\r", b"jobs\r", b"\r", b"exit\r"], ""),
    "without zle, jobs end": ([b"unsetopt zle\r", b"sleep 1 &\r", *WAIT, b"echo a\r"], ""),
    "without zle, traps": ([b"unsetopt zle\r", b"trap 'echo usr' USR1; (sleep 1; kill -USR1 $$) &!\r", *WAIT, b"echo a\r", b"ab", C, b"echo b\r"], ""),
    "list": ([b"ls \t", b"\t", b"t", b"\t", b"\t", b"\r", b"echo a\r"], FILES),
    "list stays while typing": ([b"ls \t", b"abc", b"\x17", b"x" * 90, b"\r"], FILES),
    "list goes": ([b"ls \t", C, b"ls \t", b"\x15", b"ls \t", b"\x1b[A", b"echo b\r"], FILES),
    "list and menu": ([b"ls \t\t\t\t\t", b" \r", b"echo a\r"], FILES),
    "list in a small window": ([(6, 30), b"ls \t", b"\t", b"x\r", b"echo a\r"], "touch a{1..20}\n"),
    "long list": ([(8, 40), b"ls \t", b"n", b"\x15ls \t", b"y", b"\x15ls \t", b"\t", b"\x15ls \t", C, b"\x15ls \t", b"Q", b"\t", b"\r"], "touch a{1..99}\n"),
    "listmax": ([b"ls \t", b"y", b"\r"], "touch a{1..9}; LISTMAX=5\n"),
    "list without last prompt": ([b"ls \t", b"\t", b"x\r"], FILES + "unsetopt alwayslastprompt\n"),
    "list choices": ([b"ls t\x04", b"\x04", b"\x15ls t", b"\x1b\x04", b"\r"], FILES),
    "list below long text": ([b"echo " + b"abc " * 30 + b"\t", LEFT * 80, b"yy", b"\x05\t", b"\r"], FILES),
    "list on a prompt with two lines": ([b"ls \t", b"\t", b"\x15", b"\r"], FILES + "PS1=$'%~\\n> '; RPS1=right\n"),
    "list and resize": ([b"ls \t", (24, 50), b"\t", b"x\r"], FILES),
    "list and clear": ([b"ls \t", L, b"\t", b"\r"], FILES),
    "packed list": ([b"ls \t", b"\r"], "touch a{1..20} " + "b" * 40 + "; setopt listpacked\n"),
    "list with rows first": ([b"ls \t", b"\r"], "touch a{1..40}; setopt listrowsfirst\n"),
    "list of an expansion": ([b"echo *\x18g", b"x", b"\x18g", b"\r"], FILES),
    "names of widgets": ([b"ab\x1bxback\t", b"\t", b"w", b"\t", b"ard-c\t", b"\r", b"\r"], ""),
    "names below the status": ([b"ab\x18l", b"c", b"\x18l", b"\x18c", b"\r"], "l() { zle -R status one two three; read -k -t 1 }; zle -N l; bindkey '^Xl' l; c() { zle -R -c }; zle -N c; bindkey '^Xc' c\n"),
    "bound wide characters": (["ホ".encode(), b"\x15u\r", "ホ".encode(), b"\x15s\r", "aホb".encode()], "bindkey -s ホ bar; u() { bindkey -r ホ }; s() { bindkey ホ self-insert }"),
    "paste": ([b"\x1b[200~echo a\necho b\n\x1b[201~", b"\r"], ""),
    "wide characters": (["echo é中文".encode(), LEFT, b"x", b"\r", "echo e\u0301x".encode(), LEFT + LEFT], ""),
    "control characters": ([b"echo \x16\x01\x16\x1b[", LEFT, LEFT, b"\r"], ""),
    "tab": ([b"\techo", b"\r"], ""),
    "bindkey in zshrc": ([b"echo ab", b"\x07", b"Q\r", b"bindkey '^G'\r"], "bindkey '^G' beginning-of-line"),
    "bindkey": ([b"bindkey -s '^G' 'echo hi^M'\r", b"\x07", b"bindkey '^G'\r", b"bindkey -M nope\r", b"echo $?\r"], ""),
    "vi keys": ([b"echo hello world\x1b", b"b", b"cwthere\x1b", b"0", b"x", b"u", b"\r", b"\x1bk", b"k", b"j", b"j"], "bindkey -v"),
    "vi keys from EDITOR": ([b"echo ab\x1b", b"h", b"rX\r"], "", {"EDITOR": "vim"}),
    "kill and yank": ([b"echo one two\x17", b"\x17", b"\x19\x19", b"\x1f", b"\r"], ""),
    "function": ([b"f() {\r", b"echo in f $1\r", b"}\r", b"f x\r", b"return 4\r"], ""),
    "messages": ([b"cd /nosuch\r", b"echo $(\r", b"echo a)\r", b"typeset -i x=1+\r"], ""),
    "errors in zshrc": ([b"echo $?\r"], "echo start\nnosuch\nfalse"),
    "aliases": ([b"alias foo='echo bar'\r", b"foo x\r"], ""),
    "single line": ([LONG, b"\x01", b"\x05", b"\r"], "setopt singlelinezle"),
    "dumb terminal": ([b"echo a\r", UP, b"\r"], "", {"TERM": "dumb"}),
    "complete a file": ([b"echo on\t", b"\r", b"echo d\t", b"\t", b"x\r", b"echo tw\t", b"\x7f\r"], FILES),
    "complete a command": ([b"whenc\t", b"-w cd\r", b"nosuchcom\t", C, b"ec\t"], FILES),
    "cycle through files": ([b"echo tw\t", b"\t", b"\t", b"\t", b"\r"], FILES + "setopt menucomplete noautolist"),
    "complete with functions": ([b"echo on\t", b"\r", b"cd di\t", b"/\t", b"\r", b"echo $HOM\t", b"\r"], FILES + COMPINIT),
    "complete options": ([b"unseto\t", b"extendedgl\t", b"\r", b"kill -TER\t", C, b"ls /et\t", b"\r"], FILES + COMPINIT),
    "cycle with functions": ([b"echo tw\t", b"\t", b"\t", b" x\r", b"echo dir/\t", b"\t", b"\r"], FILES + COMPINIT + "setopt menucomplete noautolist"),
    "complete in the middle": ([b"echo onend", LEFT * 3, b"\t", b"\r", b"echo on;", LEFT, b"\t", b"\r"], FILES + COMPINIT),
    "complete a later line": ([b"echo 'a\r", b"b'; echo on\t", b"\r"], FILES + COMPINIT),
    "expand with a key": ([b"echo tw*\t", b"\r", b"echo $((1+2))\t", b"\r", b"x=val; echo a\r", b"echo $x\t", b"\r", b"echo !!\t"], FILES),
    "trap taken away": ([b"trap 'echo no' INT QUIT\r", b"trap - INT QUIT\r", b"abc", C, b"echo $?\r", b"sleep 9\r", C], ""),
    "trap in a function": ([b"f\r", b"abc", C, b"echo $?\r"], "f() { setopt localoptions localtraps; TRAPINT() { return 1 } }"),
    "search": ([b"\x12", b"on", b"\x12", b"\x12", b"\x12", b"\x7f", b"\x7f\x7f", b"\x13", b"zz", b"\x07", b"\x12tw", b"\x1b[D", b"\r"], EVENTS),
    "search again": ([b"\x12one\r", b"\x12\x12", b"\x12", b"\x13", b"\x13", b"\x05\r", b"\x12^echo", b"\x12", b"\x12", C, b"\x12TWO", b"\x7f\x7f\x7ftwo", b"\x17", b"\r"], EVENTS),
    "search with an accent": (["\x12é".encode(), b"\x12", b"\x7f", "ü".encode(), b"\r"], "print -s 'echo é1é'; print -s 'echo éü'; print -s plain"),
    "pattern search": ([b"\x12e*o", b" ?w", b"\x12", b"\x12", b"\x7f\x7f\x7f[", b"o]", b"\x13", b"\x07", b"\x12^e*1", b"\x12", b"\r"], EVENTS + "bindkey '^R' history-incremental-pattern-search-backward; bindkey '^S' history-incremental-pattern-search-forward"),
    "search by first word": ([b"ec\x1bp", b"\x1bp", b"\x1bp", b"\x1bn", b"\x1bn\x1bn", C, b"echo t\x1bp", b"\x1bp", b"\x1b3\x1bp", b"\r"], EVENTS),
    "search to the cursor": ([b"echo t\x07", b"\x07", b"\x07", b"\x0f", b"\x0f", b"\x0f", b"\x1b-1\x07", C], EVENTS + "bindkey '^G' history-beginning-search-backward; bindkey '^O' history-beginning-search-forward"),
    "arrow keys of the system": ([b"echo\x1bOA", b"\x1bOA", b"\x1bOA", b"\x1bOB", b"\x1bOB", b"\x1bOB\x1bOB", b"\x15\x1bOA", b"\x1bOA", b"\r"], EVENTS + "bindkey '^[OA' up-line-or-search; bindkey '^[OB' down-line-or-search"),
    "search without duplicates": ([b"\x12one", b"\x12", b"\x12", b"\x12", C, b"echo\x1bp", b"\x1bp", b"\x1bp"], EVENTS + "setopt histfindnodups"),
    "vi search": ([b"\x1b/one\r", b"n", b"n", b"N", b"/^echo t\r", b"n", b"?\r", b"/zz\x7f\x7f\x7f", b"/a b\x17\x17\r", b"3G", b"G", b"\r"], EVENTS + "bindkey -v"),
    "infer the next event": ([b"echo one\x18\x0e", C, b"echo one\x18a", b"\r", b"\x1b[A\x1b[A\x0f", b"\r"], EVENTS + "bindkey '^Xa' accept-and-infer-next-history"),
    "last word": ([b"cat \x1b.", b"\x1b.", b"\x1b.", b"\x1b.\x1b.\x1b.", b" \x1b2\x1b.", b"\r", b"echo a 'b c' \x1b.\r", b"\x1b.\x1b_"], EVENTS),
    "last word of a list": ([b"echo x;\r", b"echo \x1b.", b"\x1b-1\x1b.", b"\x1b0\x1b."], EVENTS),
    "hold a line": ([b"echo hold it\x02\x1bq", b"echo now\r", b"\r", b"echo again\x1ba", b"\r", b"a\x1bq\x1bqb\x1bg", b"\r"], EVENTS),
    "hold several lines": ([b"if true\r", b"then x\x02\x1bq", b"fi\r", b"\r", C, b"echo 'a\r", b"b'\x18p", b"\r", b"echo 'c\r", b"d'\x18i", b"e'\r", b"\r", b"\x1b[A"], EVENTS + "bindkey '^Xp' push-line-or-edit; bindkey '^Xi' push-input"),
    "widget parameters": ([b"echo a b\x18s", b"\x02\x02\x18s", b"\x1b5\x18s", b"\x17\x18s", b"\x00\x05\x18s", b"\r", b"echo 'x\r", b"y\x18s", b"'\r", b"\x1b[A\x18s"], WIDGETS),
    "widgets that change the line": ([b"one two\x02\x18a", b"\x18b", b"\x18c", b"\x18d", b"\x18e", b"\x1f", b"\x1f", b"\x19", b"\r"], WIDGETS + r"""
a() { BUFFER="echo $BUFFER"; CURSOR=5 }; w a '^Xa'; b() { LBUFFER+=X; RBUFFER=${RBUFFER/o/0}Y }; w b '^Xb'
c() { CURSOR=99; (( CURSOR -= 2 )); BUFFER[1]=E }; w c '^Xc'; d() { CUTBUFFER=cut; MARK=2; REGION_ACTIVE=1; zle kill-region }; w d '^Xd'; e() { POSTDISPLAY=" <post>"; PREDISPLAY="pre " }; w e '^Xe'"""),
    "widgets that call widgets": ([b"abc def\x18a", b"\x18b", b"\x18c", b"\x18s", b"\x18d", b"\x18e", b"\x18f", b"\x18g", b"\r"], WIDGETS + r"""
a() { zle backward-word; zle -U XY }; w a '^Xa'; b() { zle forward-char -n 2; zle self-insert -K vicmd q; zle show 1 2 }; w b '^Xb'
c() { zle .kill-word -N; zle nosuch; zle -M "$? $+NUMERIC" }; w c '^Xc'; d() { zle -K vicmd; zle -K nope; zle -M $? }; w d '^Xd'
e() { zle -R status; read -k 1 -t 0; zle -M "$?" }; w e '^Xe'; f() { zle -f kill bad; }; w f '^Xf'; g() { zle beep -z; zle beep -n; zle beep -f x; zle -K main }; w g '^Xg'"""),
    "widgets that fail": ([b"ab\x18a", b"echo $?\r", b"ab\x18b", b"x\r", b"cd\x18c", b"\r", b"q\x18d", b"\r", b"ls\x18e"], WIDGETS + r"""
a() { : ${x?message} }; w a '^Xa'; b() { nosuchcommand 2>&-; print -u2 oops }; w b '^Xb'; zle -N c nofunction; bindkey '^Xc' c; d() { return 3 }; w d '^Xd'; e() { exit 4 }; w e '^Xe'"""),
    "widgets that take the place of commands": ([b"ab cd\r", b"echo hi\r", b"abc\x7f", C], WIDGETS + r"""
accept-line() { BUFFER="echo [$BUFFER]"; zle .accept-line }; zle -N accept-line; self-insert() { zle .self-insert; LBUFFER=${LBUFFER/ab/AB} }; zle -N self-insert; backward-delete-char() { zle .backward-delete-char; LBUFFER+=! }; zle -N backward-delete-char"""),
    "output of widgets": ([b"echo x\x18a", b"\x18b", b"\x18c", b"y\r", b"echo z\x18d", b"\r"], WIDGETS + r"""
a() { zle -I; print one; print two }; w a '^Xa'; b() { print -n here; zle reset-prompt }; w b '^Xb'; c() { zle -I; (sleep 0.1; cat; echo done) }; w c '^Xc'; d() {
  BUFFER+=" $(echo sub; zle -M no; echo $?)$(echo $CURSOR)" }; w d '^Xd'"""),
    "hooks of the editor": ([b"echo ab", b"\x02c", b"\r", b"echo 'x\r", b"'\r", C, b"\x1b[A", b"\r"], WIDGETS + r"""
zle-line-init() { BUFFER=:; zle end-of-line; RPS1=$WIDGET }; zle -N zle-line-init; zle-line-finish() { BUFFER+=" #$WIDGET"; zle -R }; zle -N zle-line-finish
zle-line-pre-redraw() { POSTDISPLAY=" ${#BUFFER}" }; zle -N zle-line-pre-redraw; setopt interactivecomments; zle-history-line-set() { zle -M "set $HISTNO $1" }; zle -N zle-history-line-set"""),
    "status after giving up": ([b"ab\x07", b"echo $?\r", b"(exit 3)\r", b"ab\x07", b"echo $?\r", b"(exit 3)\r", b"ab\x18a", b"echo $?\r", b"(exit 3)\r", b"\x18b", b"\x18c", b"\r", b"echo $?\r"], WIDGETS + "a() { : ${x?no} }; w a '^Xa'; b() { zle -M $?; false }; w b '^Xb'; c() { zle send-break }; w c '^Xc'"),
    "keymap hook": ([b"ab\x1b", b"i", b"c\r"], "bindkey -v; zle-keymap-select() { PS1=\"$KEYMAP $1> \"; zle reset-prompt }; zle -N zle-keymap-select"),
    "highlighted region": ([b"echo a b c\x00\x02\x02\x02", b"\x02", b"\x18r", b"\x18n", b"\x07", b"\x18\x18", b"\x1bxset-mark\t", C], "bindkey '^Xn' select-a-word; r() { REGION_ACTIVE=2 }; zle -N r; bindkey '^Xr' r"),
    "highlighted paste and characters": ([b"\x1b[200~ab\x01c\x1b[201~", b"d", b"\x16\x01\x16\x1b", b"\x1b[200~x y\x1b[201~", b"\x02", C], ""),
    "zle_highlight": ([b"ab\x00c\x02\x02", b"\x16\x01", b"\x1b[200~x y\x1b[201~", b"\x15\x12ab", C], "zle_highlight=(region:fg=red,bold special:bg=4 paste:underline isearch:fg=#102030 default:fg=green); print -s 'echo ab'"),
    "no zle_highlight": ([b"ab\x00c\x02\x02", b"\x16\x01", b"\x1b[200~x y\x1b[201~", C], "zle_highlight=(none)"),
    "region_highlight": ([b"one two three\x18a", b"\x18s", b"\x02\x02X", b"\x18s", b"\x01\x04\x18s", b"\x1f\x18s", b"\x18b\x18s", b"\x18c\x18s", b"\x18d\x18s", b"\r", b"next\x18s", C], WIDGETS
        + "s() { zle -M \"${(F)region_highlight}\" }; w s '^Xs'; a() { region_highlight=('0 3 fg=red' '4 7 bold,underline memo=x' '8 99 bg=200' '2 5 standout') }; w a '^Xa'; "
        + "b() { region_highlight+=('1 2 fg=blue') }; w b '^Xb'; c() { PREDISPLAY=pre; region_highlight[1]='P0 5 fg=#a0b0c0' }; w c '^Xc'; d() { unset region_highlight }; w d '^Xd'"),
    "highlighting every key": ([b"ls", b" -l", b"\x7f\x7f", b"\x01x", b"\x05 'a", b"\r", b"\r", C],
        "hl() { region_highlight=('0 2 fg=green'); [[ $BUFFER = *\"'\"* ]] && region_highlight+=(\"${#BUFFER%%\\'*} $#BUFFER fg=yellow\") }; zle -N zle-line-pre-redraw hl"),
    "nested zle -T": ([b"ab\x18t", b"\x01", b"cd\x05", b"\x18u", b"\x01", C], WIDGETS + "f() { REPLY=\"<$*>\" }; t() { zle -T tc f }; w t '^Xt'; u() { zle -Tr tc }; w u '^Xu'"),
    "change in vi mode": ([b"one two three\x1b0", b"Q", b"w.", b"w3.", b"u", b"\r"], "bindkey -v; q() { zle -f vichange; zle -U \"${NUMERIC-n}\"; zle vi-replace-chars }; zle -N q; bindkey -a Q q"),
    "history from a widget": ([b"x\x18a", b"\x18b", b"\x18s", b"\r"], EVENTS + WIDGETS + "a() { HISTNO=3 }; w a '^Xa'; b() { zle history-search-backward ec; zle -M \"$? $HISTNO\" }; w b '^Xb'"),
    "kill ring and registers": ([b"a b c d e\x17\x02\x17\x02\x17\x18a", b"\x18b", b"\x19", b"\x1by", b"\x18c", b"\x18d", b"\r"], WIDGETS + r"""
a() { zle -M "${(j:,:)${(qq)killring}} $#killring" }; w a '^Xa'; b() { killring=(k1 k2 k3) }; w b '^Xb'; c() { registers[a]=reg; zle vi-set-buffer a; zle vi-put-after; zle -M "$registers[a] ${#registers}" }; w c '^Xc'; d() { registers[AA]=1 }; w d '^Xd'"""),
    "undo from a widget": ([b"ab\x18a", b"\x18b", b"\r"], WIDGETS + "a() { n=$UNDO_CHANGE_NO; BUFFER+=x; zle split-undo; BUFFER+=y }; w a '^Xa'; b() { zle undo $n; zle -M \"$UNDO_CHANGE_NO\" }; w b '^Xb'"),
    "incremental widget": ([b"abc\x18a", b"x", b"y", b"\r", b"z\r"], WIDGETS + "a() { local k; while read -k k; [[ $k != $'\\n' && $k != $'\\r' ]]; do LBUFFER+=\"<$k>\"; zle -R \"got $k\"; done }; w a '^Xa'"),
    "prompt from a trap": ([b"ab", b"", b"kill -USR1 $$\r", b"x\x18a", b""], WIDGETS + "trap 'n=1$n; zle && { zle reset-prompt; zle -M trap }' USR1; setopt promptsubst; PS1='$n> '; a() { (sleep 0.1; kill -USR1 $$; sleep 9) & }; w a '^Xa'"),
    "scheduled while typing": ([b"ab", *WAIT, *WAIT, b"c\r"], WIDGETS + "zmodload zsh/sched; sched +1 'zle -I; echo now'"),
    "watched descriptors": ([b"ab", *WAIT, b"c\r", b"zle -F\r", b"zle -F $fd h; zle -F $fd; zle -F 99; zle -F x\r"], WIDGETS + "h() { read -r -u $1 l && { zle -I; print got $l $2 }; [[ -n $2 ]] && { zle -F $1; exec {fd}<&- } }; exec {fd}< <(sleep 1; echo line); zle -F $fd h"),
    "history file": ([b"echo new\r", UP, UP, UP, C, b"exit\r"], "HISTFILE=~/h; HISTSIZE=100; SAVEHIST=100; echo 'echo old' >~/h"),
    "login shell": ([b"logout\r"], ""),
    "stop and fg": ([b"sleep 2\r", Z, b"jobs\r", b"fg\r", *WAIT, b"", b"echo $?\r"], ""),
    "stop and bg": ([b"sleep 1\r", Z, b"bg\r", *WAIT, b"echo $?\r"], ""),
    "stop a subshell": ([b"(sleep 9; echo x)\r", Z, b"jobs\r", b"kill %1\r", b"\r"], ""),
    "stop a function": ([b"f() { sleep 9; echo no }\r", b"f\r", Z, b"jobs\r", b"echo $?\r"], ""),
    "news about jobs": ([b"sleep 1 &\r", b"echo ab", *WAIT, b"c\r"], ""),
    "news in a second line": ([b"sleep 1 &\r", b"echo 'ab\r", b"cd", *WAIT, b"c'\r"], ""),
    "news at the prompt": ([b"sleep 1 &\r", b"echo ab", *WAIT, b"c\r"], "unsetopt notify"),
    "exit with a running job": ([b"sleep 9 &\r", b"false\r", b"exit 3\r", b"echo $?\r", b"exit 4\r", b"exit 5\r"], ""),
    "exit with a stopped job": ([b"sleep 9\r", Z, b"exit; echo no\r", b"echo $?\r", b"exit\r", b"exit\r"], ""),
    "exit in a function": ([b"sleep 9 &\r", b"f() { exit 2; echo in }; f; echo no\r", b"echo $?\r", b"f\r", b"f\r"], ""),
    "end of file with a job": ([b"sleep 9 &\r", D, D], ""),
    "interrupt a pipeline": ([b"sleep 9 | cat\r", C, b"echo $? $pipestatus\r"], ""),
    "interrupt a loop": ([b"while true; do :; done\r", C, b"echo a\r"], ""),
    "interrupt a function": ([b"f() { sleep 9; echo no }\r", b"f\r", C, b"echo $?\r"], ""),
    "stty": ([b"stty -echo\r", b"echo a\r", b"cat\r", b"q\r", D, b"stty echo\r"], ""),
    "own interrupt key": ([b"stty intr ^G\r", b"abc\x07", b"sleep 9\r", b"\x07", b"echo $?\r"], ""),
    "monitor": ([b"unsetopt monitor\r", b"sleep 9\r", C, b"echo $?\r", b"setopt monitor\r", b"sleep 9\r", Z, b"jobs\r"], "[[ -o monitor ]] && echo on"),
    "print -z": ([b"print -z echo hi\r", b" x\r"], ""),
    "traps": ([b"ab", C, b"sleep 1 &\r", b"ab", *WAIT, b"\r"], "trap 'echo int' INT; trap 'echo chld' CHLD"),
}

def styles(screen):
    """The parts of the screen that aren't plain: line, first and last column, and how they look."""
    out = []
    for y in range(screen.lines):
        for x in range(screen.columns):
            c = screen.buffer[y][x]
            look = " ".join([f"{k}={v}" for k, v in (("fg", c.fg), ("bg", c.bg)) if v != "default"]
                            + [k for k in ("bold", "underscore", "reverse") if getattr(c, k)])
            if not look: continue
            if out and out[-1][0] == y and out[-1][2] == x - 1 and out[-1][3] == look: out[-1][2] = x
            else: out.append([y, x, x, look])
    return out

def run(shell, case, quiet):
    steps, rc, *more = case
    home = tempfile.mkdtemp()
    with open(home + "/.zshrc", "w") as f: f.write(rc + "\n")
    env = {"TERM": "xterm-256color", "LC_ALL": "C.UTF-8", "PATH": os.environ["PATH"], "HOME": home, "PS1": "%# ", **({"FPATH": FPATH} if FPATH else {}), **(more[0] if more else {})}
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home)
        # Not the system's own startup files.
        os.execve(shell, ["zsh", "-d"], env)
    size = lambda rows, cols: fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    size(24, 80)
    screen = pyte.Screen(80, 24)
    stream = pyte.ByteStream(screen)
    def read(wait):
        until = time.time() + 10
        while time.time() < until and select.select([fd], [], [], wait)[0]:
            try: b = os.read(fd, 65536)
            except OSError: return False
            if not b: return False
            stream.feed(b)
        return True
    shown = []
    # Process numbers differ.
    def look(): shown.append(([re.sub(r"(\[\d+\]) \d+", r"\1 PID", l.rstrip().replace(home, "HOME")) for l in screen.display], (screen.cursor.y, screen.cursor.x), styles(screen)))
    alive = read(quiet * (8 if COMPINIT in rc else 3))
    look()
    for step in steps:
        if not alive: break
        try:
            if isinstance(step, tuple): screen.resize(*step); size(*step)
            else: os.write(fd, step)
        except OSError: break
        # Escape may be the start of a longer key, so both shells wait after it.
        alive = read(quiet * 2 if step[-1:] == b"\x1b" else quiet)
        look()
    if alive:
        os.close(fd)
        try: os.kill(pid, 9)
        except ProcessLookupError: pass
        os.waitpid(pid, 0)
        status = "running"
    else:
        os.close(fd)
        status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    saved = open(home + "/h").read() if os.path.exists(home + "/h") else None
    shutil.rmtree(home, ignore_errors=True)
    return shown, status, saved

def check(name, shells, quiet=0.4):
    a, b = (run(s, CASES[name], quiet) for s in shells)
    out = []
    steps = ["start"] + CASES[name][0]
    for i in range(max(len(a[0]), len(b[0]))):
        x, y = (r[0][i] if i < len(r[0]) else None for r in (a, b))
        if x != y:
            out.append(f"  after {steps[i]!r}:")
            for who, s in (("ours", x), ("zsh ", y)):
                if s is None: out.append(f"    {who}: had ended"); continue
                out += [f"    {who}|{l}" for l in s[0] if l] + [f"    {who} cursor {s[1]}"] + ([f"    {who} styles {s[2]}"] if x is None or y is None or x[2] != y[2] else [])
            break
    if a[1] != b[1]: out.append(f"  exit status: ours {a[1]}, zsh {b[1]}")
    if a[2] != b[2]: out.append(f"  history file: ours {a[2]!r}, zsh {b[2]!r}")
    return out

def main():
    global FPATH
    shells = [os.path.abspath(p) for p in sys.argv[1:3]]
    # A zsh in its build directory doesn't know where its functions are.
    source = os.path.dirname(os.path.dirname(shells[1]))
    FPATH = ":".join(d for part in ("Completion", "Functions") for d, _, _ in os.walk(source + "/" + part))
    names = sys.argv[3:] or list(CASES)
    bad = 0
    with ThreadPoolExecutor(6) as pool:
        for name, out in zip(names, pool.map(lambda n: check(n, shells), names)):
            if out:
                bad += 1
                print(f"{name}: differs")
                print("\n".join(out))
    print(f"{len(names)} cases, {bad} differ")
    return bad > 0

if __name__ == "__main__": sys.exit(main())
