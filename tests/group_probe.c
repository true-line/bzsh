/* Which step of starting a job fails, how often, and whether trying again helps.
 * usage: group_probe MODE ROUNDS   MODE 0: parent and child both call setpgid. 1: only the child.
 * 2: only the parent, and the child waits for it. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

struct note { int step, err, tries; };

int main(int argc, char **argv) {
    int mode = atoi(argv[1]), rounds = atoi(argv[2]);
    (void)argc;
    int m = posix_openpt(O_RDWR | O_NOCTTY);
    grantpt(m);
    unlockpt(m);
    if (fork() != 0) { int s; wait(&s); return WEXITSTATUS(s); }
    setsid();
    int tty = open(ptsname(m), O_RDWR);
    ioctl(tty, TIOCSCTTY, 0);
    sigset_t all, old;
    sigfillset(&all);
    int bad[3] = {0}, stuck = 0, most = 0, last = 0;
    for (int i = 0; i < rounds; ++i) {
        int p[2], go[2];
        if (pipe(p) != 0 || pipe(go) != 0) return 1;
        fcntl(p[1], F_SETFD, FD_CLOEXEC);
        sigprocmask(SIG_SETMASK, &all, &old);
        int pid = fork();
        if (pid == 0) {
            struct note n = {0, 0, 0};
            char c;
            if (mode == 2) { close(go[1]); if (read(go[0], &c, 1) < 0) _exit(1); }
            for (;; ++n.tries) {
                int step = 0;
                if (mode != 2 && setpgid(0, 0) != 0) step = 1;
                else if (tcsetpgrp(tty, getpid()) != 0) step = 2;
                if (step == 0) break;
                if (n.step == 0) { n.step = step; n.err = errno; }
                if (n.tries == 1000) break;
                usleep(10);
            }
            if (n.step && write(p[1], &n, sizeof n) < 0) _exit(1);
            sigprocmask(SIG_SETMASK, &old, NULL);
            execl("/usr/bin/true", "true", (char *)NULL);
            _exit(1);
        }
        if (mode != 1) setpgid(pid, pid);
        close(go[1]);
        close(go[0]);
        close(p[1]);
        struct note n;
        if (read(p[0], &n, sizeof n) == (ssize_t)sizeof n) {
            bad[n.step]++;
            last = n.err;
            if (n.tries == 1000) stuck++;
            if (n.tries > most) most = n.tries;
        }
        close(p[0]);
        int s;
        while (waitpid(pid, &s, 0) < 0 && errno == EINTR) {}
        tcsetpgrp(tty, getpgrp());
        sigprocmask(SIG_SETMASK, &old, NULL);
    }
    printf("mode %d: %d rounds, setpgid failed %d, tcsetpgrp failed %d (%s), never worked %d, most tries %d\n", mode, rounds,
           bad[1], bad[2], last ? strerror(last) : "-", stuck, most);
    return 0;
}
