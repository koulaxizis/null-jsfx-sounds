#!/usr/bin/env python3
"""Writes CREDITS.md from sources.json (--stdout prints it instead)."""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ledger = json.load(open(os.path.join(ROOT, "sources.json")))
by_src = {}
for sid, s in ledger["sets"].items():
    src = s["source"]
    by_src.setdefault((src["title"].split(",")[0], src["author"], src["licence"], src["repo"]), []).append(s["name"] + (f" ({src['note']})" if src.get("note") else ""))
lines = ["# Credits", "",
         "The sets of NULL JSFX Sounds are made from these sources. CC-BY sources require this credit;",
         "CC0 and MIT sources are credited too, with thanks.", ""]
for (title, author, lic, repo), names in sorted(by_src.items()):
    lines.append(f"- **{title}** by {author}, {lic} ({repo}): {', '.join(sorted(names))}")
out = "\n".join(lines) + "\n"
if "--stdout" in sys.argv:
    sys.stdout.write(out)
else:
    open(os.path.join(ROOT, "CREDITS.md"), "w").write(out)
