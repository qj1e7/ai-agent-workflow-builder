"""scripts/container_scan.py sums up Trivy's reports, one row an image, and never fails on a finding.
It fails when a report is missing or can't be read, since then an image went unscanned.

Run from the repo root: python3 -I -B -m unittest discover -s scripts -p test_container_scan.py"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import container_scan

SCRIPT = Path(container_scan.__file__).resolve()


def finding(severity: str, package: str, fixed: str = "") -> dict:
    return {"Severity": severity, "PkgName": package, "InstalledVersion": "1.0", "FixedVersion": fixed}


REPORT = {
    "Metadata": {"OS": {"Family": "debian", "Name": "12.15"}},
    "Results": [
        {"Vulnerabilities": [finding("CRITICAL", "zlib1g"), finding("HIGH", "openssl", "3.0.9"), finding("HIGH", "openssl", "3.0.9")]},
        {"Vulnerabilities": [finding("MEDIUM", "urllib3", "2.8.0"), finding("LOW", "tar")]},
        {"Vulnerabilities": None},
    ],
}


class ContainerScanTest(unittest.TestCase):
    def run_script(self, *paths: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *paths], capture_output=True, text=True, encoding="utf-8")

    def test_one_row_an_image_with_every_and_fixable_counts(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "platform-api.json"
            path.write_text(json.dumps(REPORT), encoding="utf-8")
            done = self.run_script(str(path))
        self.assertEqual(done.returncode, 0, done.stderr)
        row = next(line for line in done.stdout.splitlines() if line.startswith("| platform-api"))
        self.assertEqual(row, "| platform-api | debian 12.15 | 1 (0) | 2 (2) | 1 (1) | 1 | openssl (2) |")

    def test_a_clean_image_says_none_and_still_passes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "portal.json"
            path.write_text(json.dumps({"Metadata": {"OS": {"Family": "alpine", "Name": "3.24.4"}}, "Results": []}), encoding="utf-8")
            done = self.run_script(str(path))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("| portal | alpine 3.24.4 | 0 (0) | 0 (0) | 0 (0) | 0 | none |", done.stdout)

    def test_findings_never_fail_but_an_unread_report_does(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "n8n.json"
            bad.write_text("{not json", encoding="utf-8")
            self.assertEqual(self.run_script(str(bad)).returncode, 1)
            self.assertEqual(self.run_script(str(Path(folder) / "missing.json")).returncode, 1)
        self.assertEqual(self.run_script().returncode, 2)


if __name__ == "__main__":
    unittest.main()
