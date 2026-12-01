"""Drive a real interactive Claude Code in a pseudo-terminal; print what the screen showed."""
import os, pty, re, select, signal, sys, time, fcntl, struct, termios
prompt, limit, want, cwd = sys.argv[1], int(sys.argv[2]), re.compile(sys.argv[3]), sys.argv[4]
env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "PROGRESS")) or k == "CLAUDE_CONFIG_DIR"}
pid, fd = pty.fork()
if pid == 0:
    os.chdir(cwd)
    os.execvpe("claude", ["claude", "--model", "haiku", "--allowedTools", "Bash", "Write", "Read"], {**env, "TERM": "xterm-256color", "PROGRESS_HOME": cwd + "/.store", "PROGRESS_LANG": "fr"})
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 220, 0, 0))
buf, sent, t0, last, hit, trusted, plain, asked, moved = "", 0, time.time(), time.time(), None, False, "", 0, 0
while time.time() - t0 < limit:
    if select.select([fd], [], [], 0.5)[0]:
        try:
            buf += os.read(fd, 65536).decode("utf8", "replace")
        except OSError:
            break
        last = time.time()
    # cursor moves replace spaces on screen
    plain = re.sub(r"\x1b\[\d*C", " ", buf); plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07", "", plain)
    if not trusted and "trustthisfolder" in plain.replace(" ", ""):      # the empty folder made by the test
        if not asked:
            asked = time.time()
        elif moved and "❯Yes" in plain.replace(" ", "") and time.time() - moved > 2:
            trusted = True; t0 = time.time(); os.write(fd, b"\r")
        elif not moved and time.time() - asked > 3:
            moved = time.time(); os.write(fd, b"\x1b[B")
        continue
    if sent == 0 and time.time() - t0 > 12:
        os.write(fd, prompt.encode()); sent = time.time()
    elif sent and sent > 0 and time.time() - sent > 2:
        os.write(fd, b"\r"); sent = -1
    if sent == -1 and want.search(plain):
        hit = want.search(plain); time.sleep(1); break
os.write(fd, b"\x03"); time.sleep(.5); os.write(fd, b"\x03"); time.sleep(1)
try: os.kill(pid, signal.SIGTERM)
except OSError: pass
if hit:
    i = hit.start(); print(plain[max(0, i - 200):i + 400])
else:
    print("NOT SEEN\n" + plain[-3000:])
sys.exit(0 if hit else 1)
