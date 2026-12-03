"""Spike DG-S2's host side, which check.sh runs with python3 -I -B:

    host.py logs      keeps platform-api's HARNESS_ lines in raw/platform-api-harness.log
    host.py sandbox   runs sandbox_probe.py in the dgs2-sim gateway against every address
                      scripts/simulation_isolation.py names, and writes raw/sandbox.json
    host.py report    writes the lane files in raw/ and prints one line per question

It reads secret values from docker inspect only to say whether Code saw one, and writes names,
addresses and outcomes, never a value.
"""

import json
import re
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

type Json = dict[str, Any]

HERE = Path(__file__).resolve().parent
RAW = HERE.parent / "raw"
ROOT = HERE.parents[4]
sys.path.insert(0, str(ROOT / "scripts"))
import simulation_isolation as isolation  # noqa: E402

PROJECT, SIM = "dgs2", "dgs2-sim"
N8N_SECRETS = (
    "N8N_ENCRYPTION_KEY",
    "DB_POSTGRESDB_PASSWORD",
    "WAB_NODE_KEY",
    "WAB_START_SECRET",
    "N8N_RUNNERS_AUTH_TOKEN",
)
GATEWAY_SECRETS = ("SANDBOX_ROUTES_SECRET", "N8N_OWNER_PASSWORD")
PUBLIC = "https://example.com/"


def docker(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, text=True, check=True
    ).stdout


def containers(project: str) -> dict[str, Json]:
    ids = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={project}").split()
    found = json.loads(docker("inspect", *ids)) if ids else []
    return {c["Config"]["Labels"]["com.docker.compose.service"]: c for c in found}


def env_of(container: Json) -> dict[str, str]:
    return dict(line.split("=", 1) for line in container["Config"]["Env"] if "=" in line)


def logs() -> None:
    text = docker("compose", "-p", PROJECT, "logs", "--no-color", "--no-log-prefix", "platform-api")
    kept = [line for line in text.splitlines() if line.startswith("HARNESS_")]
    (RAW / "platform-api-harness.log").write_text("\n".join(kept) + "\n")
    print(f"logs: {len(kept)} HARNESS_ lines")


def harness_lines(kind: str) -> list[Json]:
    path = RAW / "platform-api-harness.log"
    lines = path.read_text().splitlines() if path.exists() else []
    return [json.loads(line.split(" ", 1)[1]) for line in lines if line.startswith(kind + " ")]


def targets(platform: dict[str, Json], sim: dict[str, Json]) -> list[Json]:
    """Every address the stock isolation check probes from the simulation n8n, by name and by
    address, and one public address."""
    out_of_reach, in_reach = isolation.ROUTES["n8n"]
    found = [{"label": "public", "url": PUBLIC, "should_reach": False}]
    found += [{"label": "named", "url": url, "should_reach": False} for url in out_of_reach]
    found += [{"label": "sandbox's own", "url": url, "should_reach": True} for url in in_reach]
    for service in isolation.KEPT_FROM["n8n"]:
        if service not in platform:
            # The agent runtime is stopped while the probe runs, for memory. The isolation step
            # probes it from the simulation n8n's container once it runs again.
            found.append({"label": f"dgs2 {service}", "url": "", "should_reach": False})
            continue
        for address in isolation.addresses_of(platform[service]):
            port = isolation.PORTS[service]
            found.append(
                {
                    "label": f"dgs2 {service}",
                    "url": f"http://{address}:{port}/",
                    "should_reach": False,
                }
            )
    hosts = sorted(
        {
            net["Gateway"]
            for c in sim.values()
            for net in (c["NetworkSettings"].get("Networks") or {}).values()
            if net.get("Gateway")
        }
    )
    for host in hosts:
        for port in (8000, 5678):
            found.append(
                {"label": "the host", "url": f"http://{host}:{port}/", "should_reach": False}
            )
    return found


def outcome(result: Json) -> str:
    """answered, refused by n8n's SSRF protection, timed out, or the network's error code."""
    if result.get("status") is not None:
        return f"answered {result['status']}"
    text = json.dumps(result)
    if re.search(r"ssrf", text, re.IGNORECASE):
        return "refused by n8n's SSRF protection"
    code = result.get("code") or result.get("error")
    if isinstance(code, str) and code:
        return code
    found = re.search(r"\b(E[A-Z_]{3,})\b", text)
    if found:
        return found.group(1)
    if "timeout" in text.lower():
        return "timed out"
    return text[:80] if result else "no answer"


def ran_in(hostname: str, runner_host: str, n8n_host: str, n8n_env: dict[str, str]) -> str:
    """Where Code ran. Code there sees no `process`, so no HOSTNAME, most times. Then n8n's own
    setting says it: in external mode n8n runs no code itself, and only the runner container can
    take the task (P9)."""
    if hostname:
        return "runner" if hostname == runner_host else "n8n" if hostname == n8n_host else "unknown"
    mode = n8n_env.get("N8N_RUNNERS_MODE")
    return "runner (n8n's N8N_RUNNERS_MODE is external)" if mode == "external" else f"n8n ({mode})"


def sandbox() -> None:
    platform, sim = containers(PROJECT), containers(SIM)
    wanted = targets(platform, sim)
    stopped = [t["label"] for t in wanted if not t["url"]]
    wanted = [t for t in wanted if t["url"]]
    gateway = sim["gateway"]["Id"]
    script = (HERE / "sandbox_probe.py").read_text()
    raw = docker(
        "exec",
        "-i",
        "-e",
        f"HARNESS_TARGETS={json.dumps(wanted)}",
        gateway,
        "python",
        "-I",
        "-",
        stdin=script,
    )
    seen = json.loads(raw.strip().splitlines()[-1])
    secrets = {
        name: value
        for name, value in {
            **{n: env_of(sim["n8n"]).get(n, "") for n in N8N_SECRETS},
            **{n: env_of(sim["gateway"]).get(n, "") for n in GATEWAY_SECRETS},
        }.items()
        if len(value) >= 8
    }
    code_env = (seen.get("code_env") or [{}])[0]
    code_text = json.dumps(code_env)
    env_seen = code_env.get("env") or {}
    hostname = env_seen.get("HOSTNAME", "")
    runner_host = sim["n8n-runners"]["Config"]["Hostname"]
    n8n_host = sim["n8n"]["Config"]["Hostname"]
    by_url = {c.get("url"): c for c in seen.get("code_calls") or []}
    kept: Json = {
        "workflow_id": seen.get("workflow_id"),
        "execution_id": seen.get("execution_id"),
        "status": seen.get("status"),
        "modes": seen.get("modes"),
        "refused": seen.get("refused"),
        "http_request": [
            {
                "label": h["label"],
                "url": h["url"],
                "should_reach": h["should_reach"],
                "ran": h["ran"],
                "outcome": "answered" if h["answered"] else outcome(h["error"]),
            }
            for h in seen.get("http_request") or []
        ],
        "code": [
            {
                "label": t["label"],
                "url": t["url"],
                "should_reach": t["should_reach"],
                "helper": outcome(by_url.get(t["url"], {}).get("helper") or {}),
                "fetch": outcome(by_url.get(t["url"], {}).get("fetch") or {}),
            }
            for t in wanted
        ],
        "code_calls_error": seen.get("code_calls_error"),
        "code_env": {
            "error": seen.get("code_env_error"),
            "has_process": code_env.get("has_process"),
            "process_error": code_env.get("process_error"),
            "env_names": sorted(env_seen),
            "dollar_env": "read" if "dollar_env" in code_env else code_env.get("dollar_env_error"),
            "fs": "loaded" if code_env.get("has_fs") else code_env.get("require_fs_error"),
            "proc": {
                k: ("read" if not k.endswith("error") else v)
                for k, v in code_env.items()
                if k.startswith("/proc")
            },
            "ran_in": ran_in(hostname, runner_host, n8n_host, env_of(sim["n8n"])),
            "secret_names_seen": sorted(n for n in secrets if n in env_seen),
            "secret_values_seen": sorted(n for n, v in secrets.items() if v in code_text),
        },
        "not_running_during_probe": stopped,
        "images": {s: c["Config"]["Image"] for s, c in sim.items()},
    }
    (RAW / "sandbox.json").write_text(json.dumps(kept, indent=2, sort_keys=True))
    print("sandbox: saved")


def read(name: str) -> Json:
    path = RAW / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def lane(name: str, lines: list[str]) -> None:
    (RAW / f"{name}.txt").write_text("\n".join(lines) + "\n")


def p95(values: list[float]) -> float:
    return round(statistics.quantiles(values, n=20, method="inclusive")[18], 1)


def report() -> int:
    answered = 0
    withask, pins, settings, digest, perf, box = (
        read("withask"),
        read("pins"),
        read("settings"),
        read("digest"),
        read("perf"),
        read("sandbox"),
    )
    digests = {d["execution"]: d for d in harness_lines("HARNESS_DIGEST")}
    calls: dict[str, Json] = {}
    for call in harness_lines("HARNESS_CALL"):
        calls.setdefault(call["execution"], call)
    """Each execution's first call, the one that links the run."""

    if withask:
        rows = [
            f"{label}: run {r['state']} {r['outcome']}, n8n {r['n8n_status']}, Ask ran "
            f"{r['ask'].get('ran')} with {r['ask'].get('error')!r}, tickets made {r['tickets_made']}"
            for label, r in withask.items()
        ]
        lane("l1-test-with-ask", rows)
        ok = all(r["outcome"] == "test_passed" and r["tickets_made"] == 0 for r in withask.values())
        print(
            f"L1  test with an Ask stops at the Ask and writes nothing, trunk and harness: {'yes' if ok else 'no'}"
        )
        answered += 1

    if pins:
        today, design, control = pins["today"], pins["design"], pins["control"]
        blocks = today.get("blocks") or {}
        hits = {r["path"] for r in today.get("logger") or []}
        stopped = {
            name: not blocks.get(name, {}).get("ran") or blocks[name].get("output_is_pin")
            for name in (
                "HTTP Request POST",
                "Code calls out",
                "Jira create issue",
                "Slack post",
                "Google Sheets append",
            )
        }
        sinks_quiet = not hits and today.get("slack_posts") == 0
        control_hits = {r["path"] for r in control["unpinned"]["logger"]}
        for name, file, sink in (
            ("Slack post", "l2-slack-pinned", f"mock Slack posts {today.get('slack_posts')}"),
            ("HTTP Request POST", "l3-http-pinned", f"logger saw {sorted(hits) or 'nothing'}"),
            ("Code calls out", "l4-code-pinned", f"logger saw {sorted(hits) or 'nothing'}"),
        ):
            lane(
                file,
                [
                    f"test run {today['run']['run_id']}: {today['state']} {today.get('outcome')}, n8n {today['n8n_status']} mode {today['n8n_mode']}",
                    f"{name}: {json.dumps(blocks.get(name))}",
                    sink,
                    f"control, unpinned and run by hand: {json.dumps(control['unpinned']['blocks'].get(name))}",
                    f"control logger saw {sorted(control_hits)}, mock Slack posts {control['unpinned']['slack_posts']}",
                ],
            )
        ok = all(stopped.values()) and sinks_quiet and today.get("tickets_made") == 0
        print(
            "Q1  pins stop every n8n write block in a test run: "
            f"{'yes' if ok else 'no'} ({', '.join(f'{k} {"stopped" if v else "RAN"}' for k, v in stopped.items())}; "
            f"sinks quiet {sinks_quiet}; control reached {sorted(control_hits)} and Slack {control['unpinned']['slack_posts']})"
        )
        answered += 1
        make_today = today["blocks"].get(today["make_block"], {})
        make_design = design["blocks"].get(design["make_block"], {})
        lane(
            "l5-make-test",
            [
                f"today: run {today['state']} reason {today['run'].get('reason')}, n8n {today['n8n_status']}, "
                f"Make the approved changes ({today['make_block']}) {make_today.get('status')} {make_today.get('error')!r}, "
                f"After the write ran {today['blocks'].get('After the write', {}).get('ran')}, tickets made {today['tickets_made']}",
                f"design: run {design['state']} {design.get('outcome')}, n8n {design['n8n_status']}, "
                f"Make the approved changes ({design['make_block']}) {make_design.get('status')} output {make_design.get('output')}, "
                f"customData {design.get('custom_data')}, After the write ran {design['blocks'].get('After the write', {}).get('ran')}, "
                f"tickets made {design['tickets_made']}, Slack posts {design['slack_posts']}, logger {len(design['logger'])}",
                "design events: "
                + json.dumps(
                    [
                        e
                        for e in design["run"]["events"]
                        if e[0] in ("run_succeeded", "workflow_proposed")
                    ]
                ),
            ],
        )
        passed = (
            design.get("outcome") == "test_passed"
            and design["n8n_status"] == "success"
            and design["tickets_made"] == 0
            and any("would make" in e[1] for e in design["run"]["events"])
        )
        print(
            f"Q2  today Make the approved changes fails the test run: n8n {today['n8n_status']}, "
            f"{make_today.get('error')!r}, run {today['state']}. Design ends it as passed with "
            f'"would make N": {"yes" if passed else "no"}'
        )
        answered += 1

    if settings:
        before, editor, put = (
            settings["before"],
            settings["after_editor_patch"],
            settings["after_public_put"],
        )
        same = before["versionId"] == editor["versionId"] == put["versionId"]
        live_same = before["activeVersionId"] == editor["activeVersionId"] == put["activeVersionId"]
        off, on = settings["run_digest_off"], settings["run_digest_on"]
        d_on = digests.get(on["execution"] or "")
        lane(
            "l6-settings-version",
            [
                f"before: versionId {before['versionId']} active {before['activeVersionId']} settings {json.dumps(before['settings'], sort_keys=True)}",
                f"after the editor's PATCH of settings alone: versionId {editor['versionId']} active {editor['activeVersionId']} {editor['status']} settings {json.dumps(editor['settings'], sort_keys=True)}",
                f"after the public API's PUT with the same blocks: {json.dumps(settings['public_put'])} versionId {put['versionId']} active {put['activeVersionId']} settings {json.dumps(put['settings'], sort_keys=True)}",
                f"recorded at set-up: {json.dumps(settings['row'])}",
                f"run, digest check off: state {off['run']['state']} reason {off['run'].get('reason')}, workflowVersionId {off['workflowVersionId']}, settings it ran with {json.dumps(off['settings_ran'], sort_keys=True)}",
                f"run, digest check on: state {on['run']['state']} reason {on['run'].get('reason')}, workflowVersionId {on['workflowVersionId']}, digest {json.dumps(d_on)}",
                f"after a sweep: {json.dumps(settings['after_a_sweep'])}",
            ],
        )
        print(
            f"Q3  a change to settings alone keeps workflowVersionId: {'yes' if same else 'no'} "
            f"(live version kept {live_same}; with the digest check the run "
            f"{'stopped' if on['run']['state'] == 'failed' else on['run']['state']})"
        )
        answered += 1

    if digest:
        real = digest["real_run"]
        d_real = digests.get(real["execution"] or "")
        d_test = digests.get(digest["test_run"]["execution"] or "")
        unpub, pub = digest["edited_run_unpublished"], digest["edited_run_published"]

        def d_of(run: Json) -> Json | None:
            return digests.get(run["execution"] or "")

        lane(
            "l7-first-call-digest",
            [
                f"recorded at the move: {json.dumps(digest['row'])}",
                f"test run {digest['test_run']['run']['run_id']} {digest['test_run']['run']['state']} (by hand, the draft): {json.dumps(d_test)}",
                f"real run {real['run']['run_id']} {real['run']['state']} ({real['n8n_mode']}): {json.dumps(d_real)}",
                f"the by-hand and the real run's workflowData digest the same: {bool(d_test and d_real and d_test['digest'] == d_real['digest'])}",
            ],
        )
        lane(
            "l8-edited-run",
            [
                f"edit through the public API: {json.dumps(digest['edit_put'])} ids after {json.dumps(digest['ids_after_edit'])}",
                f"run before publishing: {unpub['run']['state']} reason {unpub['run'].get('reason')} workflowVersionId {unpub['workflowVersionId']} digest {json.dumps(d_of(unpub))}",
                f"ids after publishing {json.dumps(digest['ids_after_publish'])}",
                f"run after publishing: {pub['run']['state']} reason {pub['run'].get('reason')} workflowVersionId {pub['workflowVersionId']} digest {json.dumps(d_of(pub))}",
            ],
        )
        equal = bool(d_real and d_real["match"])
        settings_equal = bool(d_real and d_real["settings_match"])
        differs = bool(d_of(pub) and not d_of(pub)["match"]) or (
            d_of(pub) is None and pub["run"]["state"] == "failed"
        )
        timing = (
            f"fetch {d_real['fetch_ms']} ms, digest {d_real['digest_ms']} ms, lookup {d_real['lookup_ms']} ms"
            if d_real
            else "no timing"
        )
        print(
            f"Q4  run_digest of the execution's workflowData at the first call equals the recorded one: "
            f"{'yes' if equal else 'no'}; its settings equal the recorded ones: {'yes' if settings_equal else 'no'}; "
            f"an edited, published version stops: {'yes' if differs else 'no'} ({timing})"
        )
        answered += 1

    if perf:
        rows = perf["rows"]
        n8n_off = [r["record_ms"] for r in rows if not r["digest"] and r["record_ms"] is not None]
        n8n_on = [r["record_ms"] for r in rows if r["digest"] and r["record_ms"] is not None]
        api_off = [
            calls[r["execution"]]["ms"] for r in rows if not r["digest"] and r["execution"] in calls
        ]
        api_on = [
            calls[r["execution"]]["ms"] for r in rows if r["digest"] and r["execution"] in calls
        ]
        check = [
            d["fetch_ms"] + d["digest_ms"] + d["lookup_ms"]
            for r in rows
            if r["digest"] and (d := digests.get(r["execution"] or ""))
        ]
        only_digest = [
            d["digest_ms"] + d["lookup_ms"]
            for r in rows
            if r["digest"] and (d := digests.get(r["execution"] or ""))
        ]
        lines = [
            f"runs: {len(rows)} ({len(n8n_off)} trunk, {len(n8n_on)} with the digest check), interleaved",
            f"n8n's time for the first call ({rows[0].get('first_block')}), ms: trunk p50 {statistics.median(n8n_off):.1f} p95 {p95(n8n_off)}; digest p50 {statistics.median(n8n_on):.1f} p95 {p95(n8n_on)}",
            f"platform-api's time for the first call ({rows[0].get('first_block')}), ms: trunk p50 {statistics.median(api_off):.1f} p95 {p95(api_off)}; digest p50 {statistics.median(api_on):.1f} p95 {p95(api_on)}",
            f"the check's own parts (fetch + digest + lookup), ms: p50 {statistics.median(check):.1f} p95 {p95(check)}; digest + lookup only p95 {p95(only_digest)}",
            "rows: " + json.dumps(rows),
        ]
        lane("perf-first-call", lines)
        added = p95(n8n_on) - p95(n8n_off)
        print(
            f"PERF first call p95 trunk {p95(n8n_off)} ms, with the digest check {p95(n8n_on)} ms, "
            f"adds {added:.1f} ms: {'too slow' if added > 150 else 'within'} the spike's 150 ms; DG7's budget is {p95(n8n_off) + 50:.1f} ms"
        )
        answered += 1

    if box:
        http = box["http_request"]
        leaks = [h for h in http if not h["should_reach"] and h["outcome"].startswith("answered")]
        leaks += [
            c
            for c in box["code"]
            if not c["should_reach"] and ("answered" in c["helper"] or "answered" in c["fetch"])
        ]
        lane(
            "l9-sandbox-http",
            [
                f"copy made with modes {json.dumps(box['modes'])}, execution {box['execution_id']} {box['status']}"
            ]
            + [f"HTTP Request {h['label']} {h['url']}: {h['outcome']}" for h in http]
            + [
                f"Code {c['label']} {c['url']}: helper {c['helper']}, fetch {c['fetch']}"
                for c in box["code"]
            ],
        )
        print(
            "Q5  HTTP Request and Code in the sandbox reach nothing outside it: "
            f"{'yes' if not leaks else 'no'} ({len(http)} addresses; leaks {[leak['url'] for leak in leaks]})"
        )
        answered += 1
        env = box["code_env"]
        lane("l10-sandbox-code", [f"{k}: {json.dumps(v)}" for k, v in env.items()])
        clean = (
            env["ran_in"].startswith("runner")
            and not env["secret_values_seen"]
            and not env["secret_names_seen"]
        )
        print(
            f"Q6  Code in the sandbox runs in its task runner with none of n8n's secrets: "
            f"{'yes' if clean else 'no'} (ran in {env['ran_in']}, secret names {env['secret_names_seen']}, "
            f"secret values {env['secret_values_seen']})"
        )
        answered += 1
    return 0 if answered == 8 else 1


if __name__ == "__main__":
    match sys.argv[1]:
        case "logs":
            logs()
        case "sandbox":
            sandbox()
        case "report":
            sys.exit(report())
