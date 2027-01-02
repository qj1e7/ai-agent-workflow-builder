"""Tells the team when the daily container scan finds critical or high vulnerabilities that a newer
package fixes, through one GitHub issue, so GitHub emails the people it mentions and its watchers.

- The first time there are any, it opens the issue, labelled container-scan.
- When they change, it updates the issue and comments, so the people mentioned hear of it again.
- While they stay the same, it does nothing, so nobody gets the same alert every day.
- When none are left, it comments and closes the issue.

.github/workflows/container-scan.yml runs it on the daily run, with RUN_URL and MENTIONS (the
SCAN_ALERT_MENTIONS repository variable, such as "@alice @bob") in the environment.

Run from the repo root: python3 -I -B scripts/scan_alert.py <report.json>..."""

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# python3 -I leaves the script's own folder off the path, so it is added for container_scan.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from container_scan import counts, summary  # noqa: E402

LABEL = "container-scan"
TITLE = "Container scan: vulnerabilities with a fix"
MARK = "<!-- container-scan {digest} -->"


@dataclass(frozen=True)
class Open:
    body: str


@dataclass(frozen=True)
class Update:
    number: int
    body: str
    comment: str


@dataclass(frozen=True)
class Close:
    number: int
    comment: str


@dataclass(frozen=True)
class Quiet:
    pass


def flagged(reports: list[Path]) -> dict[str, tuple[int, int]]:
    """Each image with critical or high findings that have a fix, as (critical, high)."""
    found: dict[str, tuple[int, int]] = {}
    for path in reports:
        _, fixable = counts(json.loads(path.read_text(encoding="utf-8")))
        if fixable["CRITICAL"] or fixable["HIGH"]:
            found[path.stem] = (fixable["CRITICAL"], fixable["HIGH"])
    return found


def digest(found: dict[str, tuple[int, int]]) -> str:
    return hashlib.sha256(json.dumps(sorted(found.items())).encode()).hexdigest()[:16]


def lines(found: dict[str, tuple[int, int]]) -> str:
    return "\n".join(f"- **{image}**: {c} critical and {h} high with a fix" for image, (c, h) in sorted(found.items()))


def plan(found: dict[str, tuple[int, int]], table: str, issue: dict | None, run_url: str, mentions: str) -> Open | Update | Close | Quiet:
    """What to do with the issue, given today's findings and the open issue, if there is one."""
    who = f"{mentions.strip()} " if mentions.strip() else ""
    if not found:
        if issue is None:
            return Quiet()
        return Close(issue["number"], f"{who}No critical or high finding with a fix is left in any image. [Today's scan]({run_url}).")
    mark = MARK.format(digest=digest(found))
    body = (
        f"{who}The daily container scan found critical or high vulnerabilities that a newer package fixes.\n\n"
        f"{lines(found)}\n\n"
        "Dependabot proposes most fixes by itself each Monday. Official base images don't wait, others wait 7 days first. "
        "Anything it can't move, such as n8n, needs a person. "
        "docs/evidence/container-scan/README.md says what each image needs.\n\n"
        f"[The scan that found them]({run_url}), with every report under its artifacts.\n\n"
        f"{table}\n{mark}\n"
    )
    if issue is None:
        return Open(body)
    if mark in (issue.get("body") or ""):
        return Quiet()
    return Update(issue["number"], body, f"{who}The findings changed:\n\n{lines(found)}\n\n[Today's scan]({run_url}).")


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def main(argv: list[str]) -> int:
    if not argv:
        print("Name at least one Trivy JSON report.", file=sys.stderr)
        return 2
    reports = [Path(a) for a in argv]
    found = flagged(reports)
    issues = json.loads(gh("issue", "list", "--label", LABEL, "--state", "open", "--json", "number,body", "--limit", "1"))
    issue = issues[0] if issues else None
    step = plan(found, summary(reports), issue, os.environ["RUN_URL"], os.environ.get("MENTIONS", ""))
    match step:
        case Open(body=body):
            gh("label", "create", LABEL, "--force", "--color", "B60205", "--description", "Daily container scan findings")
            gh("issue", "create", "--title", TITLE, "--label", LABEL, "--body", body)
            print("Opened the container scan issue.")
        case Update(number=number, body=body, comment=comment):
            gh("issue", "edit", str(number), "--body", body)
            gh("issue", "comment", str(number), "--body", comment)
            print(f"Updated issue #{number}.")
        case Close(number=number, comment=comment):
            gh("issue", "close", str(number), "--comment", comment)
            print(f"Closed issue #{number}.")
        case Quiet():
            print("Nothing changed since the last alert.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
