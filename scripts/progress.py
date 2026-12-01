#!/usr/bin/env python3
"""proof-of-progress: where the work stands, computed and shown every turn.

The agent declares tasks. This script counts, measures active time (time spent
waiting for the user is excluded), forecasts what is left as a range learned
from past works, and prints the gauge from a Stop hook so that it appears even
when the agent forgets. Standard library only, Python 3.8+.
"""
import argparse, bisect, contextlib, fcntl, glob, json, math, os, random, re, shutil, statistics as st, subprocess, sys, time
from datetime import datetime

HOME = os.path.expanduser(os.environ.get("PROGRESS_HOME", "~/.claude/progress"))
SIZES = {"S": 0.5, "M": 1.0, "L": 2.0, "XL": 4.0}
# Prior: active minutes per M task, from 108 real agent works (median 3.5, log-sd 1.24).
PRIOR = {"mu": math.log(3.5), "tau": 1.24, "sigma": 0.9, "n": 10}
GROWTH = [1.0] * 7 + [1.2, 1.4, 1.8]     # final task count / first task count
GAP_CAP = 30 * 60                        # a longer silence inside a turn is not work
BG_CAP = 60 * 60                         # same, while background tasks are running
MIN_TASK = 20                            # seconds; below, a finished task was not measured
OWN_ENOUGH = 10
NAG_UNDECLARED, NAG_STALE = 6, 25        # tool calls before reminding the agent
MARK = "proof-of-progress"

TXT = {
 "fr": dict(tasks="tâches", proven="prouvée(s)", proven1="prouvée", declared="déclarées sans preuve", active="actif", left="reste", about="environ",
            p80="8 chances sur 10 sous", added="ajoutée(s) en route", waiting="en attente de", you="vous", now="en cours", done="terminé",
            none="aucune tâche", first="estimation initiale, large", undecl="chantier non déclaré", acts="actions", blocked="rien ne peut avancer sans réponse",
            state=dict(todo="à faire", doing="en cours", done="fait", waiting="en attente", dropped="abandonnée"), fin="chantier terminé",
            planned="prévu au départ", verdict="preuve finale", nothing="tâches finies, preuve finale manquante", closed="tâches finies, chantier à clore"),
 "en": dict(tasks="tasks", proven="proven", proven1="proven", declared="declared, no proof", active="active", left="left", about="about",
            p80="8 in 10 chance under", added="added on the way", waiting="waiting on", you="you", now="now", done="finished",
            none="no task", first="first estimate, wide", undecl="undeclared work", acts="actions", blocked="nothing can move without an answer",
            state=dict(todo="to do", doing="doing", done="done", waiting="waiting", dropped="dropped"), fin="work finished",
            planned="planned at start", verdict="final proof", nothing="tasks finished, final proof missing", closed="tasks finished, work to close"),
}


# ---------------------------------------------------------------- store

def path(*p):
    return os.path.join(HOME, *p)


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{os.getpid()}.tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


class Busy(Exception):
    pass


@contextlib.contextmanager
def locked(wait=8.0):
    """Never held during anything slow; never waited for long."""
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    with open(path(".lock"), "w") as f:
        end = time.time() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > end:
                    raise Busy("the store is locked by another process")
                time.sleep(0.03)
        yield


def lang():
    l = os.environ.get("PROGRESS_LANG") or load(path("config.json"), {}).get("lang") or os.environ.get("LANG", "en")
    return "fr" if l.lower().startswith("fr") else "en"


def t():
    return TXT[lang()]


def safe(s):
    return re.sub(r"[^A-Za-z0-9_-]", "", s or "")


def sess_path(sid):
    return path("sessions", safe(sid) + ".json")


def session(sid):
    s = load(sess_path(sid), {}) if safe(sid) else {}
    return s if isinstance(s, dict) else {}


def work_path(wid):
    return path("works", safe(wid) + ".json")


def valid(w):
    return isinstance(w, dict) and all(k in w for k in ("id", "title", "created", "active", "tasks", "cwd"))


def works():
    out = [load(f) for f in glob.glob(path("works", "*.json"))]
    return sorted((w for w in out if valid(w)), key=lambda w: w["created"])


def my_sid():
    return os.environ.get("CLAUDE_CODE_SESSION_ID", "")


def current(wid=None):
    wid = wid or session(my_sid()).get("work")
    w = load(work_path(wid)) if wid else None
    if not valid(w):
        sys.exit("no work bound to this session: `progress.py start \"title\" -t \"task\" ...`, or `progress.py use ID`")
    return w


# ---------------------------------------------------------------- numbers

def live(w):
    return [x for x in w["tasks"] if x["state"] != "dropped"]


def weight(x):
    return SIZES[x["size"]]


def dur(minutes):
    m = int(round(minutes))
    if minutes < 1:
        return "< 1 min"
    if m < 60:
        return f"{m} min"
    if m >= 48 * 60:
        return f"{m // 1440} {'j' if lang() == 'fr' else 'd'} {m % 1440 // 60} h"
    return f"{m // 60} h {m % 60:02d}"


def coarse(m):
    """Round a forecast: false precision is a lie."""
    step = 1 if m < 10 else 5 if m < 60 else 15 if m < 240 else 60
    return max(1, round(m / step) * step)


def history(everything=False):
    out = []
    try:
        for line in open(path("history.jsonl"), encoding="utf-8"):
            with contextlib.suppress(ValueError):
                out.append(json.loads(line))
    except OSError:
        pass
    out = [h for h in out if h.get("active", 0) > 0.5 and h.get("w1", 0) > 0]
    own = [h for h in out if not str(h.get("id", "")).startswith("proof:")]
    return own if len(own) >= OWN_ENOUGH and not everything else out    # enough works measured task by task: they replace the imported ones


def params(hist):
    xs = [math.log(h["active"] / h["w1"]) for h in hist]
    n, k = len(xs), PRIOR["n"]
    if n < 3:
        return dict(PRIOR, growth=GROWTH, n=n)
    mu = (n * st.median(xs) + k * PRIOR["mu"]) / (n + k)
    tau = math.sqrt((n * st.pvariance(xs) + k * PRIOR["tau"] ** 2) / (n + k))
    return {"mu": mu, "tau": tau, "sigma": PRIOR["sigma"], "n": n,
            "growth": [max(1.0, h["n1"] / max(1, h["n0"])) for h in hist] + GROWTH}


def forecast(p, done_w, done_n, spent, todo, cur=(), w0=None, draws=1500):
    """Minutes left: (P50, P80). todo: weights not started; cur: (weight, minutes already spent)."""
    if not todo and not cur:
        return 0.0, 0.0
    rnd = random.Random(7)
    mu, tau, s = p["mu"], p["tau"], p["sigma"]
    cur_spent = sum(e for _, e in cur)
    if done_w > 0 and spent - cur_spent > 0:   # this work's own pace, weighed against the past
        v = s * s / done_n + 0.15
        obs = math.log(max(0.2, spent - cur_spent) / done_w)
        post = 1 / (1 / tau ** 2 + 1 / v)
        mu, tau = post * (mu / tau ** 2 + obs / v), math.sqrt(post)
    total_w = done_w + sum(todo) + sum(w for w, _ in cur)
    frac = (sum(todo) + sum(w for w, _ in cur)) / total_w
    out, odds = [], []
    for _ in range(draws):
        d, like, left = rnd.gauss(mu, tau), 1.0, 0.0
        for w, e in cur:
            m = d + math.log(w)
            if e > 0:                          # it has already lasted e: longer runs become likelier
                tail = 0.5 * math.erfc((math.log(e) - m) / (s * math.sqrt(2)))
                like *= max(tail, 1e-12)
                u = 1 - max(tail, 1e-12) * (1 - rnd.random() * 0.9999)
                left += max(0.0, math.exp(m + s * st.NormalDist().inv_cdf(min(max(u, 1e-9), 1 - 1e-9))) - e)
            else:
                left += math.exp(m + s * rnd.gauss(0, 1))
        for w in todo:
            left += w * math.exp(d + s * rnd.gauss(0, 1))
        g = rnd.choice(p["growth"])
        left += (g - 1) * (w0 or total_w) * frac * math.exp(d)
        out.append(left)
        odds.append(like)
    order = sorted(range(draws), key=out.__getitem__)
    tot, acc, res = sum(odds), 0.0, []
    marks = [0.5, 0.8]
    for i in order:
        acc += odds[i]
        while len(res) < 2 and acc >= marks[len(res)] * tot:
            res.append(out[i])
    while len(res) < 2:
        res.append(out[order[-1]])
    return res[0], res[1]


def correction(frac, suffix=""):
    """Calibrated factor, sliding from the start value to the midway value so that the forecast never jumps."""
    c = load(path("calibration.json"), {})
    a, b, f = c.get("start" + suffix, 1.0), c.get("mid" + suffix, 1.0), min(1.0, 2 * frac)
    return a ** (1 - f) * b ** f


def measured(tasks):
    return [x for x in tasks if x["active"] >= MIN_TASK]


def estimate(w):
    L = live(w)
    done = [x for x in L if x["state"] == "done"]
    todo = [weight(x) for x in L if x["state"] in ("todo", "waiting")]
    cur = [(weight(x), x["active"] / 60) for x in L if x["state"] == "doing"]
    seen = measured(done)                # tasks ticked after the fact carry no time: they say nothing about the pace
    p50, p80 = forecast(params(history()), sum(map(weight, seen)), len(seen), sum(x["active"] for x in seen + [y for y in L if y["state"] == "doing"]) / 60, todo, cur, w.get("w0"))
    frac = sum(map(weight, done)) / max(0.01, sum(map(weight, L)))
    p50 *= correction(frac, "50")
    return p50, max(p50, p80 * correction(frac))


# ---------------------------------------------------------------- proofs

def proven_ids(w):
    """Criteria whose last receipt passed. Freshness stays proof-of-done's job: its verdict is asked at close."""
    if not w.get("proof"):
        return set()
    last = {}
    try:
        for line in open(os.path.join(w["proof"], ".proof", "receipts.jsonl"), encoding="utf-8"):
            with contextlib.suppress(ValueError, KeyError):
                r = json.loads(line)
                last[r["id"]] = r
    except OSError:
        pass
    return {i for i, r in last.items() if r["kind"] == "artifact" or (r["kind"] == "run" and r.get("exit") == 0 and not r.get("suspect"))}


def is_proven(x, ids):
    return x["state"] == "done" and bool(x["crit"]) and set(x["crit"]) <= ids


def proof_engine():
    here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    for p in (os.path.join(os.path.dirname(here), "proof-of-done"), os.path.expanduser("~/.claude/skills/proof-of-done")):
        if os.path.isfile(os.path.join(p, "scripts", "proof.py")):
            return os.path.join(p, "scripts", "proof.py")


def verdict(w):
    eng = proof_engine()
    if not w.get("proof"):
        return None
    if not eng or not os.path.isdir(w["proof"]):
        return "NOT DONE (proof-of-done or the proof folder is missing)"
    try:
        r = subprocess.run([sys.executable, eng, "verdict"], cwd=w["proof"], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "NOT DONE (verdict timed out)"
    m = re.search(r"^VERDICT: (.+)$", r.stdout, re.M)
    return m.group(1) if m else "NOT DONE (no verdict)"


# ---------------------------------------------------------------- rendering

def pct(w):
    L = live(w)
    tot = sum(map(weight, L))
    return 0 if not tot else int(100 * sum(weight(x) for x in L if x["state"] == "done") / tot)


def gauge(w, with_now=True):
    T, L = t(), live(w)
    done = [x for x in L if x["state"] == "done"]
    n = pct(w)
    bar = "▰" * (n // 10) + "▱" * (10 - n // 10)
    parts = [f"{w['title']}  {bar} {n} %", f"{len(done)}/{len(L)} {T['tasks']}" if L else T["none"]]
    if w.get("proof"):
        parts.append(f"{sum(is_proven(x, proven_ids(w)) for x in done)} {T['proven']}")
    parts.append(f"{T['active']} {dur(w['active'] / 60)}")
    wait = [x for x in L if x["state"] == "waiting"]
    if w.get("closed"):
        parts.append(T["fin"])
        if w.get("verdict"):
            parts.append(f"{T['verdict']} : {w['verdict']}" if lang() == "fr" else f"{T['verdict']}: {w['verdict']}")
    elif L and len(done) == len(L):
        parts.append(T["nothing"] if w.get("proof") else T["closed"])
    elif L and len(done) + len(wait) == len(L):
        parts.append(T["blocked"])
    elif L:
        a, b = map(coarse, estimate(w))
        parts.append(f"{T['left']} {T['about']} {dur(a)}, {T['p80']} {dur(b)}" + ("" if done else f" ({T['first']})"))
    added = sum(1 for x in L if x.get("added"))
    if added:
        parts.append(f"+{added} {T['added']}")
    lines = [" · ".join(parts)]
    doing = [x for x in L if x["state"] == "doing"]
    col = " : " if lang() == "fr" else ": "
    if with_now and doing and not w.get("closed"):
        lines.append(f"{T['now']}{col}" + "; ".join(x["text"] for x in doing))
    if wait and not w.get("closed"):
        lines.append(f"{T['waiting']} " + "; ".join(f"{T['you'] if x.get('on', 'user') in ('user', 'owner') else x['on']}{col}{x.get('why') or x['text']}" for x in wait))
    return "\n".join(lines)


def table(w):
    T, ids = t(), proven_ids(w)
    mark = {"todo": "○", "doing": "▶", "done": "●", "waiting": "⏸", "dropped": "×"}
    out = [gauge(w, with_now=False), ""]
    for x in w["tasks"]:
        tail = f"  {dur(x['active'] / 60)}" if x["active"] else ""
        if x["state"] == "done":
            tail += f"  [{T['proven1'] if is_proven(x, ids) else (T['declared'] if w.get('proof') else T['state']['done'])}]"
        elif x["state"] != "todo":
            tail += f"  [{T['state'][x['state']]}]"
        out.append(f"  {mark[x['state']]} {x['id']:<4}{x['size']:<3}{x['text']}{tail}" + ("  +" if x.get("added") else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- commands

def new_task(w, spec, added):
    """'text', 'L: text', 'M: text [AC1,AC2]'"""
    m = re.match(r"^\s*(XL|S|M|L)\s*:\s*(.+)$", spec, re.S)
    size, text = (m.group(1), m.group(2)) if m else ("M", spec)
    crit = []
    m = re.search(r"\s*\[([A-Za-z0-9_, -]+)\]\s*$", text)
    if m:
        crit, text = [c.strip() for c in m.group(1).split(",") if c.strip()], text[:m.start()]
    x = {"id": f"T{len(w['tasks']) + 1}", "text": " ".join(text.split()), "size": size, "crit": crit, "state": "todo", "active": 0.0, "added": added}
    w["tasks"].append(x)
    return x


def find(w, tid):
    for x in w["tasks"]:
        if x["id"].lower() == tid.lower():
            return x
    sys.exit(f"no task {tid} in {w['id']}")


def auto_begin(w):
    if not any(x["state"] == "doing" for x in w["tasks"]):
        for x in w["tasks"]:
            if x["state"] == "todo":
                x["state"] = "doing"
                return


def bind(sid, wid):
    s = session(sid)
    s.update(work=wid, since=0, last=s.get("last") or time.time(), on=True)
    if safe(sid):
        save(sess_path(sid), s)


def put(w):
    """Save, and tell the session that the gauge was just refreshed."""
    tick_session(my_sid(), time.time(), w)
    w["updated"] = time.time()
    save(work_path(w["id"]), w)
    s = session(my_sid())
    if s:
        s["since"] = 0
        save(sess_path(my_sid()), s)


def cmd_start(a):
    if a.proof and not os.path.isfile(os.path.join(os.path.expanduser(a.proof), ".proof", "acceptance.md")):
        sys.exit(f"no .proof/acceptance.md in {a.proof}")
    with locked():
        old = load(work_path(session(my_sid()).get("work"))) if session(my_sid()).get("work") else None
        if valid(old) and not old.get("closed") and any(x["state"] != "done" for x in live(old)) and not a.replace:
            sys.exit(f"this session already follows {old['id']} (open tasks). Subagents must not declare works. "
                     f"To add to it: add \"task\". To switch on purpose: start ... --replace (back with: use {old['id']}).")
        base = re.sub(r"[^a-z0-9]+", "-", a.title.lower()).strip("-")[:32].strip("-") or "work"
        wid, i = base, 2
        while os.path.exists(work_path(wid)):
            wid, i = f"{base}-{i}", i + 1
        w = {"id": wid, "title": a.title, "cwd": os.getcwd(), "created": time.time(), "active": 0.0, "tasks": [],
             "proof": os.path.abspath(os.path.expanduser(a.proof)) if a.proof else None}
        s = session(my_sid())
        w["active"] = s.get("carry", 0.0) if s and not s.get("work") else 0.0   # work already done in this turn before declaring
        for spec in a.task:
            new_task(w, spec, False)
        auto_begin(w)
        w["w0"], w["n0"] = sum(map(weight, w["tasks"])), len(w["tasks"])
        w["p0"] = estimate(w)
        if s.get("work") and s["work"] != wid:
            tick_session(my_sid(), time.time())
        bind(my_sid(), wid)
        put(w)
    print(f"work {wid}\n" + table(w))


def mutate(fn):
    def run(a):
        with locked():
            w = current(a.work)
            if w.get("closed"):
                sys.exit(f"{w['id']} is closed: start a new work")
            tick_session(my_sid(), time.time(), w)
            fn(w, a)
            put(w)
        print(gauge(w))
    return run


def do_add(w, a):
    for spec in a.task:
        new_task(w, spec, True)
    auto_begin(w)


def do_begin(w, a):
    for tid in a.ids:
        x = find(w, tid)
        x["state"] = "doing"
        for k in ("on", "why", "done_at"):
            x.pop(k, None)


def do_done(w, a):
    now = time.time()
    for tid in a.ids:
        x = find(w, tid)
        if x["state"] != "done":
            x["state"], x["done_at"] = "done", now
    # tasks ticked together were done during the same stretch: share its time by weight
    group = [x for x in w["tasks"] if x["state"] == "done" and now - x.get("done_at", 0) < 30]
    if len(group) > 1 and any(x["active"] < MIN_TASK for x in group):
        tot, wt = sum(x["active"] for x in group), sum(map(weight, group))
        for x in group:
            x["active"] = tot * weight(x) / wt
    auto_begin(w)


def do_wait(w, a):
    x = find(w, a.id)
    x.update(state="waiting", on=a.on, why=a.reason)
    auto_begin(w)


def do_drop(w, a):
    x = find(w, a.id)
    x.update(state="dropped", why=a.reason)
    auto_begin(w)


def cmd_use(a):
    with locked():
        w = load(work_path(a.id))
        if not w:
            sys.exit(f"no work {a.id}")
        tick_session(my_sid(), time.time())
        bind(my_sid(), w["id"])
    print(gauge(w))


def cmd_show(a):
    print(table(current(a.work)))


def cmd_list(a):
    for w in works():
        if a.all or not w.get("closed"):
            print(f"[{w['id']}]\n{gauge(w)}\n")


def steps_of(L):
    out, cum = [], 0.0
    for x in sorted((x for x in L if x.get("done_at")), key=lambda x: x["done_at"]):
        cum += x["active"] / 60
        out.append([weight(x), round(cum, 3), round(x["active"] / 60, 3)])
    return out


def cmd_close(a):
    with locked():
        w = current(a.work)
        if w.get("closed"):
            sys.exit(f"{w['id']} is already closed")
        tick_session(my_sid(), time.time(), w)
        put(w)
        left = [x["id"] for x in live(w) if x["state"] != "done"]
    if left and not a.force:
        sys.exit(f"open tasks: {', '.join(left)}. Finish or drop them, or close with --force \"reason\".")
    v = verdict(w)                           # slow: outside the lock
    if v and not v.startswith("DONE") and not a.force:
        sys.exit(f"proof verdict is {v}: the work is not closed. Prove it, or close with --force \"reason\".")
    with locked():
        w = current(w["id"])
        if w.get("closed"):
            sys.exit(f"{w['id']} is already closed")
        late = [x["id"] for x in live(w) if x["state"] != "done"]
        if late and not a.force:             # added while the verdict was being computed
            sys.exit(f"open tasks: {', '.join(late)}. Finish or drop them, or close with --force \"reason\".")
        L = [x for x in live(w) if x["state"] == "done"]
        w.update(closed=time.time(), verdict=v, forced=a.force)
        w["updated"] = time.time()
        save(work_path(w["id"]), w)
        if not a.force and L and w["active"] > 30 and sum(map(weight, measured(L))) >= 0.67 * sum(map(weight, L)):
            h = {"id": w["id"], "at": w["created"], "active": round(w["active"] / 60, 2), "n0": w["n0"], "n1": len(L), "w0": w["w0"],
                 "w1": sum(map(weight, L)), "steps": steps_of(L), "p0": w.get("p0")}
            with open(path("history.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(h, ensure_ascii=False) + "\n")
        s = session(my_sid())
        if s.get("work") == w["id"]:
            s.update(work=None, final=w["id"], carry=0.0, calls=0)
            save(sess_path(my_sid()), s)
    H = history()
    if len(H) >= OWN_ENOUGH and not any(str(h.get("id", "")).startswith("proof:") for h in H):
        calibrate(H[-200:], write=True)
    print(table(w))


def cmd_accuracy(_):
    H = [h for h in history() if h.get("p0")]
    print(f"{len(history())} past works, {len(H)} with a recorded forecast")
    if H:
        print(f"under the P80 bound: {sum(h['active'] <= h['p0'][1] for h in H)}/{len(H)}; median actual/P50: {st.median(h['active'] / max(.1, h['p0'][0]) for h in H):.2f}")


# ---------------------------------------------------------------- learning from the past

def iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def cmd_import(a):
    """Past proof-of-done contracts become history; active time comes from the transcript of the session that froze them."""
    W = []
    roots = [os.path.expanduser(r) for r in a.roots]
    for root in roots:
        depth = root.rstrip("/").count("/")
        for d, sub, files in os.walk(root):
            if d.count("/") - depth >= a.depth:
                sub[:] = []
            sub[:] = [x for x in sub if x not in ("node_modules", ".git", ".cache", "venv", ".venv")]
            if os.path.basename(d) != ".proof" or "contract-log.md" not in files or "receipts.jsonl" not in files:
                continue
            m = re.search(r"^- (\S+) frozen, (\d+)", open(os.path.join(d, "contract-log.md"), encoding="utf-8", errors="replace").read(), re.M)
            rc = []
            for l in open(os.path.join(d, "receipts.jsonl"), encoding="utf-8", errors="replace"):
                with contextlib.suppress(ValueError):
                    rc.append(json.loads(l))
            if m and rc:
                first = {}
                for r in rc:
                    if r.get("exit") == 0 or r.get("kind") == "artifact":
                        first.setdefault(r["id"], iso(r["at"]))
                W.append(dict(d=d, t0=iso(m[1]), n0=int(m[2]), n1=len({r["id"] for r in rc}), t1=max(iso(r["at"]) for r in rc), first=sorted(first.values())))
    W.sort(key=lambda w: w["t0"])
    if not W:
        sys.exit("no past contract found")
    starts, out = [w["t0"] for w in W], {}
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        if os.path.getmtime(f) < starts[0]:
            continue
        E, frz = [], []
        for l in open(f, errors="replace"):
            m = re.search(r'"timestamp":"([^"]+)"', l)
            if not m or ('"type":"user"' not in l and '"type":"assistant"' not in l):
                continue
            x = iso(m[1])
            human = '"type":"user"' in l[:600] and '"tool_result"' not in l and '"isMeta":true' not in l and "<task-notification>" not in l
            E.append((x, human))
            if '"tool_result"' in l and "frozen" in l:
                frz.append(x)
        E.sort()
        for x in frz:
            for i in range(bisect.bisect_left(starts, x - 120), bisect.bisect_right(starts, x + 2)):
                if i in out:
                    continue
                w = W[i]

                def act(b):
                    s = 0
                    for (p, _), (q, h) in zip(E, E[1:]):
                        if not h and q > w["t0"] and p < b:
                            s += min(min(q, b) - max(p, w["t0"]), GAP_CAP)
                    return round(s / 60, 2)
                n1 = max(w["n1"], w["n0"])
                out[i] = {"id": "proof:" + w["d"], "at": w["t0"], "active": act(w["t1"]), "n0": w["n0"], "w0": w["n0"], "n1": n1, "w1": n1,
                          "steps": [[1, act(x)] for x in w["first"]]}
    with locked():
        keep = [h for h in history(everything=True) if not str(h.get("id", "")).startswith("proof:")]
        rows = [out[i] for i in sorted(out)] + keep
        with open(path("history.jsonl.tmp"), "w", encoding="utf-8") as f:
            f.writelines(json.dumps(h, ensure_ascii=False) + "\n" for h in rows)
        os.replace(path("history.jsonl.tmp"), path("history.jsonl"))
    print(f"{len(out)} of {len(W)} past works imported, {len(history())} usable")
    calibrate(history(), write=True)


def replay(h, p):
    """Forecast versus truth for one past work, at the start and at midway."""
    n0, n1 = int(h["n0"]), int(h["n1"])
    r = {"start": (forecast(p, 0, 0, 0, [h["w0"] / n0] * n0, w0=h["w0"], draws=600), h["active"])}
    # midway: only works whose tasks were measured one by one, the rule the gauge itself follows
    cum = [x[1] for x in h["steps"]]
    own = [b - a for a, b in zip([0.0] + cum, cum)]
    unit = h["w1"] / n1
    for k, e in enumerate(cum, 1):
        if k * 2 >= n1 and k < n1 and h["active"] - e > 0.5:
            good = [t_ for t_ in own[:k] if t_ * 60 >= MIN_TASK]
            if len(good) >= max(2, 0.67 * k):
                r["mid"] = (forecast(p, len(good) * unit, len(good), sum(good), [unit] * (n1 - k), w0=h["w1"], draws=600), h["active"] - e)
            break
    return r


def q80(xs):
    """Conformal 80 percent order statistic."""
    xs = sorted(xs)
    return xs[min(len(xs) - 1, math.ceil(0.8 * (len(xs) + 1)) - 1)]


def clamp(x, n):
    """Bounded, and pulled toward 1 when learned on few works."""
    return round(min(6.0, max(0.5, x)) ** (n / (n + 30)), 3)


def calibrate(hist, write=False):
    rows = {"start": [], "mid": []}
    for i, h in enumerate(hist):
        for k, v in replay(h, params(hist[:i] + hist[i + 1:])).items():
            rows[k].append(v)
    cal = {}
    for k, v in rows.items():
        if len(v) >= 10:
            cal[k] = clamp(q80([y / max(.1, f[1]) for f, y in v]), len(v))
            cal[k + "50"] = clamp(st.median(y / max(.1, f[0]) for f, y in v), len(v))
    if write:
        save(path("calibration.json"), dict(cal, n=len(hist)))
    return rows, cal


def cmd_backtest(a):
    H = sorted(history(everything=True), key=lambda h: h.get("at", 0))
    if len(H) < 20:
        sys.exit(f"only {len(H)} past works: not enough to test anything")
    ok = len(H) >= a.min_works
    print(f"{len(H)} past works (need {a.min_works})")
    rows, _ = calibrate(H)
    for k, v in rows.items():
        if len(v) < 10:
            print(f"  {k}: {len(v)} cases, too few")
            continue
        r = [y / max(.1, f[1]) for f, y in v]
        cov = sum(x <= clamp(q80(r[:i] + r[i + 1:]), len(r) - 1) for i, x in enumerate(r)) / len(r)
        raw = sum(x <= 1 for x in r) / len(r)
        c = [y / max(.1, f[0]) for f, y in v]
        c = [x / clamp(st.median(c[:i] + c[i + 1:]), len(c) - 1) for i, x in enumerate(c)]
        half = sum(x <= 1 for x in c) / len(c)
        err = st.median(abs(math.log(max(.01, x))) for x in c)
        print(f"  {k:<5} n={len(v):<4} under P80: {cov:.0%} calibrated, {raw:.0%} raw; under P50: {half:.0%}; typical P50 error: x{math.exp(err):.1f}")
        if a.assert_:
            ok &= a.assert_[0] <= cov <= a.assert_[1]
    cut = int(len(H) * .6)                       # harder: learn on the oldest, test on the newest
    p, (_, cal) = params(H[:cut]), calibrate(H[:cut])
    for k in ("start", "mid"):
        v = [x[k] for x in (replay(h, p) for h in H[cut:]) if k in x]
        if v:
            cov = sum(y <= f[1] * cal.get(k, 1) for f, y in v) / len(v)
            print(f"  {k:<5} n={len(v):<4} learned on the oldest, tested on the newest, under P80: {cov:.0%}")
            if a.assert_:
                ok &= cov >= a.assert_[0]
    sys.exit(0 if ok else 1)


# ---------------------------------------------------------------- clock and hooks

def tick_session(sid, now, w=None):
    """Add the time since the last sign of life to the bound work, if the agent was working."""
    s = session(sid)
    if not s:
        return
    if s.get("on"):
        gap = min(max(0.0, now - s.get("last", now)), BG_CAP if s.get("bg") else GAP_CAP)
        own = w is not None and s.get("work") == w["id"]
        target = w if own else (load(work_path(s["work"])) if s.get("work") else None)
        if target is None:
            s["carry"] = s.get("carry", 0.0) + gap
        elif not target.get("closed") and any(x["state"] == "doing" for x in target["tasks"]):
            target["active"] += gap          # nothing running: the time belongs to something else
            doing = [x for x in target["tasks"] if x["state"] == "doing"]
            for x in doing:
                x["active"] += gap / len(doing)
            if not own:
                save(work_path(target["id"]), target)
    s["last"] = now
    save(sess_path(sid), s)


RULE = """proof-of-progress is on: the user wants to see, for every job, how many tasks there are, how many are done and how long is left.
P="python3 {me}"
- Any job of 3 or more steps: before working, `$P start "short title" -t "task" -t "L: bigger task" ...` (titles in the user's language, one observable result per task, sizes S M L XL, 3 to 12 tasks; append [AC1] and add --proof DIR when a proof-of-done contract exists). Skip it for questions and one-step jobs.
- The moment a task is finished: `$P done T1` (the next one starts by itself). New work found: `$P add "task"`. Blocked on the user: `$P wait T3 --reason "..."`. At the end: `$P close`.
- Never write a percentage, a count or a duration of your own: the script computes them and a hook shows the gauge to the user at the end of each turn. Do not repeat it in your text unless the user asks (`$P show`).
- Subagents never declare or tick tasks: only the main agent does. A session follows one work at a time; another job: `start ... --replace`.
- Work that resumes an open one: `$P use ID` instead of start."""


def attended(env=os.environ):
    """Cron pipelines and SDK runs stay untouched unless PROGRESS_FORCE=1."""
    if env.get("PROGRESS_FORCE") == "1":
        return True
    if env.get("PROGRESS_OFF") == "1" or env.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk"):
        return False
    return env.get("CLAUDE_CODE_SESSION_ATTENDED", "1") != "0"


def emit(**k):
    print(json.dumps(k))                     # ASCII: never at the mercy of the terminal encoding


def context(event, text):
    emit(hookSpecificOutput={"hookEventName": event, "additionalContext": text})


def woken(d):
    return any(m in d.get("prompt", "")[:4000] for m in ("<task-notification>", "<agent-message", "[SYSTEM NOTIFICATION"))


def on_hook(d):
    ev, sid, now = d.get("hook_event_name"), d.get("session_id", ""), time.time()
    if not safe(sid):
        return
    sub, me = bool(d.get("agent_id")), os.path.realpath(__file__)
    if ev == "SessionStart":
        s = session(sid)
        mine = [w for w in works() if not w.get("closed") and (w["cwd"] == d.get("cwd") or w["id"] == s.get("work")) and now - w.get("updated", 0) < 14 * 86400]
        txt = RULE.format(me=me)
        if mine:
            txt += "\nOpen works here: " + " | ".join(f"{w['id']} ({pct(w)} %)" for w in mine[-6:])
        context(ev, txt)
        for f in glob.glob(path("sessions", "*")):      # 30 days without a sign of life
            with contextlib.suppress(OSError):
                if now - os.path.getmtime(f) > 30 * 86400:
                    os.remove(f)
        return
    if ev == "Stop":
        try:
            with locked(1.0):
                w, s = stop_session(d, sid, now)
        except (Busy, OSError) as e:          # the gauge is still shown, from the last saved state
            log(e)
            s = session(sid)
            w = load(work_path(s["work"])) if s.get("work") else None
        if valid(w):
            return emit(systemMessage=gauge(w))
        if s.get("calls", 0) > NAG_UNDECLARED:
            sep = " : " if lang() == "fr" else ": "
            emit(systemMessage=f"{t()['undecl']}{sep}{s['calls']} {t()['acts']}, {dur((now - s.get('turn', now)) / 60)}")
        return
    with locked(1.0):
        s = session(sid)
        w = load(work_path(s["work"])) if s.get("work") else None
        if s.get("work") and (not valid(w) or w.get("closed")):      # closed elsewhere: this session is free again
            s["work"] = None
            save(sess_path(sid), s)
        if ev == "UserPromptSubmit":
            bg = s.get("bg")
            if bg and (woken(d) or bg == "agents"):   # background work went on; a server left running is not work
                tick_session(sid, now)
                s = session(sid)
            s.update(on=True, bg=False, last=now)
            if not woken(d) or "turn" not in s:
                s.update(turn=now, calls=0, final=None)
                if not s.get("work"):
                    s["carry"] = 0.0
            save(sess_path(sid), s)
        elif ev in ("PreToolUse", "PermissionRequest"):   # a question or a permission: the user is thinking, not the agent
            if not sub:
                tick_session(sid, now)
                s = session(sid)
                s.update(on=False, last=now)
                save(sess_path(sid), s)
        elif ev == "PostToolUse":
            tick_session(sid, now)
            s = session(sid)
            s.update(on=True, last=now)          # someone is working again, subagents included
            if sub:
                return save(sess_path(sid), s)
            s["bg"] = False
            s["calls"], s["since"] = s.get("calls", 0) + 1, s.get("since", 0) + 1
            msg = None
            if not s.get("work") and not s.get("final") and s["calls"] == NAG_UNDECLARED:
                msg = f"proof-of-progress: {s['calls']} actions and no declared work. If this job has 3 or more steps, declare it now: python3 {me} start \"title\" -t \"task\" ... (tasks already finished included, then mark them done)."
            elif s.get("work") and s["since"] >= NAG_STALE:
                s["since"] = 0
                msg = f"proof-of-progress: {NAG_STALE} actions without an update of {s['work']}. Mark finished tasks (python3 {me} done T1), add found ones, or begin the right one. If this is another job, close that one or `start ... --replace`."
            save(sess_path(sid), s)
            if msg:
                context(ev, msg)
        elif ev == "SessionEnd":
            s.update(on=False, bg=False)
            if s.get("work") or s.get("turn"):
                save(sess_path(sid), s)


def stop_session(d, sid, now):
    tick_session(sid, now)
    s = session(sid)
    kinds = [b.get("type") for b in d.get("background_tasks") or [] if b.get("status", "running") == "running" and b.get("type") != "monitor"]
    bg = "agents" if any(k in ("subagent", "workflow", "teammate", "cloud session") for k in kinds) else "shell" if kinds else False
    wid = s.get("work") or s.get("final")
    s.update(on=bool(bg), bg=bg, last=now, final=None)
    w = load(work_path(wid)) if wid else None
    if s.get("work") and valid(w) and w.get("closed"):
        s["work"] = None
    save(sess_path(sid), s)
    return w, s


def log(e):
    try:
        os.makedirs(HOME, exist_ok=True)
        with open(path("errors.log"), "a") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {type(e).__name__}: {e} (line {e.__traceback__.tb_lineno})\n")
        return True
    except OSError:
        return False


def cmd_hook(_):
    """A broken gauge must never break a session; its errors go to errors.log, shown by doctor."""
    if not attended():
        return
    d = {}
    try:
        d = json.load(sys.stdin)
        on_hook(d)
    except Busy as e:
        log(e)
    except BaseException as e:                    # noqa: BLE001
        log(e)
        if isinstance(d, dict) and d.get("hook_event_name") == "Stop":
            emit(systemMessage=f"proof-of-progress: gauge unavailable ({type(e).__name__}), run progress.py doctor")


EVENTS = {"SessionStart": None, "UserPromptSubmit": None, "PreToolUse": "AskUserQuestion|ExitPlanMode", "PermissionRequest": None,
          "PostToolUse": None, "Stop": None, "SessionEnd": None}


def settings_file():
    return os.path.join(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")), "settings.json")


def cmd_hooks(a):
    f = os.path.realpath(settings_file())
    cfg = load(f, None)
    if cfg is None:
        if os.path.exists(f):
            sys.exit(f"{f} is not valid JSON, not touching it")
        cfg = {}
    raw = open(f, encoding="utf-8").read() if os.path.exists(f) else ""
    before = json.dumps(cfg, sort_keys=True)
    hooks = cfg.setdefault("hooks", {})

    def ours(h):
        c = h.get("command", "") if isinstance(h, dict) else ""
        return MARK in c and "progress.py" in c
    for ev in list(hooks):
        kept = []
        for g in hooks[ev]:
            rest = [h for h in g.get("hooks", []) if not ours(h)]
            if len(rest) == len(g.get("hooks", [])):
                kept.append(g)
            elif rest:
                kept.append(dict(g, hooks=rest))
        if kept or not hooks[ev]:
            hooks[ev] = kept
        else:
            del hooks[ev]
    if not a.remove:
        me = os.path.abspath(__file__)
        home = os.path.expanduser("~")
        me = "$HOME" + me[len(home):] if me.startswith(home + os.sep) else me
        # a hook whose script is gone would exit 2 and block every prompt: it must end on 0 whatever happens
        cmd = f'[ ! -f "{me}" ] || python3 "{me}" hook || true  # {MARK}'
        for ev, matcher in EVENTS.items():
            g = {"hooks": [{"type": "command", "command": cmd, "timeout": 5}]}
            hooks.setdefault(ev, []).append(dict({"matcher": matcher}, **g) if matcher else g)
    if not hooks:
        del cfg["hooks"]
    if json.dumps(cfg, sort_keys=True) == before:
        print(f"unchanged: {f}")
        return
    if os.path.exists(f) and open(f, encoding="utf-8").read() != raw:
        sys.exit(f"{f} was changed by someone else just now, run this again")
    if os.path.exists(f):
        shutil.copy2(f, f + ".before-progress")
        mode = os.stat(f).st_mode & 0o777
    else:
        mode = 0o600
    save(f, cfg)
    os.chmod(f, mode)
    print(f"{'removed from' if a.remove else 'installed in'} {f} (previous version kept in {os.path.basename(f)}.before-progress)")


def cmd_doctor(_):
    cfg = load(settings_file(), {})
    on = [ev for ev in EVENTS if any("progress.py" in h.get("command", "") for g in cfg.get("hooks", {}).get(ev, []) for h in g.get("hooks", []))]
    print(f"hooks: {', '.join(on) or 'none'}\nhistory: {len(history())} works\nlanguage: {lang()}\nproof-of-done: {proof_engine() or 'not installed'}")
    try:
        err = open(path("errors.log")).read().splitlines()
    except OSError:
        err = []
    print(f"errors logged: {len(err)}" + "".join("\n  " + e for e in err[-5:]))
    try:
        with locked(2):
            save(path("sessions", ".probe"), {})
        os.remove(path("sessions", ".probe"))
        rw = True
    except (OSError, Busy) as e:
        rw = False
        print(f"store not writable: {e}")
    broken = [f for f in glob.glob(path("works", "*.json")) if not valid(load(f))]
    print(f"broken work files: {len(broken)}" + "".join("\n  " + f for f in broken))
    sys.exit(0 if len(on) == len(EVENTS) and not err and rw and not broken else 1)


def cmd_lang(a):
    cfg = load(path("config.json"), {})
    cfg["lang"] = a.lang
    save(path("config.json"), cfg)
    print(a.lang)


def cmd_statusline(_):
    with contextlib.suppress(ValueError):
        wid = session(json.load(sys.stdin).get("session_id", "")).get("work")
        w = load(work_path(wid)) if wid else None
        if w:
            print(gauge(w).splitlines()[0])


def main():
    ap = argparse.ArgumentParser(prog="progress.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p
    p = add("start", cmd_start, "declare a work and its tasks"); p.add_argument("title"); p.add_argument("-t", "--task", action="append", required=True); p.add_argument("--proof", help="folder holding .proof/"); p.add_argument("--replace", action="store_true", help="leave the open work of this session")
    p = add("add", mutate(do_add), "add tasks found on the way"); p.add_argument("task", nargs="+")
    p = add("begin", mutate(do_begin), "start tasks"); p.add_argument("ids", nargs="+")
    p = add("done", mutate(do_done), "finish tasks"); p.add_argument("ids", nargs="+")
    p = add("wait", mutate(do_wait), "a task waits for someone"); p.add_argument("id"); p.add_argument("--on", default="user"); p.add_argument("--reason", required=True)
    p = add("drop", mutate(do_drop), "a task is no longer wanted"); p.add_argument("id"); p.add_argument("--reason", required=True)
    add("show", cmd_show, "gauge and task table")
    p = add("close", cmd_close, "end the work, record its duration"); p.add_argument("--force", metavar="REASON")
    for name in ("add", "begin", "done", "wait", "drop", "show", "close"):
        sub.choices[name].add_argument("--work")
    p = add("use", cmd_use, "bind this session to an open work"); p.add_argument("id")
    p = add("list", cmd_list, "open works"); p.add_argument("--all", action="store_true")
    add("accuracy", cmd_accuracy, "recorded forecasts versus reality")
    p = add("import", cmd_import, "learn from past proof-of-done contracts"); p.add_argument("roots", nargs="+"); p.add_argument("--depth", type=int, default=6)
    p = add("backtest", cmd_backtest, "test the forecast on past works"); p.add_argument("--assert", dest="assert_", nargs=2, type=float); p.add_argument("--min-works", type=int, default=20)
    p = add("hooks", cmd_hooks, "install the hooks in the user settings"); p.add_argument("--remove", action="store_true")
    add("hook", cmd_hook, "hook entry point"); add("doctor", cmd_doctor, "check the installation"); add("statusline", cmd_statusline, "one line for a status line")
    p = add("lang", cmd_lang, "language of the gauge"); p.add_argument("lang", choices=["fr", "en"])
    a = ap.parse_args()
    try:
        a.fn(a)
    except Busy as e:
        sys.exit(f"{e}, try again")


if __name__ == "__main__":
    main()
