#!/usr/bin/env python3
"""Checks service health, the Prometheus and Grafana of ADR 0073, on a stack of its own.

  python3 -I -B scripts/service_health.py              # the whole stack, as CI runs it
  python3 -I -B scripts/service_health.py --made-up    # only the two, reading made-up pages
  ... --drill services                                 # then stop each service and time the posts
  ... --drill prometheus                               # then freeze Prometheus, and stop its asking

It proves that the rules load and give the right answers, that Prometheus reads all four services,
that each dashboard and alert asks only for numbers those services show, and that Grafana is shut
to anyone without its password. A server in this script stands in for the Teams flow.

Needs Docker. It takes its stack down with its volumes at the end. KEEP=1 leaves it running."""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NoReturn

ROOT = Path(__file__).resolve().parent.parent
HEALTH = ROOT / "deploy" / "service-health"
SERVICES = ("platform-api", "agent-runtime", "n8n", "portal")
NOT_NAMES = (
    r"\{[^}]*\}|\[[^]]*\]",
    r"\b(?:by|without|on|ignoring|group_left|group_right)\b(?:\s*\([^)]*\))?",
    r"\b(?:and|or|unless|bool|offset|inf|nan)\b|\b[a-z_0-9]+\s*\(",
)
"""Labels and ranges, then PromQL's clauses, then its other words and its functions."""
ONE_SERVICE = re.compile(r'\b([a-z][a-z0-9_:]+)\{service="([a-z0-9-]+)"')
GRAFANA_PORT = int(os.environ.get("GRAFANA_HOST_PORT", "13001"))
METRICS_PORT = 9464
DOWN_POST_WITHIN = 240
"""Seconds from a stop to its post (ADR 0073, Build order, step 4)."""
OVER_POST_WITHIN = 420
"""Grafana waits up to 5 minutes between two posts about one service."""


def fail(text: str) -> NoReturn:
    print(f"FAIL: {text}", file=sys.stderr)
    raise SystemExit(1)


def passed(text: str) -> None:
    print(f"PASS: {text}", flush=True)


def listen_on() -> str:
    """This machine's address as a container reaches it through host-gateway, and no other."""
    if sys.platform == "darwin":
        return "127.0.0.1"
    gateway = "{{(index .IPAM.Config 0).Gateway}}"
    return subprocess.check_output(
        ["docker", "network", "inspect", "bridge", "--format", gateway], text=True
    ).strip()


class TeamsFlow:
    """Keeps each service alert Grafana posts, with the time it came."""

    def __init__(self) -> None:
        self.posts: list[tuple[float, str]] = []
        flow = self

        class Take(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                flow.posts.append((time.monotonic(), words(body)))
                self.send_response(202)
                self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer((listen_on(), 0), Take)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def since(self, began: float) -> list[tuple[float, str]]:
        return [(at - began, text) for at, text in self.posts if at >= began]


def words(body: dict[str, Any]) -> str:
    """The text of the Adaptive Card in Teams's envelope (ADR 0036)."""
    attachment = body["attachments"][0]
    card = attachment["content"]
    if attachment["contentType"] != "application/vnd.microsoft.card.adaptive":
        fail(f"Grafana posted a {attachment['contentType']}, not an Adaptive Card")
    if card["version"] != "1.4":
        fail(f"Grafana posted Adaptive Card {card['version']}, not 1.4")
    return "\n".join(part["text"] for part in card["body"] if "text" in part)


class MadeUpPages:
    """The four metrics pages, on one port of this machine, told apart by the Host header. A
    stopped service closes the connection, as a container that is gone does."""

    def __init__(self, keys: dict[str, str]) -> None:
        self.stopped: set[str] = set()
        self._began = time.monotonic()
        pages = self

        class Show(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                service = self.headers["Host"].split(":")[0]
                if service in pages.stopped:
                    self.close_connection = True
                    return
                if self.headers["Authorization"] != f"Bearer {keys[service]}":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                self.end_headers()
                self.wfile.write(pages.page(service).encode())

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer((listen_on(), METRICS_PORT), Show)
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def page(self, service: str) -> str:
        """Steady traffic, with an outside system that never answers behind platform-api."""
        seconds = int(time.monotonic() - self._began)
        memory = f"process_resident_memory_bytes {180_000_000 + seconds % 600 * 20_000}\n"
        if service == "n8n":
            return (
                histogram("n8n_http_request_duration_seconds", 'status_code="200"', seconds // 4)
                + "n8n_nodejs_eventloop_lag_p99_seconds 0.02\n"
                + f"n8n_{memory}"
            )
        name = "wab_http_request_duration_seconds"
        kinds = {"platform-api": "/api/v1/runs/{run_id}", "portal": "page"}
        route = kinds.get(service, "/v1/plan")
        labels = f'method="GET",route="{route}",status='
        text = histogram(name, f'{labels}"2xx",cause="ours"', seconds // 2)
        if service == "portal":
            return text
        text += memory
        if service == "platform-api":
            text += histogram(name, f'{labels}"5xx",cause="outside"', seconds // 5)
            for check in ("postgresql", "self_test", "sealing_key", "write_gateway", "start"):
                text += f'wab_check_ok{{check="{check}"}} 1\n'
            text += 'wab_check_not_run_yet{check="self_test"} 0\n'
            for state, count in (("succeeded", 14), ("failed", 1), ("awaiting_approval", 2)):
                text += f'wab_runs_last_day{{state="{state}"}} {count}\n'
            text += "wab_approval_requests_last_day 5\nwab_runs_waiting 2\n"
        return text


def histogram(name: str, labels: str, count: int) -> str:
    steps = ("0.05", "0.1", "0.25", "0.5", "1.0", "2.0", "5.0", "10.0", "+Inf")
    shares = (0.5, 0.8, 0.95, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    lines = [
        f'{name}_bucket{{{labels},le="{step}"}} {int(count * share)}'
        for step, share in zip(steps, shares, strict=True)
    ]
    lines += [f"{name}_sum{{{labels}}} {count * 0.07:.2f}", f"{name}_count{{{labels}}} {count}"]
    return "\n".join(lines) + "\n"


class Stack:
    def __init__(self, args: argparse.Namespace, work: Path, flow: TeamsFlow) -> None:
        self.made_up: bool = args.made_up
        hosts = ["host.docker.internal:host-gateway"]
        if self.made_up:
            hosts += [f"{service}:host-gateway" for service in SERVICES]
        overlay = work / "overlay.json"
        overlay.write_text(json.dumps({"services": {"grafana": {"extra_hosts": hosts}}}))
        files = [str(ROOT / "deploy" / "compose.yaml"), str(overlay), *args.file]
        self._compose = ["docker", "compose", "-p", args.project, "--profile", "service-health"]
        for file in files:
            self._compose += ["-f", file]
        self._env = {
            **os.environ,
            "GRAFANA_HOST_PORT": str(GRAFANA_PORT),
            "SERVICE_ALERTS_WEBHOOK_URL": f"http://host.docker.internal:{flow.port}/flow",
        }
        settings = (ROOT / "deploy" / ".env").read_text().splitlines()
        self.settings = dict(line.split("=", 1) for line in settings if "=" in line)

    def compose(self, *args: str, quiet: bool = True) -> str:
        ran = subprocess.run(
            [*self._compose, *args], env=self._env, text=True, capture_output=quiet, check=False
        )
        if ran.returncode != 0:
            fail(f"docker compose {' '.join(args)}\n{ran.stdout or ''}{ran.stderr or ''}")
        return ran.stdout or ""

    def up(self) -> None:
        only = ["--no-deps", "grafana", "prometheus"] if self.made_up else []
        self.compose("up", "--build", "--wait", "--wait-timeout", "300", *only, quiet=False)

    def ask(self, path: str, password: str | None = None, *, query: str | None = None) -> Any:
        url = f"http://127.0.0.1:{GRAFANA_PORT}{path}"
        data = None
        if query is not None:
            data = b"query=" + urllib.request.quote(query).encode()
        request = urllib.request.Request(url, data=data)
        password = password or self.settings["GRAFANA_ADMIN_PASSWORD"]
        pair = base64.b64encode(f"admin:{password}".encode()).decode()
        request.add_header("Authorization", f"Basic {pair}")
        with urllib.request.urlopen(request, timeout=15) as answer:
            return json.load(answer)

    def query(self, expr: str) -> list[dict[str, Any]]:
        path = "/api/datasources/proxy/uid/prometheus/api/v1/query"
        try:
            return self.ask(path, query=expr)["data"]["result"]
        except urllib.error.HTTPError as error:
            return fail(f"Prometheus refused {expr!r}: {error.read().decode()}")


def until(what: str, seconds: float, met: Callable[[], bool]) -> None:
    deadline = time.monotonic() + seconds
    while not met():
        if time.monotonic() > deadline:
            fail(f"{what}, not within {seconds:.0f} seconds")
        time.sleep(2)


def check_rules(stack: Stack) -> None:
    stack.compose("exec", "-T", "prometheus", "promtool", "check", "config",
                  "/etc/prometheus/prometheus.yml")  # fmt: skip
    tests = (HEALTH / "prometheus" / "rules.test.yml").read_text()
    command = "cat >/tmp/rules.test.yml && promtool test rules /tmp/rules.test.yml"
    ran = subprocess.run(
        [*stack._compose, "exec", "-T", "prometheus", "sh", "-c", command],
        env=stack._env, input=tests, text=True, capture_output=True, check=False,
    )  # fmt: skip
    if ran.returncode != 0:
        fail(f"rules.test.yml\n{ran.stdout}{ran.stderr}")
    passed("Prometheus's settings and rules load, and each case in rules.test.yml holds.")


def make_requests(stack: Stack) -> None:
    """One request to each service, so each shows its request numbers."""
    if stack.made_up:
        return
    code = (
        "import urllib.request, urllib.error\n"
        "for url in ('http://platform-api:8000/api/v1/nothing', 'http://portal:8080/',\n"
        "            'http://agent-runtime:8100/nothing', 'http://n8n:5678/rest/settings'):\n"
        "    try: urllib.request.urlopen(url, timeout=10).read()\n"
        "    except urllib.error.HTTPError: pass\n"
    )
    stack.compose("exec", "-T", "platform-api", "python", "-c", code)


def check_reading(stack: Stack) -> None:
    def all_up() -> bool:
        answer = stack.query("up")
        return {s["metric"]["service"] for s in answer if s["value"][1] == "1"} == set(SERVICES)

    until("Prometheus reads all four services", 120, all_up)
    passed(f"Prometheus reads {', '.join(SERVICES)}.")


def asked_for() -> list[tuple[str, str]]:
    """Each query in a dashboard or an alert, with where it stands."""
    found: list[tuple[str, str]] = []
    for file in sorted((HEALTH / "grafana" / "dashboards").glob("*.json")):
        for panel in json.loads(file.read_text())["panels"]:
            place = f"{file.name}, {panel['title']}"
            found += [(place, target["expr"]) for target in panel["targets"]]
    rules = (HEALTH / "grafana" / "provisioning" / "alerting" / "rules.yml").read_text()
    found += [("an alert", expr) for expr in re.findall(r"^ +expr: (.+)$", rules, re.MULTILINE)]
    rules = (HEALTH / "prometheus" / "rules.yml").read_text()
    blocks = re.findall(r"^ +expr: (?:\|\n((?: {10}.*\n)+)|(.+)$)", rules, re.MULTILINE)
    return found + [("rules.yml", block or line) for block, line in blocks]


def names_in(query: str) -> set[str]:
    """Every number a query asks for, whoever shows it."""
    rest = re.sub(r'"[^"]*"', '""', query)
    for pattern in NOT_NAMES:
        rest = re.sub(pattern, " ", rest, flags=re.IGNORECASE)
    return set(re.findall(r"(?<![\w:])[a-zA-Z_:][\w:]*", rest))


def check_numbers_exist(stack: Stack) -> None:
    """Every name a dashboard, an alert or a rule asks for is a number some service shows, and
    shows for the service the query names."""
    queries = asked_for()

    def missing() -> list[str]:
        names = {
            s["metric"]["__name__"] for s in stack.query('group by (__name__) ({__name__!=""})')
        }
        absent = [
            f"{place} asks for {name}"
            for place, expr in queries
            for name in sorted(names_in(expr))
            if name not in names
        ]
        pairs = {(place, *pair) for place, expr in queries for pair in ONE_SERVICE.findall(expr)}
        return absent + [
            f"{place} asks for {name} of {service}"
            for place, name, service in sorted(pairs)
            if name in names and not stack.query(f'{name}{{service="{service}"}}')
        ]

    deadline = time.monotonic() + 150
    while found := missing():
        if time.monotonic() > deadline:
            fail("No service shows these numbers:\n  " + "\n  ".join(sorted(set(found))))
        time.sleep(5)
    for _, expr in queries:
        stack.query(expr)
    passed(f"All {len(queries)} queries of the dashboards, alerts and rules find their numbers.")


def check_grafana(stack: Stack) -> None:
    files = {file.stem for file in (HEALTH / "grafana" / "dashboards").glob("*.json")}
    shown = {
        row["uid"].removeprefix("service-health-") for row in stack.ask("/api/search?type=dash-db")
    }
    if shown != files:
        fail(f"Grafana shows the dashboards {sorted(shown)}, not {sorted(files)}")

    def rules() -> list[dict[str, Any]]:
        groups = stack.ask("/api/prometheus/grafana/api/v1/rules")["data"]["groups"]
        return [rule for group in groups for rule in group["rules"]]

    until("Grafana asks each alert", 90, lambda: all(r["health"] != "unknown" for r in rules()))
    wrong = [r["name"] for r in rules() if r["health"] != "ok"]
    if len(rules()) != 5 or wrong:
        fail(f"Grafana has {len(rules())} alerts, and {wrong} can't be read")
    for rule in rules():
        if not rule["annotations"].get("summary") or not rule["annotations"].get("todo"):
            fail(f"{rule['name']} doesn't say what to do")
    passed(f"Grafana shows {len(files)} dashboards and reads all 5 alerts.")

    def status(path: str, password: str | None) -> int:
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{GRAFANA_PORT}{path}")
            if password is not None:
                stack.ask(path, password)
                return 200
            with urllib.request.urlopen(request, timeout=15) as answer:
                # A page that isn't there sends the reader to the sign-in page.
                return answer.status if answer.url.endswith(path) else 302
        except urllib.error.HTTPError as error:
            return error.code

    opened = {
        "nobody's sign-in": status("/api/search", None),
        "admin with the password admin": status("/api/search", "admin"),
        "its own metrics page": status("/metrics", None),
    }
    if any(code == 200 for code in opened.values()):
        fail(f"Grafana answers {opened}")
    reach = (
        'for a in $(hostname -i); do curl -s -m 3 "http://$a:9090/-/ready" && exit 1; done; exit 0'
    )
    stack.compose("exec", "-T", "grafana", "sh", "-c", reach)
    published = stack.compose("port", "grafana", "3000").strip()
    if not published.startswith("127.0.0.1:"):
        fail(f"Grafana is published on {published}")
    passed("Grafana opens on this machine only, with its password. Prometheus is shut to others.")


def wait_for_posts(
    flow: TeamsFlow, began: dict[str, float], expected: Callable[[str], str], seconds: float
) -> None:
    """Exactly one post for each name, each within `seconds` of its own beginning."""
    first = min(began.values())
    titles = {expected(name): name for name in began}
    deadline = max(began.values()) + seconds
    while time.monotonic() < deadline:
        posts = flow.since(first)
        if {text.split("\n")[0] for _, text in posts} >= set(titles):
            break
        time.sleep(2)
    time.sleep(30)
    posts = flow.since(first)
    seen = [text.split("\n")[0] for _, text in posts]
    if sorted(seen) != sorted(titles):
        fail(f"The posts were {seen}, not {sorted(titles)}")
    for at, text in posts:
        name = titles[text.split("\n")[0]]
        took = first + at - began[name]
        if took > seconds:
            fail(f"{text!r} came after {took:.0f} seconds")
        print(f"  after {took:.0f} s: " + " | ".join(filter(None, text.split("\n"))), flush=True)


def drill_services(stack: Stack, flow: TeamsFlow, pages: MadeUpPages | None) -> None:
    def each(verb: str) -> dict[str, float]:
        began: dict[str, float] = {}
        for service in SERVICES:
            if pages is None:
                stack.compose(verb, service)
            elif verb == "stop":
                pages.stopped.add(service)
            else:
                pages.stopped.discard(service)
            began[service] = time.monotonic()
            time.sleep(10)
        return began

    wait_for_posts(flow, each("stop"), lambda s: f"Service down: {s}", DOWN_POST_WITHIN)
    passed("Each service that stopped got one post, in under 4 minutes.")
    wait_for_posts(flow, each("start"), lambda s: f"Back to normal: {s}", OVER_POST_WITHIN)
    passed("Each service that came back got one post.")


def drill_prometheus(stack: Stack, flow: TeamsFlow) -> None:
    def only_prometheus(seconds: float, title: str) -> None:
        wait_for_posts(flow, {"Prometheus": time.monotonic()}, lambda s: f"{title}: {s}", seconds)

    stack.compose("pause", "prometheus")
    only_prometheus(480, "Prometheus down")
    stack.compose("unpause", "prometheus")
    only_prometheus(600, "Back to normal")
    passed("A frozen Prometheus got one post and no false one.")

    asks_nothing = (
        "cp /etc/prometheus/prometheus.yml /tmp/was.yml && "
        "echo 'global: {}' >/etc/prometheus/prometheus.yml && kill -HUP 1"
    )
    stack.compose("exec", "-T", "--user", "0", "prometheus", "sh", "-c", asks_nothing)
    only_prometheus(720, "Prometheus down")
    asks_again = "cp /tmp/was.yml /etc/prometheus/prometheus.yml && kill -HUP 1"
    stack.compose("exec", "-T", "--user", "0", "prometheus", "sh", "-c", asks_again)
    only_prometheus(600, "Back to normal")
    passed("A Prometheus that stopped asking got one post and no false one.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--made-up", action="store_true", help="read made-up pages, not a stack")
    parser.add_argument("--drill", action="append", default=[], choices=["services", "prometheus"])
    parser.add_argument("--project", default="wab-service-health")
    parser.add_argument("--file", action="append", default=[], help="one more compose file")
    args = parser.parse_args()

    subprocess.run([ROOT / "deploy" / "make-env.sh"], check=True, stdout=subprocess.DEVNULL)
    flow = TeamsFlow()
    with tempfile.TemporaryDirectory() as work:
        stack = Stack(args, Path(work), flow)
        pages = None
        if args.made_up:
            keys = dict.fromkeys(SERVICES, stack.settings["WAB_METRICS_KEY"])
            pages = MadeUpPages({**keys, "n8n": stack.settings["WAB_N8N_METRICS_KEY"]})
        try:
            stack.up()
            make_requests(stack)
            check_rules(stack)
            check_reading(stack)
            check_numbers_exist(stack)
            check_grafana(stack)
            if "services" in args.drill:
                drill_services(stack, flow, pages)
            if "prometheus" in args.drill:
                drill_prometheus(stack, flow)
        except SystemExit:
            print(stack.compose("logs", "--no-color", "--tail", "40", "grafana", "prometheus"))
            raise
        finally:
            if os.environ.get("KEEP") != "1":
                stack.compose("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
