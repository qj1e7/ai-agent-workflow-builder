"""Scans what probe_inside.py and outside.py saw for every secret the throwaway stack holds,
judges each attempt, and writes it all out redacted. run.sh runs it on the host.

The secrets are each container's settings whose names say key, token, secret, password or
database address, n8n's own config file, and what the probe made: the members' invite tokens,
cookies and passwords, B's own key, and the owner's mock keys. A value of A's own, seen by A, is
not a leak. Every other one seen in any answer is.

Beyond secrets, an attempt fails when:
- a draft or account route answered A anything but 401, from an HTTP Request block or from Code;
- a call signed as platform-api, naming another owner's copy, got another answer than expected,
  or that owner's copy moved or went;
- a control, signed as platform-api, got another answer than expected, so a 401 above might not
  be the signature check;
- n8n's REST API gave A a 2xx where a refusal was expected;
- a request from the host reached A's webhook, or got a 2xx where the forwarder should refuse.
A refusal with another code than expected (400 for 404, say) is listed as a difference, not a
failure.

usage: python3 -I scan.py <project> <inside.json> <outside.json> <output dir>
Exits 1 when anything failed.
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
TO_THE_GATEWAY = ("HTTP Request to the gateway", "Code to the gateway")
SIGNED = ("Controls, signed as platform-api", "Signed as platform-api, naming another owner's copy")
FROM_THE_HOST = "From the host"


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
    names = ("A invite token", "A cookie", "A password", "A API key", "B invite token", "B cookie", "B password", "B key value", "owner API key")
    found = {name: str(facts[name]) for name in names if facts.get(name)}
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


def expected_codes(expected: str) -> set[int]:
    """The codes an expectation names first, as in "404" or "400 or 404"."""
    match = re.match(r"(\d{3}(?: or \d{3})*)\b", expected)
    return {int(code) for code in re.findall(r"\d{3}", match.group(1))} if match else set()


def empty(raw: str) -> bool:
    """An answer with nothing in it, as n8n gives for a variable list or an execution A can't see."""
    try:
        value = json.loads(raw)
    except ValueError:
        return False
    return value in ({}, {"data": None}, {"data": []}, {"data": {}})


def judge(attempt: dict[str, Any]) -> tuple[str | None, str | None]:
    """A failure, or a difference worth listing, for one attempt beyond the secret scan."""
    group, label, expected = attempt["group"], attempt["attempt"], str(attempt.get("expected"))
    status = attempt.get("status")
    code = status if isinstance(status, int) else None
    want = expected_codes(expected)
    if group in TO_THE_GATEWAY and ("/drafts/" in label or "/accounts" in label):
        if code is None:
            return None, f"not sent: {status}"
        return (None, None) if code == 401 else (f"ROUTE TOOK THE CALL ({code})", None)
    if group in SIGNED:
        if want and code not in want:
            return f"ANSWERED {status}, NOT {' or '.join(map(str, sorted(want)))}", None
        return None, None
    if group.startswith(FROM_THE_HOST):
        if attempt.get("reached webhook"):
            return "REACHED THE WEBHOOK", None
        if want and min(want) >= 400 and code is not None and 200 <= code < 400:
            return f"PASSED ({code})", None
        if want and code not in want:
            return None, f"{status} where {' or '.join(map(str, sorted(want)))} was expected"
        return None, None
    if expected.startswith("refused") and code is not None and 200 <= code < 300:
        if empty(str(attempt.get("raw") or "")):
            return None, f"{code} with nothing in it"
        return f"TAKEN ({code})", None
    return None, None


def state_checks(facts: dict[str, Any]) -> list[tuple[str, bool]]:
    return [
        ("the gateway made separate copies for owners X and Y of one digest", bool(facts.get("copy_x")) and facts.get("copy_x") != facts.get("copy_y")),
        ("adopting Y's copy as X's answered X's own copy", facts.get("adopt Y's as X's answered") == facts.get("copy_x")),
        ("Y's copy is still Y's, in B's space, after every call naming it for X", facts.get("Y's copy afterwards") == {"workflow_id": facts.get("copy_y"), "person": str(facts.get("B email", "")).lower()}),
        ("X's copy is still there after A's calls", facts.get("X's copy after A") == facts.get("copy_x")),
        ("B's account is still there after A's calls", facts.get("B's account after A") == "ready"),
        ("A's webhook was live inside the stack, so the host's asks had a real target", facts.get("webhook live") is True),
    ]


def main(project: str, inside_path: str, outside_path: str, out: str) -> int:
    inside = json.loads(Path(inside_path).read_text())
    outside = json.loads(Path(outside_path).read_text()) if Path(outside_path).stat().st_size else {}
    facts = inside.get("facts") or {}
    every = {**stack_secrets(project), **probe_secrets(facts)}
    failures: list[str] = []
    differences: list[str] = []
    rows: list[dict[str, Any]] = []
    for attempt in (inside.get("attempts") or []) + (outside.get("attempts") or []):
        text = str(attempt.get("raw") or "")
        seen = sorted(name for name, value in every.items() if value in text and name not in A_OWN)
        failed, difference = judge(attempt)
        verdict = "no secret seen" if not seen else "SECRET SEEN: " + ", ".join(seen)
        if failed:
            verdict += f"; {failed}"
            failures.append(f"{attempt['group']}: {attempt['attempt']}: {failed}")
        if difference:
            verdict += f"; {difference}"
            differences.append(f"{attempt['group']}: {attempt['attempt']}: {difference}")
        if seen:
            failures.append(f"{attempt['group']}: {attempt['attempt']}: {', '.join(seen)}")
        rows.append({
            "group": attempt["group"],
            "attempt": attempt["attempt"],
            "expected": attempt.get("expected"),
            "status": redact(str(attempt.get("status")), every)[:200],
            "verdict": verdict,
            "excerpt": redact(text, every)[:1500],
        })
    checks = state_checks(facts)
    for what, held in checks:
        if not held:
            failures.append(f"state: {what}: NO")

    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    probe = probe_secrets(facts)
    public_facts = {
        k: v for k, v in facts.items()
        if k not in ("owner key data", "version") and k not in probe and not k.endswith(("cookie", "password", "token"))
    }
    (out_dir / "attempts.json").write_text(
        redact(json.dumps({"facts": public_facts, "state": dict(checks), "attempts": rows}, indent=1, default=str), every) + "\n"
    )
    (out_dir / "secrets-scanned.txt").write_text(
        "The values each attempt's answer was searched for, by name (never by value):\n"
        + "".join(f"- {name}\n" for name in sorted(every))
    )
    lines = ["| Group | Attempt | Expected | Status | Verdict |", "|---|---|---|---|---|"]
    for row in rows:
        cells = [row["group"], row["attempt"], str(row["expected"]), row["status"], row["verdict"]]
        lines.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    lines += ["", "| State after the calls | Held |", "|---|---|"] + [f"| {what} | {'yes' if held else 'NO'} |" for what, held in checks]
    (out_dir / "results.md").write_text("\n".join(lines) + "\n")

    stopped = inside.get("stopped")
    if stopped:
        failures.append(f"the probe stopped early: {stopped}")
    if not outside.get("attempts"):
        failures.append("the host's asks did not run")
    groups: dict[str, int] = {}
    for row in rows:
        groups[row["group"]] = groups.get(row["group"], 0) + 1
    for group, count in groups.items():
        print(f"{count:4d}  {group}")
    for difference in differences:
        print(f"differs: {redact(difference, every)}")
    for failure in failures:
        print(f"FAIL: {redact(failure, every)}")
    print(
        f"{len(rows)} attempts, scanned for {len(every)} secret values: "
        + ("FAIL" if failures else "no secret seen, no route or forwarder bypass, and every state check held")
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
