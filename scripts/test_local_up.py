"""scripts/local-up.sh refuses to start anything when deploy/.env lacks what the sandbox needs,
says which setting, and never prints a secret.

Run from the repo root: python3 -I -B -m unittest discover -s scripts -p test_local_up.py"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "local-up.sh"
START = "a" * 40
ROUTES = "b" * 40
GOOD = {
    "SIMULATION_START_SECRET": START,
    "SANDBOX_ROUTES_SECRET": ROUTES,
    "SANDBOX_EDITOR_URL": "http://sandbox.localhost:5690",
}


def run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "env"
        path.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env={**os.environ, "LOCAL_UP_ENV": str(path)},
            capture_output=True,
            text=True,
            check=False,
        )


class EnvValidation(unittest.TestCase):
    def refused(self, env: dict[str, str], words: str, *args: str) -> None:
        result = run(env, *args)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(words, result.stderr)
        self.assertNotIn(START, result.stdout + result.stderr)
        self.assertNotIn(ROUTES, result.stdout + result.stderr)
        self.assertNotIn("== ", result.stdout, "it started a step")

    def test_a_complete_file_passes(self):
        result = run(GOOD, "--check-env")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_missing_or_blank_setting_is_named(self):
        for name in GOOD:
            with self.subTest(name=name):
                self.refused({**GOOD, name: ""}, name, "--check-env")
                self.refused({k: v for k, v in GOOD.items() if k != name}, name, "--check-env")

    def test_a_short_secret_is_refused_without_printing_it(self):
        self.refused({**GOOD, "SIMULATION_START_SECRET": "short"}, "at least 32", "--check-env")

    def test_the_two_secrets_must_differ(self):
        self.refused({**GOOD, "SANDBOX_ROUTES_SECRET": START}, "must differ", "--check-env")

    def test_the_editor_needs_a_host_name_of_its_own(self):
        for url in (
            "http://localhost:5690",
            "http://127.0.0.1:5690",
            "http://LOCALHOST:5690",
            "http://[::1]:5690",
        ):
            with self.subTest(url=url):
                result = run({**GOOD, "SANDBOX_EDITOR_URL": url}, "--check-env")
                self.assertEqual(result.returncode, 1)
                self.assertIn("SANDBOX_EDITOR_URL", result.stderr)

    def test_the_editor_needs_http_a_port_and_no_path(self):
        for url in (
            "ftp://sandbox.localhost:5690",
            "http://sandbox.localhost:5690/x",
            "http://sandbox.localhost",
        ):
            with self.subTest(url=url):
                result = run({**GOOD, "SANDBOX_EDITOR_URL": url}, "--check-env")
                self.assertEqual(result.returncode, 1)
                self.assertIn("SANDBOX_EDITOR_URL", result.stderr)

    def test_knowledge_needs_its_token_only_when_it_is_on(self):
        on = {**GOOD, "DRAFTER_KNOWLEDGE_URL": "http://n8n-mcp:3000/mcp"}
        self.refused(on, "N8N_MCP_AUTH_TOKEN", "--check-env")
        self.assertEqual(run({**on, "N8N_MCP_AUTH_TOKEN": "t" * 40}, "--check-env").returncode, 0)
        self.assertEqual(run({**GOOD, "DRAFTER_KNOWLEDGE_URL": ""}, "--check-env").returncode, 0)

    def test_a_dry_run_prints_the_steps_and_checks_and_starts_nothing(self):
        result = run(
            {
                **GOOD,
                "DRAFTER_KNOWLEDGE_URL": "http://n8n-mcp:3000/mcp",
                "N8N_MCP_AUTH_TOKEN": "t" * 40,
            },
            "--dry-run",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for words in (
            "up --detach --build --wait",
            "SIM_LINK=wab SIM_EDITOR_PORT=5690 scripts/simulation.sh up",
            "compose.simulation-link.yaml up",
            "scripts/simulation.sh check",
            "--profile knowledge",
            "check: platform-api holds SANDBOX_EDITOR_URL equal to http://sandbox.localhost:5690",
            "answers 421",
            "n8n-mcp holds N8N_MCP_TELEMETRY_DISABLED",
        ):
            self.assertIn(words, result.stdout)
        self.assertNotIn(START, result.stdout)

    def test_the_first_start_keeps_the_simulation_model_off_until_the_link(self):
        result = run(GOOD, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        first, link = (
            line
            for line in result.stdout.splitlines()
            if line.startswith("+ ") and "docker compose" in line and " up " in line
        )
        self.assertIn("env SIMULATION_MODEL=off docker compose", first)
        self.assertNotIn("SIMULATION_MODEL", link)

    def test_a_dry_run_without_knowledge_has_no_profile(self):
        result = run(GOOD, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--profile", result.stdout)
        self.assertNotIn("n8n-mcp", result.stdout)

    def test_a_blank_editor_stops_a_dry_run_too(self):
        self.refused({**GOOD, "SANDBOX_EDITOR_URL": ""}, "SANDBOX_EDITOR_URL", "--dry-run")


if __name__ == "__main__":
    unittest.main()
