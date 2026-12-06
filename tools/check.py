#!/usr/bin/env python3
"""CI check of the licence ledger: every file under sets/ is listed in sources.json with its
checksum, every set's source has an allowed licence and a pinned commit, and CREDITS.md is the
one tools/credits.py writes. Exit 1 on any problem."""
import hashlib, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED = {"CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "PD", "MIT", "Unlicense"}
errors = []
ledger = json.load(open(os.path.join(ROOT, "sources.json")))
listed = {}
for sid, s in ledger["sets"].items():
    src = s["source"]
    if src.get("licence") not in ALLOWED:
        errors.append(f"{sid}: licence {src.get('licence')} is not allowed")
    if len(src.get("commit", "")) != 40:
        errors.append(f"{sid}: the source is not pinned to a commit")
    if not os.path.exists(os.path.join(ROOT, s["recipe"])):
        errors.append(f"{sid}: recipe {s['recipe']} is missing")
    listed.update(s["files"])
for d, _, files in os.walk(os.path.join(ROOT, "sets")):
    for f in files:
        rel = os.path.relpath(os.path.join(d, f), ROOT)
        if f.endswith(".json"):
            continue
        if rel not in listed:
            errors.append(f"{rel} is not in sources.json")
        elif hashlib.sha256(open(os.path.join(ROOT, rel), "rb").read()).hexdigest() != listed[rel]:
            errors.append(f"{rel} does not match its checksum in sources.json")
for rel in listed:
    if not os.path.exists(os.path.join(ROOT, rel)):
        errors.append(f"{rel} is in sources.json but missing")
credits = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "credits.py"), "--stdout"],
                         capture_output=True, text=True, check=True).stdout
if open(os.path.join(ROOT, "CREDITS.md")).read() != credits:
    errors.append("CREDITS.md is out of date: run tools/credits.py")
for e in errors:
    print("error:", e)
print(f"{len(ledger['sets'])} sets, {len(listed)} files, {len(errors)} errors")
sys.exit(1 if errors else 0)
