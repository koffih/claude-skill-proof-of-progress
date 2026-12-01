import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(HERE, "scripts", "progress.py")
TMP = tempfile.mkdtemp()
ENV = {**os.environ, "PROGRESS_HOME": TMP + "/store", "CLAUDE_CONFIG_DIR": TMP + "/cfg", "PROGRESS_LANG": "en",
       "CLAUDE_CODE_SESSION_ID": "s1", "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_SESSION_ATTENDED": "1"}
ENV.pop("PROGRESS_FORCE", None); ENV.pop("PROGRESS_OFF", None)
os.makedirs(TMP + "/cfg")
bad = n = 0


def run(*a, inp=None, rc=0, **env):
    r = subprocess.run([sys.executable, P, *a], input=inp, capture_output=True, text=True, env={**ENV, **env}, cwd=TMP)
    if rc is not None and r.returncode != rc:
        print("  unexpected exit", r.returncode, a, r.stdout, r.stderr)
    return r.stdout + r.stderr if rc else r.stdout


def hook(ev, sid="s1", **k):
    env = k.pop("env", {})
    return run("hook", inp=json.dumps({"hook_event_name": ev, "session_id": sid, "cwd": TMP, **k}), **env)


def check(name, cond, got=""):
    global bad, n
    n += 1
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"\n     got: {got}"))
    bad += not cond


def store(kind, name):
    return json.load(open(f"{TMP}/store/{kind}/{name}.json"))


def shift(sid, seconds):
    """Pretend the last sign of life was that long ago."""
    f = f"{TMP}/store/sessions/{sid}.json"; d = json.load(open(f)); d["last"] -= seconds; json.dump(d, open(f, "w"))


out = hook("SessionStart")
check("session start injects the rule", "proof-of-progress is on" in out and len(out) < 2500, out)
hook("UserPromptSubmit")
o = [hook("PostToolUse", tool_name="Bash") for _ in range(7)]
check("undeclared work: one reminder, at the sixth action", [bool(x) for x in o] == [False] * 5 + [True, False], o)
shift("s1", 60)
check("undeclared work is shown to the user", "undeclared work" in hook("Stop"))
hook("UserPromptSubmit"); hook("PostToolUse"); shift("s1", 120)
hook("PostToolUse")
out = run("start", "Pay page", "-t", "L: build the form [AC1]", "-t", "write tests", "-t", "S: deploy")
check("start lists three tasks, first one running", "0/3 tasks" in out and "▶ T1" in out, out)
w = store("works", "pay-page")
check("work done before declaring is counted", 115 < w["active"] < 130, w["active"])
check("a first estimate is a range and says it is wide", "left about" in out and "8 in 10" in out and "wide" in out, out)
hook("PostToolUse"); shift("s1", 600); hook("PostToolUse")
w = store("works", "pay-page")
check("time inside a turn is active", 700 < w["active"] < 735, w["active"])
check("time lands on the running task", 590 < w["tasks"][0]["active"] < 615, w["tasks"][0])
hook("Stop"); shift("s1", 7200); hook("UserPromptSubmit")
check("waiting for the user is excluded", abs(store("works", "pay-page")["active"] - w["active"]) < 5)
hook("Stop", background_tasks=[{"type": "shell", "status": "running"}]); shift("s1", 900); hook("UserPromptSubmit", prompt="<task-notification> finished")
check("background work is counted", 880 < store("works", "pay-page")["active"] - w["active"] < 920)
shift("s1", 90000); hook("PostToolUse")
check("a dead night is capped", store("works", "pay-page")["active"] - w["active"] < 900 + 1900)
out = run("done", "T1")
check("percent is weighted: L of L+M+S is 57 %", "57 %" in out and "1/3" in out, out)
check("the next task starts by itself", "write tests" in out, out)
out = run("add", "fix the footer")
check("scope added is shown, not hidden", "+1 added" in out and "1/4" in out and "44 %" in out, out)
out = run("wait", "T3", "--reason", "server password")
check("what waits on the user is named", "waiting on you: server password" in out, out)
shift("s1", 60); run("done", "T2"); out = run("drop", "T4", "--reason", "not wanted")
check("dropped task leaves the count", "2/3" in out, out)
check("only a waiting task left: no time is promised", "nothing can move" in out and "left about" not in out, out)
out = run("close", rc=1)
check("close refuses open tasks", "open tasks: T3" in out, out)
out = run("done", "T3"); check("all done is not closed", "100 %" in out and "to close" in out, out)
run("close"); out = hook("Stop")
check("the end is shown once", "work finished" in out, out)
check("history recorded", len(open(TMP + "/store/history.jsonl").readlines()) == 1)
hook("UserPromptSubmit"); check("then silence", hook("Stop") == "")

run("start", "Second", "-t", "a", "-t", "b", "-t", "c")
o = [hook("PostToolUse") for _ in range(26)]
check("a stale gauge is reminded once", sum(map(bool, o)) == 1, o)
check("subagent calls do not trigger reminders", not any(hook("PostToolUse", agent_id="x") for _ in range(30)))
before = store("works", "second")["updated"]
check("stop shows the gauge even without an update", "0/3 tasks" in json.loads(hook("Stop"))["systemMessage"])

# proofs
out = run("start", "Nowhere", "-t", "a", "--proof", TMP + "/nowhere", rc=1, CLAUDE_CODE_SESSION_ID="s2"); check("S7 start refuses a missing proof folder", "acceptance.md" in out, out)
pd = TMP + "/proj/.proof"; os.makedirs(pd); open(pd + "/acceptance.md", "w").write("# x\n\n## Criteria\n\n- AC1 :: a thing can be seen :: unit :: run: false\n")
open(pd + "/receipts.jsonl", "w").write(json.dumps({"id": "AC1", "kind": "run", "exit": 1}) + "\n")
run("start", "Proved", "-t", "x [AC1]", "-t", "y", "--proof", TMP + "/proj", CLAUDE_CODE_SESSION_ID="s2")
out = run("done", "T1", CLAUDE_CODE_SESSION_ID="s2"); check("done with a failing proof is not proven", "0 proven" in out, out)
open(pd + "/receipts.jsonl", "a").write(json.dumps({"id": "AC1", "kind": "run", "exit": 0, "suspect": []}) + "\n")
out = run("show", CLAUDE_CODE_SESSION_ID="s2"); check("proven once the receipt passes", "1 proven" in out, out)
out = run("done", "T2", CLAUDE_CODE_SESSION_ID="s2"); check("100 % without verdict says so", "final proof missing" in out, out)
if os.path.isfile(os.path.expanduser("~/.claude/skills/proof-of-done/scripts/proof.py")):
    out = run("close", rc=1, CLAUDE_CODE_SESSION_ID="s2"); check("close refuses an unproven verdict", "NOT DONE" in out, out)

# ten works measured here recalibrate
for i in range(10):
    e = {"CLAUDE_CODE_SESSION_ID": f"c{i}"}
    run("start", f"W{i}", "-t", "a", "-t", "b", **e); hook("UserPromptSubmit", sid=f"c{i}"); shift(f"c{i}", 300); run("done", "T1", **e); shift(f"c{i}", 300); run("done", "T2", **e); run("close", **e)
check("ten measured works write their own calibration", os.path.exists(TMP + "/store/calibration.json"))

# tasks ticked after the fact
e = {"CLAUDE_CODE_SESSION_ID": "late"}
run("start", "Late", *sum((["-t", x] for x in "abcdef"), []), **e); one = store("works", "late")["p0"]
run("done", "T1", "T2", "T3", **e); w = store("works", "late")
os.remove(TMP + "/store/calibration.json")
import importlib.util
sp = importlib.util.spec_from_file_location("pg", P); os.environ["PROGRESS_HOME"] = TMP + "/store"; pg = importlib.util.module_from_spec(sp); sp.loader.exec_module(pg)
check("tasks ticked after the fact do not shrink the forecast to nothing", pg.estimate(w)[0] > 4, (one, pg.estimate(w)))
n0 = len(open(TMP + "/store/history.jsonl").readlines()); run("done", "T4", "T5", "T6", **e); run("close", **e)
check("and do not enter the history", len(open(TMP + "/store/history.jsonl").readlines()) == n0)

# ---- regressions from the independent check
import time, fcntl
def fresh(sid, *tasks):
    e = {"CLAUDE_CODE_SESSION_ID": sid}; hook("UserPromptSubmit", sid=sid)
    run("start", sid, *sum((["-t", x] for x in tasks or "ab"), []), **e); return e
act = lambda wid: store("works", wid)["active"]
e = fresh("ask")
for _ in range(3):
    hook("PreToolUse", sid="ask", tool_name="AskUserQuestion"); shift("ask", 1680); hook("PostToolUse", sid="ask", tool_name="AskUserQuestion")
check("B3 questions inside a turn are not work", act("ask") < 5, act("ask"))
hook("PermissionRequest", sid="ask"); shift("ask", 1500); hook("PostToolUse", sid="ask"); check("B3 permission prompts are not work", act("ask") < 5, act("ask"))
for _ in range(5):
    hook("Stop", sid="ask", background_tasks=[{"type": "shell", "status": "running"}]); shift("ask", 3300); hook("UserPromptSubmit", sid="ask", prompt="hello")
check("B3 a server left running is not work", act("ask") < 5, act("ask"))
hook("Stop", sid="ask", background_tasks=[{"type": "subagent", "status": "running"}]); shift("ask", 600); hook("UserPromptSubmit", sid="ask", prompt="hello")
check("B3 subagents at work are counted", 590 < act("ask") < 615, act("ask"))

e = fresh("par"); out = run("start", "Sub", "-t", "x", rc=1, **e); check("B5 a second start is refused", "already follows par" in out, out)
run("start", "Sub", "-t", "x", "--replace", **e); run("use", "par", **e); check("B5 and the first work can come back", "1/2" in run("done", "T1", **e))
check("B5 ticks go to the right work", store("works", "par")["tasks"][0]["state"] == "done" and store("works", "sub")["tasks"][0]["state"] == "doing")

e = fresh("idle"); shift("idle", 120); run("done", "T1", **e); shift("idle", 120); run("done", "T2", **e)
for _ in range(6):
    hook("UserPromptSubmit", sid="idle"); shift("idle", 1200); hook("PostToolUse", sid="idle"); hook("Stop", sid="idle")
check("S1 unrelated turns after the last task are not charged", act("idle") < 250, act("idle"))
k = len(open(TMP + "/store/history.jsonl").readlines()); run("close", **e); run("close", "--work", "idle", rc=1, **e); run("close", "--work", "idle", rc=1, **e)
check("S2 closing three times records once", len(open(TMP + "/store/history.jsonl").readlines()) == k + 1)
check("S2 a closed work refuses tasks", "is closed" in run("add", "z", "--work", "idle", rc=1, **e))
e = fresh("sh1"); run("use", "sh1", CLAUDE_CODE_SESSION_ID="sh2"); run("close", "--force", "x", **e)
o = [hook("UserPromptSubmit", sid="sh2") + hook("Stop", sid="sh2") for _ in range(3)]
check("S3 a work closed elsewhere is not repeated every turn", sum(map(bool, o)) <= 1, o)

e = fresh("den"); hook("PermissionRequest", sid="den"); hook("PostToolUse", sid="den", agent_id="x"); shift("den", 600); hook("PostToolUse", sid="den", agent_id="x")
check("M4 subagents working after a denied prompt are counted", 590 < act("den") < 615, act("den"))
open(TMP + "/store/sessions/nul.json", "w").write("null"); check("M9 a null session file is harmless", hook("UserPromptSubmit", sid="nul") + hook("Stop", sid="nul") == "")
check("M3 the backtest keeps reading the whole past", len(pg.history(everything=True)) >= 10)
check("M2 a factor learned on few works stays near 1", pg.clamp(.5, 11) > .8 and pg.clamp(.5, 1000) < .52)
# M1: a task added while the verdict is being computed
eng = TMP + "/eng.py"; open(eng, "w").write("import time; time.sleep(2); print('VERDICT: DONE')")
e = {"CLAUDE_CODE_SESSION_ID": "late2"}; run("start", "Race", "-t", "a", "--proof", TMP + "/proj", **e); run("done", "T1", **e)
pc = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {HERE + '/scripts'!r}); import progress as p; p.proof_engine = lambda: {eng!r}; sys.argv = ['progress.py', 'close']; p.main()"], env={**ENV, **e}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1); run("add", "late task", **e); out = pc.communicate()[0]
check("M1 a task added during close keeps the work open", pc.returncode == 1 and "T2" in out and not store("works", "race").get("closed"), out)

def six(sid, batch):
    e = fresh(sid, *"abcdef")
    if batch:
        shift(sid, 1800); run("done", "T1", "T2", "T3", **e)
    else:
        for i in (1, 2, 3):
            shift(sid, 600); run("done", f"T{i}", **e)
    return pg.estimate(store("works", sid))[0]
x, y = six("bat", True), six("one", False)
check("S4 ticking in a batch or one by one gives the same forecast", abs(x / y - 1) < .1, (x, y))
open(TMP + "/store/works/bad.json", "w").write('{"id": "x"}')
check("S6 a broken work file does not silence the others", "proof-of-progress is on" in hook("SessionStart", sid="s7") and "Open works" in hook("SessionStart", sid="s7"))
os.remove(TMP + "/store/works/bad.json")
check("S6 gauge survives an ASCII terminal", "tasks" in hook("Stop", sid="one", env={"PYTHONIOENCODING": "ascii"}))

lf = open(TMP + "/store/.lock", "w"); fcntl.flock(lf, fcntl.LOCK_EX); q = time.time()
out = hook("PostToolUse", sid="one"); g1 = time.time() - q; out = hook("Stop", sid="one"); lf.close()
check("B2 a held lock costs about a second, not the session", g1 < 2 and time.time() - q < 4, g1)
check("B2 and the gauge is still shown", "3/6" in out, out)
check("B2 and it is logged", "Busy" in open(TMP + "/store/errors.log").read())

# B1: the installed command, script gone
run("hooks"); cmd = json.load(open(TMP + "/cfg/settings.json"))["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]; run("hooks", "--remove")
gone = cmd.replace(os.path.basename(HERE), "gone"); rr = subprocess.run(["bash", "-c", gone], input="{}", capture_output=True, text=True)
check("B1 script gone: exit 0 and silence", gone != cmd and rr.returncode == 0 and not rr.stdout + rr.stderr, (rr.returncode, rr.stderr))
rr = subprocess.run(["sh", "-c", cmd], input="{{", capture_output=True, text=True, env=ENV); check("B1 the live command runs under sh", rr.returncode == 0, rr.stderr)

# B4: a job exactly on pace, 8 tasks of 3.5 min, calibration as measured on real works
json.dump({"start": .62, "start50": .62, "mid": .95, "mid50": .5}, open(TMP + "/store/calibration.json", "w"))
jobs = []
for k in range(8):
    jobs.append(pg.estimate({"tasks": [dict(size="M", state="done" if i < k else "doing" if i == k else "todo", active=210.0 * (i < k)) for i in range(8)], "w0": 8, "active": 210.0 * k}))
check("B4 on pace, the time left never rises", all(b <= a * 1.05 for a, b in zip([j[1] for j in jobs], [j[1] for j in jobs][1:])) and all(b <= a * 1.1 for a, b in zip([j[0] for j in jobs], [j[0] for j in jobs][1:])), jobs)
check("B4 halfway the bound is within 3 times the truth (14 min)", 7 < jobs[4][0] < 28 and jobs[4][1] < 42, jobs[4])
os.remove(TMP + "/store/calibration.json")

# two sessions
run("start", "Third", "-t", "a", CLAUDE_CODE_SESSION_ID="s3")
check("sessions do not mix", "Second" in hook("Stop") and "Third" in hook("Stop", sid="s3"))

# forecast
sys.path.insert(0, HERE + "/scripts"); os.environ["PROGRESS_HOME"] = TMP + "/store"
import progress as g
p = dict(g.PRIOR, growth=[1.0], n=0)
a, b = g.forecast(p, 0, 0, 0, [1] * 8); c, d = g.forecast(p, 4, 4, 16, [1] * 4)
check("the range narrows with evidence", d / c < b / a, (a, b, c, d))
e, f = g.forecast(p, 4, 4, 160, [1] * 4); check("a slow work forecasts longer", e > 3 * c, (c, e))
x, _ = g.forecast(p, 0, 0, 5, [], [(1, 5)]); y, _ = g.forecast(p, 0, 0, 200, [], [(1, 200)])
check("a task that drags on raises its own estimate, never zero", y > x > 0, (x, y))
check("more tasks, more time", g.forecast(p, 0, 0, 0, [1] * 20)[0] > a)
check("no task left, no time left", g.forecast(p, 3, 3, 9, []) == (0.0, 0.0))

json.dump({"start": .6, "mid": 4.4, "start50": .6, "mid50": 2.4}, open(TMP + "/store/calibration.json", "w"))
fs = [g.correction(i / 20) for i in range(21)]
check("the correction slides, no jump between two tasks", all(y / x < 1.3 for x, y in zip(fs, fs[1:])) and abs(fs[0] - .6) < 1e-9 and abs(fs[-1] - 4.4) < 1e-9, fs)
os.remove(TMP + "/store/calibration.json")

# gates
for env in ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, {"PROGRESS_OFF": "1"}, {"CLAUDE_CODE_SESSION_ATTENDED": "0"}):
    check(f"silent under {env}", hook("SessionStart", sid="s9", env=env) == "" and not os.path.exists(TMP + "/store/sessions/s9.json"))
check("broken input never breaks the session", run("hook", inp="{{{") == "")
check("and is not swallowed", "JSONDecodeError" in open(TMP + "/store/errors.log").read())
open(TMP + "/store/sessions/s4.json", "w").write("garbage"); check("corrupt session file survives", hook("Stop", sid="s4") == "")
check("French gauge", "tâches" in run("show", PROGRESS_LANG="fr") and "reste environ" in run("show", PROGRESS_LANG="fr"))

# settings
sf = TMP + "/cfg/settings.json"
orig = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}
json.dump(orig, open(sf, "w")); os.chmod(sf, 0o640)
run("hooks"); one = open(sf).read(); run("hooks")
check("install twice equals once", open(sf).read() == one and one.count("progress.py") == 14, one)
check("other hooks and file mode kept", "echo mine" in one and os.stat(sf).st_mode & 0o777 == 0o640)
run("hooks", "--remove"); check("remove restores the file", json.load(open(sf)) == orig, open(sf).read())
open(sf, "w").write("{bad"); out = run("hooks", rc=1); check("invalid settings are not touched", open(sf).read() == "{bad")
print(f"{n - bad} passed, {bad} failed")
sys.exit(bad > 0)
