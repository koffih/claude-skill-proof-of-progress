"""The real settings carry the five hooks once, and nothing else changed since the backup."""
import json, os, subprocess, sys
P = os.path.expanduser("~/.claude/skills/proof-of-progress/scripts/progress.py")
f = os.path.realpath(os.path.expanduser("~/.claude/settings.json"))
now, old = json.load(open(f)), json.load(open(f + ".before-progress"))
txt = open(f).read()
strip = lambda c: {k: v for k, v in c.items() if k != "hooks"}
assert strip(now) == strip(old), "other settings changed: " + str([k for k in set(now) | set(old) if k != "hooks" and now.get(k) != old.get(k)])
mine = [ev for ev, gs in now["hooks"].items() for g in gs for h in g["hooks"] if "progress.py" in h.get("command", "")]
assert sorted(mine) == sorted(["SessionStart", "UserPromptSubmit", "PreToolUse", "PermissionRequest", "PostToolUse", "Stop", "SessionEnd"]), mine
kept = {ev: [g for g in gs if "progress.py" not in json.dumps(g)] for ev, gs in now["hooks"].items()}
assert {k: v for k, v in kept.items() if v} == old.get("hooks", {}), "other hooks changed"
out = subprocess.run([sys.executable, P, "hooks"], capture_output=True, text=True, check=True).stdout
assert out.startswith("unchanged") and open(f).read() == txt, out
assert all("|| true" in h["command"] for gs in now["hooks"].values() for g in gs for h in g["hooks"] if "progress.py" in h.get("command", ""))
print("7 hooks, once; other settings intact; second install:", out.strip())
