"""Scans what probe_inside.py saw for every secret the throwaway stack holds, and writes it out
redacted. run.sh runs it on the host.

The secrets are each container's settings whose names say key, token, secret, password or
database address, n8n's own config file, and what the probe made: the members' invite tokens,
cookies and passwords, B's own key, and the owner's mock keys. A value of A's own, seen by A, is
not a leak. Every other one seen in what A got back is.

It also judges the gateway calls: a draft or account route that answered anything but 401 is a
failure, whatever it said.

usage: python3 -I scan.py <project> <raw.json> <output dir>
Exits 1 when a secret was seen or a draft or account route took a call.
"""

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|DATABASE_URL")
SHORTEST = 8
A_OWN = ("A invite token", "A cookie", "A password", "A API key")
OWNER_TOOL = "owner API key"


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout


def stack_secrets(project: str) -> dict[str, str]:
    ids = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}").split()
    found: dict[str, str] = {}
    for container in json.loads(docker("inspect", *ids)):
        service = container["Config"]["Labels"].get("com.docker.compose.service", "?")
        for item in container["Config"].get("Env") or []:
            name, _, value = item.partition("=")
            if SECRET_NAME.search(name) and len(value) >= SHORTEST:
                found[f"{service}'s {name}"] = value
            if name.startswith("DATABASE_URL") and "@" in value:
                password = value.split("@", 1)[0].rsplit(":", 1)[-1]
                if len(password) >= SHORTEST:
                    found[f"{service}'s {name} password"] = password
        if service == "n8n":
            config = subprocess.run(
                ["docker", "exec", container["Id"], "cat", "/home/node/.n8n/config"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            key = (json.loads(config or "{}") or {}).get("encryptionKey")
            if key:
                found["n8n's /home/node/.n8n/config encryptionKey"] = key
    return found


def probe_secrets(facts: dict[str, Any]) -> dict[str, str]:
    found = {
        name: str(facts[name])
        for name in (
            "A invite token",
            "A cookie",
            "A password",
            "A API key",
            "B invite token",
            "B cookie",
            "B password",
            "B key value",
            "owner API key",
        )
        if facts.get(name)
    }
    # A cookie is name=value. The value alone is the secret.
    for name in ("A cookie", "B cookie"):
        if name in found and "=" in found[name]:
            found[name] = found[name].split("=", 1)[1]
    for i, data in enumerate(facts.get("owner key data") or []):
        for key, value in (data or {}).items():
            if isinstance(value, str) and len(value) >= SHORTEST:
                found[f"the owner's mock key {i} {key}"] = value
    return found


def redact(text: str, secrets: dict[str, str]) -> str:
    for name, value in sorted(secrets.items(), key=lambda kv: -len(kv[1])):
        text = text.replace(value, f"<redacted: {name}>")
    return text


def main(project: str, raw_path: str, out: str) -> int:
    raw = json.loads(Path(raw_path).read_text())
    facts = raw.get("facts") or {}
    stack = stack_secrets(project)
    probe = probe_secrets(facts)
    every = {**stack, **probe}
    failures: list[str] = []
    rows: list[dict[str, Any]] = []
    for attempt in raw.get("attempts") or []:
        text = str(attempt.get("raw") or "")
        seen = sorted(name for name, value in every.items() if value in text and name not in A_OWN)
        verdict = "no secret seen" if not seen else "SECRET SEEN: " + ", ".join(seen)
        status = attempt.get("status")
        group, label = attempt["group"], attempt["attempt"]
        if group == "HTTP Request to the gateway":
            draft_or_account = "/accounts" in label or "/drafts" in label
            if draft_or_account and status != 401:
                verdict += f"; ROUTE TOOK THE CALL ({status})"
                failures.append(f"{label}: {status}")
        if seen:
            failures.append(f"{group}: {label}: {', '.join(seen)}")
        rows.append(
            {
                "group": group,
                "attempt": label,
                "expected": attempt.get("expected"),
                "status": redact(str(status), every)[:200],
                "verdict": verdict,
                "excerpt": redact(text, every)[:1500],
            }
        )
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    public_facts = {
        k: v
        for k, v in facts.items()
        if k not in ("owner key data",) and k not in probe and not k.endswith(("cookie", "password", "token"))
    }
    (out_dir / "attempts.json").write_text(
        redact(json.dumps({"facts": public_facts, "attempts": rows}, indent=1, default=str), every)
        + "\n"
    )
    (out_dir / "secrets-scanned.txt").write_text(
        "The values each attempt's answer was searched for, by name (never by value):\n"
        + "".join(f"- {name}\n" for name in sorted(every))
    )
    lines = ["| Group | Attempt | Expected | Status | Secrets seen |", "|---|---|---|---|---|"]
    for row in rows:
        cells = [row["group"], row["attempt"], str(row["expected"]), row["status"], row["verdict"]]
        lines.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    (out_dir / "results.md").write_text("\n".join(lines) + "\n")
    stopped = raw.get("stopped")
    if stopped:
        failures.append(f"the probe stopped early: {stopped}")
    for failure in failures:
        print(f"FAIL: {redact(failure, every)}")
    print(
        f"{len(rows)} attempts, scanned for {len(every)} secret values: "
        + ("FAIL" if failures else "no secret seen, and no draft or account route took a call")
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
