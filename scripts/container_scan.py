"""Sums up Trivy's JSON reports of the images we ship, one row an image, for CI's run summary.

The scan only reports: a finding never fails CI. A report that is missing or can't be read does,
since then an image went unscanned and the summary would say less than it seems to.

Run from the repo root: python3 -I -B scripts/container_scan.py <report.json>...
Each report's file name, without .json, names its image."""

import json
import sys
from collections import Counter
from pathlib import Path

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")


def counts(report: dict) -> tuple[Counter[str], Counter[str]]:
    """Every finding by severity, and those with a fixed version by severity."""
    every: Counter[str] = Counter()
    fixable: Counter[str] = Counter()
    for result in report.get("Results") or []:
        for finding in result.get("Vulnerabilities") or []:
            severity = finding.get("Severity", "UNKNOWN")
            every[severity] += 1
            if finding.get("FixedVersion"):
                fixable[severity] += 1
    return every, fixable


def base_of(report: dict) -> str:
    system = (report.get("Metadata") or {}).get("OS") or {}
    return f"{system.get('Family', '?')} {system.get('Name', '?')}"


def fixable_top(report: dict, limit: int = 5) -> list[str]:
    """The packages with critical and high findings that have a fix, most findings first."""
    packages: Counter[str] = Counter()
    for result in report.get("Results") or []:
        for finding in result.get("Vulnerabilities") or []:
            if finding.get("Severity") in ("CRITICAL", "HIGH") and finding.get("FixedVersion"):
                packages[str(finding.get("PkgName"))] += 1
    return [f"{name} ({n})" for name, n in packages.most_common(limit)]


def summary(paths: list[Path]) -> str:
    lines = [
        "## Container scan",
        "",
        "Trivy's findings in each image we ship. Fixable means a newer package fixes it. The scan reports and never fails the run.",
        "",
        "| Image | Base | Critical (fixable) | High (fixable) | Medium (fixable) | Low | Fixable critical and high |",
        "|---|---|---|---|---|---|---|",
    ]
    for path in paths:
        report = json.loads(path.read_text(encoding="utf-8"))
        every, fixable = counts(report)
        top = ", ".join(fixable_top(report)) or "none"
        cells = [f"{every[s]} ({fixable[s]})" for s in ("CRITICAL", "HIGH", "MEDIUM")]
        lines.append(f"| {path.stem} | {base_of(report)} | {' | '.join(cells)} | {every['LOW']} | {top} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if not argv:
        print("Name at least one Trivy JSON report.", file=sys.stderr)
        return 2
    paths = [Path(a) for a in argv]
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    try:
        print(summary(paths), end="")
    except (OSError, ValueError) as error:
        print(f"A report can't be read, so an image went unscanned: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
