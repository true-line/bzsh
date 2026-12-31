#!/usr/bin/env python3
"""Types the same keys into two shells on terminals, and compares what the screens show.

usage: compare_interactive.py BZSH ZSH [NAME...]
       compare_interactive.py BZSH ZSH --menus SEED COUNT

The second form makes up sessions in which a match is chosen from a list.

ZSH is a zsh 5.9 built with zle. Needs `pyte`, a terminal emulator. After each step both screens must
show the same text with the cursor in the same place, and at the end both shells must have the same
exit status. A step is keys to type, or a new `(rows, columns)` for the window."""
import fcntl, os, pty, random, re, select, shutil, signal, struct, sys, tempfile, termios, time
from concurrent.futures import ThreadPoolExecutor
import pyte

UP, DOWN, LEFT = b"\x1b[A", b"\x1b[B", b"\x1b[D"
C, D, L, Z = b"\x03", b"\x04", b"\x0c", b"\x1a"
WAIT = [b""] * 4
def paste(text): return b"\x1b[200~" + text.encode() + b"\x1b[201~"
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

MENU = "unsetopt flowcontrol; zmodload zsh/complist; MENUSELECT=0; bindkey -M menuselect '^X' undo '^O' accept-and-hold '^P' accept-and-infer-next-history '^R' history-incremental-search-backward '^S' history-incremental-search-forward '^V' vi-insert '^G' send-break '^F' forward-word '^B' backward-word '^A' beginning-of-line '^E' end-of-line '^T' beginning-of-history '^N' end-of-history '^Y' vi-forward-blank-word '^Q' vi-backward-blank-word '^[[Z' reverse-menu-complete '^L' clear-screen\n"
RIGHT = b"\x1b[C"
MANY = "touch {apple,banana,cherry,date,elder,fig,grape}{1..9}\n"


def completing(body, more=""):
    """A `zle -C` widget on ^Xc whose function is this."""
    return FILES + "zmodload zsh/complete; cc() { " + body + " }; zle -C cw complete-word cc; bindkey '^Xc' cw; " + more


# Name: (steps, .zshrc, more settings)
CASES = {
    "pages": ([(8, 40), b"ls \t", b"\t", b"\r", b"\r", b" ", b"\x15ls \t", DOWN, b"x", b"\r"], MANY + MENU + "LISTPROMPT=\n"),
    "pages of another list": ([(8, 40), b"ls \t", b"\x07", b"\t", b"\t", C, b"ls \t", b"\t\t\t", b"\r"], MANY + MENU + "unset MENUSELECT; unsetopt automenu; LISTPROMPT='%S%m %L %P%s'\n"),
    "pages without last prompt": ([(8, 40), b"ls \t", b"\t\t\t\t", b"b\t", b"\r"], MANY + MENU + "unsetopt automenu alwayslastprompt; LISTPROMPT='%l'\n"),
    "select": ([b"ls \t\t", RIGHT, DOWN, RIGHT, LEFT, UP, UP, b"\r", b"\r"], FILES + MENU),
    "select and move": ([b"ls \t\t", DOWN, DOWN, DOWN, RIGHT, RIGHT, UP * 5, UP, LEFT * 6, RIGHT * 9, b"\x05", b"\x01", b"\x0e", b"\x14", b"\x1b[Z", b"\t", b" x\r"], MANY + MENU),
    "select in a small window": ([(9, 50), b"ls \t\t", *[DOWN] * 14, UP, UP, b"\x06", b"\x06", b"\x06", b"\x02", b"\x0e", b"\x14", b"\x0e", RIGHT, b"\t", b"\r", b"\r"], MANY + MENU),
    "select and scroll": ([(9, 50), b"ls \t\t", *[DOWN] * 9, *[UP] * 9, b"\x0e", UP, b"\r"], MANY + MENU + "MENUSCROLL=0; MENUPROMPT=\n"),
    "select and scroll back": ([(10, 50), b"ls \t\t", *[DOWN] * 9, *[UP] * 9, b"\x0e", UP, b"\r"], MANY + MENU + "MENUSCROLL=-3; MENUPROMPT='%S%m %l %p%s'\n"),
    "select and give up": ([b"ls \t\t", DOWN, b"\x07", b"a\t\t", DOWN, C, b"ls \t\t", RIGHT, b"x", b"\r"], MANY + MENU),
    "select and hold": ([b"ls \t\t", b"\x0f", b"\x0f", DOWN, b"\x0f", b"\x18", b"\x18", b"\x18", RIGHT, b"\x18"], MANY + MENU),
    "select and go on": ([b"ls d\t\t", b"\x10", RIGHT, b"\x18", b"\x10", b"\x10", b"\r", b"\r"], FILES + "mkdir dir2 dir/c; touch dir2/x dir/c/{p,q}\n" + MENU),
    "select and search": ([b"ls \t\t", b"\x13", b"gr", b"\x13", b"\x13", b"\x12", b"5", b"\x7f", b"zz", b"\x7f\x7f", b"\r", b"\x13\x13", DOWN, b"\r"], MANY + MENU),
    "search from the start": ([b"ls \t\t", b"e", b"r", b"\x13", b"\r", b"\r"], MANY + MENU + "MENUMODE=search-forward\n"),
    "select and type": ([b"ls \t\t", b"b", b"a", b"\x7f", b"\x7f", b"ch", b"\t", DOWN, b"\r", b"\r"], MANY + MENU + "MENUMODE=interactive\n"),
    "select and type nothing": ([b"ls a\t\t", b"q", b"r", b"\x7f", b"\x7f", b"\x7f", b"\r"], MANY + MENU + "MENUMODE=interactive\n"),
    "type after a move": ([b"ls \t\t", DOWN, b"\x16", b"f", b"\x16", RIGHT, b"\r", b"\r"], MANY + MENU),
    "status after interrupts": ([b"(exit 3)\r", b"ls \t\t", C, b"\x15echo $?\r", b"(exit 3)\r", b"ls \t\t", DOWN, b"\x13", b"a", C, b"\x15echo $?\r"], FILES + MENU),
    "status after typing": ([b"(exit 3)\r", b"ls \t\t", b"d", C, b"\x15echo $?\r"], FILES + MENU + "MENUMODE=interactive\n"),
    "status after a stopped list": ([(9, 50), b"(exit 3)\r", b"ls \t\t", C, b"\x15echo $?\r", b"(exit 3)\r", b"ls \t\t", b" ", C, b"\x15echo $?\r"], MANY + "zmodload zsh/complist; LISTPROMPT='%l'\n"),
    "status after a question": ([b"(exit 3)\r", b"ls \t\t", C, b"\x15echo $?\r"], MANY + "LISTMAX=3\n"),
    # The second compinit reads what the first one wrote. Without its list of functions Tab does nothing.
    "compinit from its dump": ([b"whence -w _main_complete\r", b"ls d\t"], FILES + COMPINIT + "compdump; unfunction -m '_*'; autoload -Uz compinit; compinit -u"),
    "select in color": ([b"ls \t\t", RIGHT, DOWN, b"\r"], FILES + MENU + "ZLS_COLORS='di=34:ma=41;33:fi=32'\n"),
    "select with functions": ([b"ls \t\t", RIGHT, DOWN, b"\r", b"\r", b"kill -\t\t", DOWN, b"\r", C, (8, 40), b"kill -\t", b"y", b"\t", DOWN, b"\x07", C], FILES + COMPINIT + "zmodload zsh/complist; zstyle ':completion:*' menu select; zstyle ':completion:*' group-name ''; zstyle ':completion:*:descriptions' format '%B%d%b'\n" + MENU),
    "select and change group": ([b"typeset -\t\t", b"\x19", b"\x11", b"\r", C, b"wh\t\t", b"\x19", b"\x19", b"\x11", b"\r"], COMPINIT + "zstyle ':completion:*' menu select; zstyle ':completion:*' group-name ''; zstyle ':completion:*:descriptions' format '%d'\n" + MENU),
    "type with functions": ([b"ls \t\t", b"t", b"w", b"\t", b"\x7f", b"z", b"\x7f", b"\r"], FILES + COMPINIT + "zstyle ':completion:*' menu select interactive; zstyle ':completion:*:warnings' format 'none: %d'\n" + MENU),
    "select with fewer matches": ([b"ls \t\t", DOWN, b"\r"], FILES + MENU + "MENUSELECT=9\n"),
    "widget menu-select": ([b"ls \x18m", DOWN, b"\x07", b"\x18m", b"\r", b"\r"], FILES + MENU + "unset MENUSELECT; bindkey '^Xm' menu-select\n"),
    "select below long text": ([(12, 40), b"echo " + b"abc " * 18 + b"\t\t", DOWN, DOWN, DOWN, b"\r"], MANY + MENU),
    "select without last prompt": ([b"ls \t\t", DOWN, b"\r"], FILES + MENU + "unsetopt alwayslastprompt\n"),
    "select a long list": ([b"tst \x18l", DOWN, b"\r", C, b"tst \x18l", b"x", C], COMPINIT + "zmodload zsh/complist; _tst() { local d=({a..z}); compadd -ld d $d }; compdef _tst tst; zstyle ':completion:*' menu select=long-list; bindkey '^Xl' list-choices\n"),
    "select a long list without last prompt": ([b"tst \x18l", b"\r"], COMPINIT + "zmodload zsh/complist; unsetopt alwayslastprompt; _tst() { local d=({a..z}); compadd -ld d $d }; compdef _tst tst; zstyle ':completion:*' menu select=long-list; bindkey '^Xl' list-choices\n"),
    "select, clear and resize": ([b"ls \t\t", DOWN, L, DOWN, (24, 50), RIGHT, b"\r"], MANY + MENU),
    "one command": ([b"echo hi\r", b"\r", b"false\r", b"echo $?\r", D], ""),
    "history": ([b"echo one\r", b"echo two\r", UP, UP, DOWN, DOWN, DOWN, UP + b"X", UP, DOWN, b"\r", UP + UP], ""),
    "edits in history go away": ([b"echo one\r", UP + b"X", DOWN, b"echo 2\r", UP, UP], ""),
    "history ends": ([UP, b"echo a\r", UP, UP, UP, b"\x1b<", b"\x1b>"], ""),
    "history without duplicates": ([b"echo a\r", b"echo b\r", b"echo b\r", b"echo b", UP, UP], "setopt histignoredups"),
    "history in hooks": ([b": a\r", b": b\r", b"fc -l\r", b"print -s x; print $HISTCMD\r"], r"""
print -s zero; precmd() { print "$HISTCMD <$history[$HISTCMD]> <$history[$((HISTCMD-1))]>"; fc -ln -1; print -s by $HISTCMD; fc -ln -1 }
preexec() { print pre $HISTCMD }; zshaddhistory() { print add $HISTCMD }"""),
    "another history in the hook": ([b": a\r", b": b\r", b"fc -l; print $HISTFILE $HISTCMD\r", b"setopt incappendhistory\r", b": c\r", b"cat other\r"],
        "HISTFILE=$PWD/hist; zshaddhistory() { print -sr -- ${1%%$'\\n'}; fc -p other 20 20 }"),
    "message at the start": ([b"a", b"\x15", b"\r"], "zle-line-init() { zle -M hello }; zle -N zle-line-init"),
    "function without a file": ([b"n9\r", b"f\r"], "autoload -Uz n9; f() { n9 }"),
    "several lines": ([b"for i in 1 2; do\r", b"echo $i\r", b"done\r", UP, UP, b"\r"], ""),
    "continuation prompts": ([b"echo 'a\r", b"b'\r", b"if true\r", b"then\r", b"(echo x |\r", b"cat)\r", b"fi\r", b"cat <<E\r", b"x\r", b"E\r"], ""),
    "backslash": ([b"echo a \\\r", b"b\r", UP], ""),
    "broken pipe": ([b"{ sleep .3; pwd } | true; echo $pipestatus\r", b"(sleep .3; echo hi) | true; echo $pipestatus\r"], ""),
    "autocd": ([b"usr/lib\r", b"pwd\r", b"..\r", b"pwd\r", b"lib/\r", b"..; pwd\r", b"/nosuch\r", b"d=/usr/lib\r", b"d\r", b"command /\r", b"pwd\r", b"/ x\r"],
        "cd /; setopt autocd cdablevars"),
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
    "history character in quotes": ([b"x='a!b'; typeset x; print -r - ${(q)x} ${(qqq)x}; alias f=$x; alias f; printf '%q\\n' $x\r", b"histchars='%^#'; typeset x; y=a%b; typeset y\r", b"setopt nobanghist; typeset y\r"], ""),
    "history characters": ([b"echo a\r", b"histchars='@%='\r", b"echo @@ !!\r", b"%a%b\r", b"echo a = b\r", b"unset histchars\r", b"echo !!\r"], "setopt interactivecomments"),
    "keyboard hack": ([b"echo a\\\r", b"KEYBOARD_HACK=\"'\"\r", b"echo 'b'\r", b"echo c'\r", UP], "KEYBOARD_HACK='\\'"),
    "local prompt": ([b"f() { local PROMPT=x; }; f\r", b"PROMPT='b> '\r", b"unset PS1\r", b"echo a\r"], ""),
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
    "correct": ([b"ehco a\r", b"y", UP, b"\x15ehco b\r", b"n", b"ehco c\r", b"a", UP, b"\x15ehco d\r", b"e", b"X\r", b"\r", b"echo ehco; ehco e | ct\r", b"y", b"y", b"nocorrect ehco f\r", b"\\ehco g\r", b"xyzzyq\r", b"echo $?\r"], "setopt correct"),
    "answers to a correction": ([b"ehco a\r", b"Y", b"ehco a\r", b"x", b"\r", b"ehco a\r", b"N", b"ehco a\r", b"A", C, b"echo $?\r", b"ehco a\recho b\r"], "setopt correct"),
    "correct in constructs": ([b"for i in 1; do ehco $i\r", b"y", b"done\r", b"ehco() echo f\r", b"ehco 1\r", b"function ecoh { pritn a }\r", b"y", b"ecoh\r", b"case a in (a) ehco 2x ;; esac; if treu; then flase; fi\r", b"y", b"y", b"echo $(ecohh)\r", b"(ecoo b)\r", b"y", UP], "setopt correct"),
    "correct with aliases": ([b"lls\r", b"y", b"gti a\r", b"y", b"alias q='ehco z'\r", b"q\r", b"x=1 ehco 3\r", b"y", b">fiel ehco 4\r", b"y"], "setopt correct; alias lla='echo lla'; gito() { echo git $@ }"),
    "correctall": ([b"echo on\\ file\r", b"echo tow1\r", b"y", b"cat dri/a dir/\r", b"y", b"echo $HOEM\r", b"y", b"cd ~/dri\r", b"y", b"echo =sl\r", b"y", b"echo -x new > twoo1\r", b"cat < tow1\r", b"y", b"echo a=b 'tow1' two*\r", b"echo in nosuchthingatall\r", UP], FILES + "setopt correctall"),
    "own correction prompt": ([b"ehco a\r", b"y", b"_x\r", b"n", b"_ecoh\r", b"twoo1\r", b"echo ofo.o\r", b"echo ~/oen\r"], FILES + "touch foo.o oneo; setopt correctall; SPROMPT='%BFix %R? %r!%b '; CORRECT_IGNORE='_*'; CORRECT_IGNORE_FILE='*.o'"),
    "correct with autocd": ([b"qwdri\r", b"y", b"cd\r", b"subb\r", b"y"], FILES + "mkdir -p qwdir up/subq; cdpath=(~/up); setopt correct autocd"),
    "correct with zle off": ([b"ehco a\r", b"y", b"ehco a\r", b"e", b"\r"], "setopt correct; unsetopt zle"),
    "correct and history": ([b"echo a\r", b"ehco !$ \\!x b\r", b"y", UP, b"\r", b"ehco !#:0\r", b"n"], "setopt correct"),
    "correct in Dvorak": ([b"echi a\r", b"n", b"ecjo b\r", b"n", b"ECHO c\r", b"n"], "setopt correct dvorak"),
    # Ours quotes the name that it puts in, see `shell/spell_tests.blood`.
    "spell-word": ([b"ehco\x1bs", b" tow1\x1bs", b" dri/a\x1bs", b" 'dri'/b\x1bs", b" $HOEM\x1b$", b" ~/tow2\x1bs", b" nosuchatall\x1bs", b" >/dev/null\r", b"; gti\x1bs", b"\x15echo tow1 x\x02\x02\x1bs", b"\x15echo a > tow2\x1bs", b"\x15echo $(ehco\x1bs", b" {tow1,dri\x1bs", b"\x15echo =sl\x1bs"], FILES + "gito() :"),
    "quoted ! before a Tab": ([b"echo a\\!b\t", b" !#\t", b"\r", b"!! c\t"], ""),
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
    "message from completion": ([b"ls t\x18c", b"x", b"\x18c", b"\r"], completing("zle -M hello; zle -M $'two\\nlines'; compadd two three")),
    "message above a list": ([b"ls t\x18c", b"\x18c", b"x", b"\r"], completing("zle -M top; compadd two three; compstate[list]=list")),
    "status from completion": ([b"ls t\x18c", b"x", b"\x18c", b"\r"], completing("zle -R status a b c; sleep 1; compadd two")),
    "completion clears the list": ([b"ls t\x18c", b"\x18c", b"\x18c", b"\r"], completing("compadd two three; zle -R -c")),
    "keys from completion": ([b"ls t\x18c", b"x", b"\x18c", b"\r"], completing("zle -U yz; compadd two")),
    "keymap from completion": ([b"ls t\x18c", b"0iX", b"\r"], completing("zle -K vicmd; compadd two")),
    "no widgets in completion": ([b"ls t\x18c", b"\x15cat ~/st\r"], completing("zle beep 2>~/st; echo $? >>~/st; zle; echo $? >>~/st; zle -f kill 2>>~/st; echo $? >>~/st; compadd two")),
    "output from completion": ([b"ls t\x18c", b"x", b"\x18c", b"\r"], completing("zle -I; echo out; compadd two")),
    "errors in completion": ([b"ls t\x18c", b"x", b"\x18c", b"\r"], completing("cd /nosuch; compadd -Z; BUFFER=x")),
    "new widget in completion": ([b"ls t\x18c", b"\x18n", b"\r"], completing("zle -N nn; bindkey '^Xn' nn; compadd two", "nn() { BUFFER+=n }; ")),
    "editor parameters in completion": ([b"ab\x01\x1b3ls t\x18c", b"\x15cat ~/st\r"], completing("for i in CONTEXT CURSOR HISTNO KEYMAP LASTWIDGET LBUFFER MARK NUMERIC PENDING RBUFFER WIDGET WIDGETFUNC WIDGETSTYLE ZLE_STATE killring registers; do print -r - $i ${(Pt)i} ${(qqqP)i}; done >~/st; compadd two")),
    "trap in completion": ([b"ls t\x18c", b"\r"], completing("kill -USR1 $$; compadd two", "TRAPUSR1() { zle -M trapped }; ")),
    "completion from a widget": ([b"ls t\x18w", b"\r"], completing("zle -M in; compadd two", "ww() { zle cw; zle -M \"$? $BUFFER\" }; zle -N ww; bindkey '^Xw' ww")),
    "bytes waiting": ([b"\x18pabc", b"\r"], "pp() { zle -M \"$PENDING $KEYS_QUEUED_COUNT\" }; zle -N pp; bindkey '^Xp' pp"),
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
    "command not found in a widget": ([b"w() { nosuch; LBUFFER+=x; ./nofile; [[ a = (b ]] }; zle -N w; bindkey '^Xw' w\r", b"echo \x18w", b"y\r"], ""),
    "input after Tab": ([b"cat di\t", C, b"[[ -t 0 ]]; echo $?\r", b"cat\r", b"typed\r", D, b"ls o\t\t\r", b"bindkey '^X?' _complete_debug '^Xh' _complete_help '^X^E' _expand_word\r", b"echo o\x18h", C, b"echo $HOME\x18\x05", C, b"[[ -t 0 ]]; echo $?\r", b"broken() { exec </etc/passwd; nosuch; return 3 }; compdef broken foo; bad() { exec <&-; return 1 }; compdef bad bar\r", b"foo \t", C, b"bar \t", C, b"[[ -t 0 ]]; echo $?\r"], FILES + COMPINIT),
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
    "run-help": ([b"ls -l foo; echo a b\x1bh", b"\r", b"ls -l foo\x01\x1b?", b"x=1 'l s' a | cat -n\x1bh", b"\r", b"\x15echo \x1bh", b"\x15\x1bh", b"ho", b"\x15", b"if tr\x1b?", b"\r", C, b"ls # cat; du\x1bh", b"a() { b ; }; c\x01\x1b?", b"\x15$(ls)x \x1bh", b"\r", b"ls >a cat | \x1bh"], "unalias run-help 2>/dev/null\nrun-help() { print -rl HELP \"$@\" }; alias ls='ls -F'"),
    "which-command": ([b"echo a\x1b?", b"\r", b"x"], "alias which-command=whence"),
    "describe-key-briefly": ([b"abc\x18d", b"\x01", b"\x18d\x18u", b"\x18d\x1bz", b"\x18dq", b"\x18d\x18s", b"\x18d\xc3\xa9", b"\x18d\x18\x18", b"\x18d", C, b"\r"], "bindkey '^Xd' describe-key-briefly; bindkey -s '^Xs' 'a^Bc'; bindkey -s '^X^X' '\"$x\\\\'"),
    "interrupt a quoted insert": ([b"ab\x16", C, b"x", b"echo $?\r"], ""),
    "interrupt half a key": ([b"ab\x18", C, b"x", b"echo $?\r"], ""),
    "interrupt an argument": ([b"ab\x1b3", C, b"x", b"echo $?\r"], ""),
    "interrupt vi commands": ([b"echo abc\x1b", b"r", C, b"echo abc\x1b", b"dF", C, b"echo abc\x1b", b'"', C, b"echo abc\x1b", b"d", C, b"a", C], "bindkey -v"),
    "interrupt vi's selection": ([b"echo abc\x1b", b"v0", b"i", C, b"a", C], "bindkey -v"),
    "interrupt a search": ([b"echo one\r", b"\x12o", C, b"\x12o\x16", C, b"x", C], ""),
    "interrupt half a key in a search": ([b"echo one\r", b"\x12o\x18", C, C, b"x"], ""),
    "interrupt a widget": ([b"ab\x18q", C, b"x", b"echo $?\r"], WIDGETS + "q() { zle quoted-insert; BUFFER+=z; echo no }; w q '^Xq'"),
    "interrupt recursive-edit": ([b"ab\x18q", b"c\x16", C, b"x\x18q", b"c", C, b"\r"], WIDGETS + "q() { zle recursive-edit; BUFFER+=$? }; w q '^Xq'"),
    "interrupt with a trap": ([b"ab\x16", C, b"x", C], "TRAPINT() { return 1 }"),
    "interrupt describe-key-briefly": ([b"ab\x18d", b"\x18", C, b"x", b"echo $?\r"], "bindkey '^Xd' describe-key-briefly"),
    "message and break": ([b"ab\x18q", b"echo a\x18a", b"x"], WIDGETS + "q() { zle -M hi; zle send-break }; w q '^Xq'; a() { zle -M hi; zle accept-line }; w a '^Xa'"),
    "interrupt at a question": ([b"abc\x1bx", b"un" + C, b"echo $?\r", b"abc\x18wun" + C, b"\x1bxundo\x07", b"\r"], "bindkey '^Xw' where-is"),
    "where-is": ([b"abc\x18w", b"undo\r", b"\x18wself-insert\r", b"\x18wbeep\r", b"\x18wkill-w\t", b"\r", b"\x18wnope\r", b"\x07", b"\x1bxwhere-is\r", b"up-line-or-history\r", b"\r"], "bindkey '^Xw' where-is; bindkey -r '^X^B'"),
    "recursive-edit": ([b"ab\x18r", b"cd", b"\x18s", b"\r", b"\x18r", b"\x18r", b"\r", b"\r", b"\x18rx\x07", b"\x18ry", C, b"\x15\x18r", D, b"\x15\x18re\x18q", b"\r", b"\r", b"echo \t\x18r\t", b"\r", b"\r"], WIDGETS + "r() { local m=$BUFFER; BUFFER=; zle -R 'in it'; zle recursive-edit; zle -M \"st $? [$BUFFER] $ZLE_RECURSIVE $WIDGET $LASTWIDGET\"; BUFFER=$m$BUFFER }; w r '^Xr'; q() { zle -M \"depth $ZLE_RECURSIVE\"; zle accept-line }; w q '^Xq'"),
    "exit in recursive-edit": ([b"ab\x18r", b"\x18e"], WIDGETS + "r() { zle recursive-edit; echo after }; w r '^Xr'; e() { exit 4 }; w e '^Xe'"),
    "select-keymap in recursive-edit": ([b"ab\x18r", b"\x1b", b"hx", b"i", b"\r", b"\r"], WIDGETS + "r() { zle recursive-edit; zle -M \"$? $KEYMAP $BUFFER\" }; w r '^Xr'; bindkey -v '^Xr' r; bindkey -v"),
    "prompt from a trap": ([b"ab", b"", b"kill -USR1 $$\r", b"x\x18a", b""], WIDGETS + "trap 'n=1$n; zle && { zle reset-prompt; zle -M trap }' USR1; setopt promptsubst; PS1='$n> '; a() { (sleep 0.1; kill -USR1 $$; sleep 9) & }; w a '^Xa'"),
    "scheduled while typing": ([b"ab", *WAIT, *WAIT, b"c\r"], WIDGETS + "zmodload zsh/sched; sched +1 'zle -I; echo now'"),
    "local line": ([b"abc def\x02\x02\x18a", b"\x18s", b"\x15xyz\x18b", b"\x18s",b"\r"],WIDGETS + "in1() { local BUFFER=q; r=\"$BUFFER $CURSOR\"; }; a() { in1; zle -M \"$r | $BUFFER $CURSOR\" }; w a '^Xa'; b() { local CURSOR=1; local LBUFFER=no; local -a killring; killring=(a b); in1 }; w b '^Xb'"),
    "watched descriptors": ([b"ab", *WAIT, b"c\r", b"zle -F\r", b"zle -F $fd h; zle -F $fd; zle -F 99; zle -F x\r"], WIDGETS + "h() { read -r -u $1 l && { zle -I; print got $l } || { zle -F $1; exec {fd}<&- } }; exec {fd}< <(sleep 1; echo line); zle -F $fd h"),
    "history file": ([b"echo new\r", UP, UP, UP, C, b"exit\r"], "HISTFILE=~/h; HISTSIZE=100; SAVEHIST=100; echo 'echo old' >~/h"),
    "login shell": ([b"logout\r"], ""),
    "stop and fg": ([b"sleep 2\r", Z, b"jobs\r", b"fg\r", *WAIT, b"", b"echo $?\r"], ""),
    "stop and bg": ([b"sleep 1\r", Z, b"bg\r", *WAIT, b"echo $?\r"], ""),
    "stop a subshell": ([b"(sleep 9; echo x)\r", Z, b"jobs\r", b"kill %1; sleep .2\r", b"\r"], ""),
    "stop a function": ([b"f() { sleep 9; echo no }\r", b"f\r", Z, b"jobs\r", b"echo $?\r"], ""),
    "fg a function": ([b"f() { sleep 1; echo end }\r", b"f\r", Z, b"jobs -l | wc -l\r", b"fg\r", *WAIT, b"echo $?\r", b"jobs\r"], ""),
    "bg a loop": ([b"for i in 1 2; do sleep 1; echo $i; done\r", Z, b"bg\r", *WAIT * 2, b"jobs\r"], ""),
    "fg a group": ([b"{ sleep 2; sleep 1; echo end }; echo rest\r", Z, b"fg\r", Z, b"echo $?\r", b"fg\r", *WAIT * 2, b"jobs\r"], ""),
    "kill a group": ([b"{ sleep 9; echo end }\r", Z, b"kill %1; sleep .2\r", b"", b"jobs\r"], ""),
    "stop a loop in a pipeline": ([b"print -l a b | while read x; do sleep 1; echo $x; done\r", Z, b"jobs\r", b"fg\r", *WAIT * 2, b"jobs\r"], ""),
    "stop a condition": ([b"if sleep 1; then echo yes; fi\r", Z, b"fg\r", *WAIT, b"echo $?\r"], ""),
    "jobs of a subshell": ([b"sleep 9 &\r", b"(sleep 8 & jobs; print ${#jobstates})\r", b"(jobs)\r"], ""),
    "news about jobs": ([b"sleep 1 &\r", b"echo ab", *WAIT, b"c\r"], ""),
    "news in a second line": ([b"sleep 1 &\r", b"echo 'ab\r", b"cd", *WAIT, b"c'\r"], ""),
    "news at the prompt": ([b"sleep 1 &\r", b"echo ab", *WAIT, b"c\r"], "unsetopt notify"),
    "exit with a running job": ([b"sleep 9 &\r", b"false\r", b"exit 3\r", b"echo $?\r", b"exit 4\r", b"exit 5\r"], ""),
    "exit with a stopped job": ([b"sleep 9\r", Z, b"exit; echo no\r", b"echo $?\r", b"exit\r", b"exit\r"], ""),
    "exit in a function": ([b"sleep 9 &\r", b"f() { exit 2; echo in }; f; echo no\r", b"echo $?\r", b"f\r", b"f\r"], ""),
    "end of file with a job": ([b"sleep 9 &\r", D, D], ""),
    "interrupt a pipeline": ([b"sleep 9 | cat\r", C, b"echo $? $pipestatus\r"], ""),
    "stop a subshell with more to do": ([b"(sleep 2; print done $?)\r", Z, b"fg\r", *WAIT * 2, b"echo $?\r", b"(sleep 1 | cat; print done $?) | cat\r", Z, b"fg\r", *WAIT, b"(sleep 1 & wait; print done $?)\r", Z, b"fg\r", *WAIT, b"(sleep 99; print done $?)\r", Z, b"fg\r", Z, b"fg\r", C, b"echo $?\r"], ""),
    "stop nested subshells": ([b"(sleep 2; (sleep 1.7; print in $?); print out $?)\r", Z, b"bg\r", *WAIT * 3, b"jobs\r"], ""),
    # With the longer waits of a second try, these take more than 9 seconds.
    "resume by number": ([b"sleep 2\r", Z, b"%1\r", *WAIT * 2, b"echo $?\r", b"sleep 99\r", Z, b"%1 &\r", b"jobs\r", b"%5\r", b"echo $?\r", b"%%\r", C, b"sleep 9\r", Z, b"%1 &|\r", b"jobs\r", b"x=1 %1\r", b"echo %1\r"], ""),
    "resume by name": ([b"sleep 99\r", Z, b"sleep 0\r", b"sleep >/dev/null\r", b"sleep | :\r", b"sl\r", Z, b"sleep\r", C, b"sleep\r", b"cat\r", Z, b"sleep 99\r", Z, b"cat\r", D, b"jobs\r", b"unsetopt autoresume\r", b"sleep\r", b"kill %sleep\r"], "setopt autoresume"),
    "interrupts ignored before": ([b"sleep 9\r", C, b"echo $?\r", b"trap '' INT\r", b"sleep 1\r", C, *WAIT, b"echo $?\r"], "", {"IGNORE_INT": "1"}),
    "interrupt a loop": ([b"while true; do :; done\r", C, b"echo a\r"], ""),
    "interrupt a function": ([b"f() { sleep 9; echo no }\r", b"f\r", C, b"echo $?\r"], ""),
    "stty": ([b"stty -echo\r", b"echo a\r", b"cat\r", b"q\r", D, b"stty echo\r"], ""),
    "own interrupt key": ([b"stty intr ^G\r", b"abc\x07", b"sleep 9\r", b"\x07", b"echo $?\r"], ""),
    "monitor": ([b"unsetopt monitor\r", b"sleep 9\r", C, b"echo $?\r", b"setopt monitor\r", b"sleep 9\r", Z, b"jobs\r"], "[[ -o monitor ]] && echo on"),
    "print -z": ([b"print -z echo hi\r", b" x\r"], ""),
    "traps": ([b"ab", C, b"sleep 1 &\r", b"ab", *WAIT, b"\r"], "trap 'echo int' INT; trap 'echo chld' CHLD"),
    "paste text": ([b"echo " + paste("some text"), b"\r", b"echo ", paste("'a b'"), LEFT * 3, paste("XY") + b"Z\r", UP], ""),
    "paste lines": ([paste("for i in 1 2; do\n  echo $i\ndone"), UP, b"X\x7f", DOWN, b"\r", UP], ""),
    "paste returns": ([paste("echo a\recho b\r\necho c"), b"\r"], ""),
    "paste wide text": ([b"echo " + paste("é中文 e\u0301 \U0001f600x"), LEFT * 3, b"Y", b"\x01", b"\x05\r"], ""),
    "paste many lines": ([paste("\n".join(f"echo {i}" for i in range(30))), b"\x1b<", b"\x15", b"\x1f", C], ""),
    "paste control characters": ([b"echo '" + paste("a\tb\x01\x1b[31mc\x7f") + b"'", LEFT * 4, b"\x05\r"], ""),
    "paste invalid bytes": ([b"echo '" + b"\x1b[200~\xff\xc3(\xe4x\x1b[201~" + b"'", LEFT * 3, b"\x05" + C], ""),
    "paste nothing": ([b"ab" + paste(""), LEFT + paste("") + b"c\r"], ""),
    "paste with a count": ([b"echo \x1b2" + paste("it's $x"), b"\r", b"echo \x1b-1" + paste("a b"), b"\r"], ""),
    "paste and undo": ([b"echo a", paste("b c"), b"d", b"\x1f", b"\x1f", b"\x1f" + C], ""),
    "paste and yank": ([b"echo one\x17two ", paste("three"), b"\x19", b"\x1by", b"\x15" + paste("x") + b"\x19" + C], ""),
    "paste over a region": ([b"echo one two\x00", b"\x1bb" * 2, paste("X"), b"\r"], ""),
    "paste in vi": ([b"echo ab\x1b", paste("one two"), b"x", b"u", b"0", paste("Z\nY"), b"p", b"i" + paste("in") + b"\r"], "bindkey -v"),
    "paste in visual mode": ([b"echo one two\x1b", b"bv", paste("X Y"), b"V" + paste("all"), b"P" + C], "bindkey -v"),
    "paste in a buffer": ([b"echo ab\x1b", b'"a' + paste("one"), b'"ap', b"P" + C], "bindkey -v"),
    "paste after an error": ([b"echo 'a\r", paste("b\nc") + b"'", b"\r"], ""),
    "paste in vared": ([b"vared -c x\r", paste("a\nb é"), b"\r", b"typeset -p x\r"], ""),
    "paste codes": ([paste("a b") + b"\r", b"zle_bracketed_paste=()\r", paste("a") + C], ""),
    "quoted insert": ([b"echo '\x16\x0a\x16\x0d\x16\t\x16\x7f", b"\x16", b"\x03", b"'", LEFT * 3, b"\x05" + C], ""),
    "quoted insert of wide text": ([b"echo \x16" + "é".encode(), b"\x16" + "中".encode() + b"x", LEFT * 2, b"\r"], ""),
    "quoted insert with a count": ([b"echo \x1b3\x16a", b"\x1b2\x16" + "é".encode(), b"\x1b0\x16b", b"\x1b-2\x16c", b"\r"], ""),
    "quoted insert waits": ([b"echo \x16", b"\x1b", b"[A", b"\x16", b"\x00", LEFT * 2, b"\x1f" + C], ""),
    "quoted insert while overwriting": ([b"echo abc" + LEFT * 2, b"\x18\x0f", b"\x16\x01", b"\x16" + "é".encode(), b"\r"], ""),
    # `.` plays the escape back, and the usual wait after one is as long as this test's.
    "quoted insert in vi": ([b"echo \x16\x1b", b"\x16\x01\x1b", b"r\x16", b"\x02", b"3i\x16\x07\x1b", b".", b"u" + C], "bindkey -v; KEYTIMEOUT=10"),
    "vared": ([b"x=abc\r", b"vared x\r", LEFT + b"X\r", b"echo $x\r", b"vared -p 'new> ' -r '<%~' x\r", b"\x15q\r", b"echo $? $x\r"], ""),
    "vared refuses": ([b"vared nosuch\r", b"vared -c 'x[1]'\r", b"vared -aA -c y\r", b"vared -c -M nope y\r", b"a\r", b"echo $?\r", b"x=1; vared 'x y'\r", b"vared -a x\r", b"\r"], ""),
    "vared arrays": ([b"a=(one 'two words' 'b\\c' '')\r", b"vared a\r", b" new\\ word\r", b"typeset -p a\r", b"vared 'a[2]'\r", b"X\r", b"vared 'a[1,2]'\r", b"\r", b"typeset -p a\r"], ""),
    "vared maps": ([b"typeset -A h=(k 'v w')\r", b"vared h\r", b" b c\r", b"echo $h[k],$h[b]\r", b"vared h\r", b" odd\r", b"echo $#h\r", b"vared 'h[k]'\r", b"2\r", b"echo $h[k]\r"], ""),
    "vared makes parameters": ([b"vared -c s\r", b"a b\r", b"vared -ac l\r", b"a b\r", b"vared -Ac m\r", b"a b\r", b"typeset -p s l m\r", b"vared -ac s\r", b"\r", b"typeset -p s\r"], ""),
    "vared types": ([b"typeset -i i=5; typeset -u u=ab; typeset -r r=1; typeset -F 2 f=1\r", b"vared i\r", b"+2\r", b"vared u\r", b"cd\r", b"vared r\r", b"2\r", b"echo $i $u $r\r", b"vared f\r", b"5\r", b"echo $f\r", b"vared -c r\r", b"\r"], ""),
    "vared given up": ([b"x=abc\r", b"vared x; echo after $?\r", b"d\x07", b"echo $x $ZLE_VARED_ABORTED\r", b"vared x; echo after\r", b"e", C, b"echo $? $x $ZLE_VARED_ABORTED\r"], "bindkey '^G' send-break"),
    "vared and the end of file": ([b"x=\r", b"vared -e x; echo $?\r", D, b"vared -e x\r", b"ab", LEFT, D, b"\r"], ""),
    "vared and history": ([b"x=abc\r", b"vared x\r", UP, b"\r", b"vared -h x\r", UP, UP, DOWN, b"\r", b"echo $x\r", UP, UP], ""),
    "vared keymaps": ([b"x=abc\r", b"vared -M mine x\r", b"q", b"b\r", b"vared -M viins -m mine x\r", b"\x1b", b"q", b"\r", b"qb\r", b"bindkey -lL main vicmd\r"], "bindkey -N mine emacs; bindkey -M mine q beginning-of-line"),
    "vared lines": ([b"x=$'one\\ntwo'\r", b"vared x\r", UP, b"X", b"\x1b\r", b"\r", b"typeset -p x\r"], ""),
    "vared wide": (["x='é中 文'\r".encode(), b"vared x\r", LEFT * 2 + "ü".encode() + b"\r", b"echo $x\r", "a=(é '中 文'); vared a\r".encode(), " 中\\ é\r".encode(), b"print -l $a\r"], ""),
    "vared with IFS": ([b"a=(a:b c); IFS=:\r", b"vared a\r", b":d\r", b"unset IFS; typeset -p a\r", b"IFS=; vared a\r", b"\r", b"typeset -p a\r"], ""),
    "vared in functions": ([b"f\r", b"d\r", b"echo ${x-unset}\r", b"g\r", b"e\r", b"typeset -p y\r", b"g -g\r", b"\r"], "f() { local x=abc; vared x; echo in $x }; g() { vared -c $1 y }; setopt warncreateglobal"),
    "vared in a loop": ([b"x=; while vared -ep 'more> ' x; do echo got $x; x=; done; echo end\r", b"one\r", b"two\r", D], ""),
    "vared in a substitution": ([b"x=$(y=ab; vared y; echo $y)\r", b"c\r", b"echo $x\r"], ""),
    "vared with typed ahead": ([b"x=abc\rvared x\rd\recho $x\r"], ""),
    "vared with input waiting": ([b"x=abc\r", b"print -z echo later; vared x\r", b"d\r", b"\r", b"echo $x\r"], ""),
    "vared without zle": ([b"x=1; unsetopt zle; vared x; echo $?\r"], ""),
    "vared on a terminal": ([b"x=ab; vared -t $TTY x; echo $x\r", b"c\r", b"vared -t /dev/null x; vared -t /nosuch x\r"], ""),
    "vared and resizing": ([b"x='" + b"abcdefghi " * 9 + b"'\r", b"vared -p 'p> ' x\r", (24, 60), b"Y", b"\r"], ""),
    "vared completes": ([b"x='ls on'\r", b"vared x\r", b"\t", b"\r", b"echo $x\r"], FILES + COMPINIT),
    "vared prompts": ([b"x=1\r", b"vared -p '%B%~%b %# ' x\r", L, b"\r", b"vared -p $'two\\nlines> ' x\r", b"\x01", b"\r"], ""),
    "vared context": ([b"x=1\r", b"vared x\r", b"\x18a", b"\r", b"\x18a", b"\r"], "f() { LBUFFER+=$CONTEXT; }\nzle -N f\nbindkey '^Xa' f\n"),
    "vared hooks": ([b"x=1\r", b"vared -i one -f two x\r", b"b\r", b"print $x $seen\r"], "one() { LBUFFER+=in; }\ntwo() { seen=$BUFFER; }\nzle -N one\nzle -N two\n"),
    "vared in a widget": ([b"x=1\r", b"echo a\x18a", b"b\r"], "f() { vared x; }\nzle -N f\nbindkey '^Xa' f\n"),
    "vared sets a widget's text": ([b"x=1\r", b"vared x\r", b"\x18a", b"\r", b"print -r - $x\r"], "f() { BUFFER='a b'; CURSOR=1; }\nzle -N f\nbindkey '^Xa' f\n"),
    "resize a prompt of two lines": ([b"ls\r", (24, 60), (24, 100), b"ab", (24, 50)], "setopt promptsubst; PS1=$'top${(l:$((COLUMNS-5))::-:):-x}\\nabc%# '"),
    "hooks keep the status": ([b"false\r", b"(exit 4) | true\r"], "setopt promptsubst; PS1='<$A> '; n() { true }; a() { A=\"$? $pipestatus\" }; precmd_functions=(n a); preexec_functions=(n)"),
    "status in a new prompt": ([b"(exit 4)\r", b"ab\x07", b"\r"], "PS1='%? %# '; g() { true; zle reset-prompt }; zle -N g; bindkey '^G' g"),
    "zle in a prompt": ([b"ab\x07", b"(exit 4)\r", b"a\x07"], "setopt promptsubst; w() { : }; f() { zle; r=$?; zle -N w }; functions -M f 0 0 f; PS1='${$((f()))+}$r %?> '; g() { zle reset-prompt; zle -M \"$r\" }; zle -N g; bindkey '^G' g"),
    "a prompt that asks for itself": ([b"ab\x07", b"\r"], "setopt promptsubst; n=0; f() { (( n++ < 3 )) && zle && zle reset-prompt; x=$n }; functions -M f 0 0 f; PS1='${$((f()))+}$x> '; g() { n=0; zle reset-prompt }; zle -N g; bindkey '^G' g"),
    "context of an autoloaded widget": ([b"\x18a", b"\x18a"], "mkdir fn; print 'zle -M \"$zsh_eval_context\"' >fn/ff; fpath=($PWD/fn $fpath); autoload -Uz ff; zle -N ff; bindkey '^Xa' ff"),
}

def menu_case(seed):
    """A random session with a menu."""
    r = random.Random(seed)
    names = {"".join(r.choices("ab-.cé", k=r.choice([1, 2, 3, 9, 25]))).strip("-.") + r.choice(["", "", "x", "1"]) for _ in range(r.choice([3, 8, 20, 60]))} - {""}
    rc = "touch " + " ".join(sorted(names)) + "; mkdir abc ba; touch abc/{one,two} ba/{1..5}\n" + MENU
    if r.random() < .3: rc += "MENUPROMPT=%s\n" % r.choice(["", "'%S%m %l %p%s'", "'%M|%L|%P'"])
    if r.random() < .3: rc += f"MENUSCROLL={r.choice([0, 2, 5, -1, -3])}\n"
    if r.random() < .2: rc += "MENUMODE=%s\n" % r.choice(["interactive", "search", "search-backward"])
    if r.random() < .3: rc += "ZLS_COLORS='di=34:ma=41;33:*x=32:lc=\\e[:rc=m'\n"
    for o in ("listpacked", "listrowsfirst", "completeinword", "menucomplete"):
        if r.random() < .2: rc += f"setopt {o}\n"
    if seed % 10 == 7: rc += "unsetopt alwayslastprompt\n"
    if r.random() < .3: rc = COMPINIT + rc + "zstyle ':completion:*' menu select; zstyle ':completion:*' group-name ''; zstyle ':completion:*:descriptions' format '%B%d%b'; zstyle ':completion:*' file-patterns '%p(-/):dirs:directories' '%p(^-/):files:files'\n"
    keys = [UP, DOWN, LEFT, RIGHT] * 4 + [b"\t", b"\x1b[Z", b"\x06", b"\x02", b"\x01", b"\x05", b"\x14", b"\x0e", b"\x19", b"\x11", b"\x18", b"\x18", b"\x0f", b"\x10", b"\x13", b"\x12", b"\x16", b"a", b"b", b"x", b"\x7f", b"\x7f"]
    steps = [(r.choice([6, 9, 12, 24]), r.choice([30, 50, 80])), r.choice([b"echo ", b"echo a", b"echo b", b"echo {a,", b"echo x a z\x02\x02"]) + b"\t", b"\t"]
    return steps + r.choices(keys, k=14) + [b"\r"], rc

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
    # Short on macOS too, so that no line with it wraps.
    home = os.path.realpath(tempfile.mkdtemp(dir="/tmp"))
    with open(home + "/.zshrc", "w") as f: f.write(rc + "\n")
    env = {"TERM": "xterm-256color", "LC_ALL": "C.UTF-8", "PATH": os.environ["PATH"], "HOME": home, "PS1": "%# ", **({"FPATH": FPATH} if FPATH else {}), **(more[0] if more else {})}
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home)
        if env.pop("IGNORE_INT", None): signal.signal(signal.SIGINT, signal.SIG_IGN)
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
        # Escape and Ctrl-X may be the start of a longer key, so both shells wait after them.
        alive = read(quiet * 2 if step[-1:] in (b"\x1b", b"\x18") else quiet)
        look()
    if alive:
        os.close(fd)
        try: os.kill(pid, 9)
        except ProcessLookupError: pass  # it has already ended
        os.waitpid(pid, 0)
        status = "running"
    else:
        os.close(fd)
        status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    saved = None
    if os.path.exists(home + "/h"):
        with open(home + "/h") as f: saved = f.read()
    shutil.rmtree(home, ignore_errors=True)
    return shown, status, saved

def check(name, shells, quiet=0.4):
    a, b = (run(s, CASES[name], quiet) for s in shells)
    # zsh frees some of its lists twice.
    if name.startswith("menu ") and isinstance(b[1], int) and b[1] < 0: return []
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
    FPATH = ":".join(d for part in ("Completion", "Functions") for d, _, _ in os.walk(source + "/" + part)) or os.environ.get("FPATH", "")
    # macOS's zsh loses everything that is pasted if some of it isn't UTF-8. Ours keeps it, as zsh does on Linux.
    known = {"paste invalid bytes"} if sys.platform == "darwin" else set()
    names = sys.argv[3:] or [n for n in CASES if n not in known]
    if names[0] == "--menus":
        first, count = int(names[1]), int(names[2])
        CASES.update({f"menu {i}": menu_case(i) for i in range(first, first + count)})
        names = [f"menu {i}" for i in range(first, first + count)]
    bad = 0
    with ThreadPoolExecutor(6) as pool: found = list(pool.map(lambda n: check(n, shells), names))
    for name, out in zip(names, found):
        # On a busy machine a step can take longer than the wait. A real difference stays.
        if out: out = check(name, shells, 1.2)
        if out:
            bad += 1
            print(f"{name}: differs")
            print("\n".join(out))
    print(f"{len(names)} cases, {bad} differ")
    return bad > 0

if __name__ == "__main__": sys.exit(main())
