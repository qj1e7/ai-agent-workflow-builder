"""Prints each new case's report in short, from a `<results>.reports.md`, for scoring by hand."""

import json
import re
import sys


def words(parts: list[dict[str, object]]) -> str:
    return "".join(str(p["text"]) for p in parts)


for part in re.split(r"^## ", open(sys.argv[1]).read(), flags=re.M)[1:]:
    head = part.splitlines()[0]
    if not head.startswith("draft_cases"):
        continue
    print(f"### {head}")
    found = re.search(r"```json\n(.*?)\n```", part, re.S)
    if found is None:
        print(part[:300])
        continue
    view = json.loads(found.group(1))
    if "in_short" not in view:
        print(f"  not drafted: why={view.get('why')} turns={view.get('turns')}")
        continue
    print(f"  {view['name']} | grade={view['grade']} | needs={view['needs_an_answer']}")
    print(f"  In short: {words(view['in_short'])}")
    print("  Steps: " + " > ".join(f"{s['name']} [{s['tag']}]" for s in view["steps"]))
    for f in view["flags"]:
        print(f"  Flag {f['rule']}: {f['what']} ({f['block']})")
    for s in view["settings"]:
        print(f"  Setting {words(s['label'])} = {words(s['value']) if s['value'] else '-'} ({s['mark']})")
