"""scripts/scan_alert.py opens one issue for fixable critical and high findings, updates it only
when they change, stays quiet while they don't, and closes it when none are left.

Run from the repo root: python3 -I -B -m unittest discover -s scripts -p test_scan_alert.py"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scan_alert import Close, Open, Quiet, Update, flagged, plan

RUN = "https://github.com/example/runs/1"


def report(*findings: tuple[str, str]) -> dict:
    return {"Results": [{"Vulnerabilities": [{"Severity": s, "FixedVersion": f} for s, f in findings]}]}


class ScanAlertTest(unittest.TestCase):
    def test_only_images_with_fixable_critical_or_high_are_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for name, data in {
                "n8n": report(("CRITICAL", "1.1"), ("HIGH", "2.0"), ("HIGH", "")),
                "portal": report(("MEDIUM", "1.0")),
                "postgres": report(("CRITICAL", "")),
            }.items():
                path = Path(folder) / f"{name}.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                paths.append(path)
            self.assertEqual(flagged(paths), {"n8n": (1, 1)})

    def test_the_first_findings_open_an_issue_that_mentions_the_team(self) -> None:
        step = plan({"n8n": (24, 164)}, "table", None, RUN, "@team-a @team-b")
        assert isinstance(step, Open)
        self.assertTrue(step.body.startswith("@team-a @team-b "))
        self.assertIn("**n8n**: 24 critical and 164 high with a fix", step.body)
        self.assertIn(RUN, step.body)

    def test_the_same_findings_the_next_day_stay_quiet(self) -> None:
        first = plan({"n8n": (24, 164)}, "table", None, RUN, "")
        assert isinstance(first, Open)
        self.assertEqual(plan({"n8n": (24, 164)}, "new table", {"number": 7, "body": first.body}, RUN, ""), Quiet())

    def test_changed_findings_update_the_issue_and_comment(self) -> None:
        first = plan({"n8n": (24, 164)}, "table", None, RUN, "")
        assert isinstance(first, Open)
        step = plan({"n8n": (20, 150)}, "table", {"number": 7, "body": first.body}, RUN, "@team")
        assert isinstance(step, Update)
        self.assertEqual(step.number, 7)
        self.assertIn("@team The findings changed", step.comment)

    def test_none_left_closes_the_issue(self) -> None:
        step = plan({}, "table", {"number": 7, "body": "old"}, RUN, "")
        assert isinstance(step, Close)
        self.assertEqual(step.number, 7)

    def test_none_left_and_no_issue_needs_nothing(self) -> None:
        self.assertEqual(plan({}, "table", None, RUN, ""), Quiet())

    def test_no_report_named_is_refused_before_anything_is_asked(self) -> None:
        script = Path(__file__).resolve().parent / "scan_alert.py"
        done = subprocess.run([sys.executable, "-I", "-B", str(script)], capture_output=True, text=True, env={"RUN_URL": RUN})
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
