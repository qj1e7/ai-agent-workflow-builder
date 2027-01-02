"""Keeps auto-merge to Dependabot's own pull requests (AGENTS.md, "Branches and pull requests").

GitHub lets anyone with write access turn on auto-merge for any pull request once the repository
allows it. This switches it back off when it is turned on for a pull request Dependabot didn't
open, or when someone else pushes to a Dependabot pull request, and says why in a comment.

.github/workflows/auto-merge-guard.yml runs it with the event's facts in the environment:
EVENT_ACTION, PR_AUTHOR, SENDER, PR_URL and AUTO_MERGE ("true" when auto-merge is on). It never
reads or runs the pull request's code.

Run from the repo root: python3 -I -B scripts/auto_merge_guard.py"""

import os
import subprocess
import sys
from dataclasses import dataclass

DEPENDABOT = "dependabot[bot]"

NOT_DEPENDABOT = (
    "Auto-merge is off again. Only Dependabot's own pull requests merge by themselves "
    "(AGENTS.md, \"Branches and pull requests\"). A person merges this one, when the team asks."
)
EDITED = (
    "Auto-merge is off. {sender} pushed to this Dependabot pull request, so it no longer holds "
    "only Dependabot's change, and a person reviews and merges it. `@dependabot recreate` "
    "replaces it with Dependabot's change alone, which can merge by itself again."
)


@dataclass(frozen=True)
class Off:
    """Turn auto-merge off and say why."""

    why: str


@dataclass(frozen=True)
class Leave:
    """Nothing to do."""


def decide(action: str, author: str, sender: str, auto_merge: bool) -> Off | Leave:
    """What the guard does for one pull request event."""
    if action == "auto_merge_enabled" and author != DEPENDABOT:
        return Off(NOT_DEPENDABOT)
    if action == "synchronize" and author == DEPENDABOT and sender != DEPENDABOT and auto_merge:
        return Off(EDITED.format(sender=sender))
    return Leave()


def main() -> int:
    env = os.environ
    verdict = decide(env["EVENT_ACTION"], env["PR_AUTHOR"], env["SENDER"], env.get("AUTO_MERGE") == "true")
    if isinstance(verdict, Leave):
        print("Nothing to change.")
        return 0
    url = env["PR_URL"]
    subprocess.run(["gh", "pr", "merge", "--disable-auto", url], check=True)
    subprocess.run(["gh", "pr", "comment", url, "--body", verdict.why], check=True)
    print(verdict.why)
    return 0


if __name__ == "__main__":
    sys.exit(main())
