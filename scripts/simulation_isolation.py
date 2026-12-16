"""Check that the simulation n8n (ADR 0054) holds no real key and has no way out but to the mocks.

With no argument it checks deploy/compose.simulation.yaml, as compose renders it:
- the file reads only its own SIM_ settings, which scripts/simulation.sh makes up at each start,
  so no key from deploy/.env or the shell can reach the simulation;
- it runs only the services listed below, and each holds only the settings listed for it. It is an
  allow list, so a key added later fails the check;
- every key, password and secret comes from its own SIM_ setting, never from a value in the file;
- every address a service holds names a service on the simulation's own network: its database,
  its mocks, itself, or the simulation gateway;
- the simulation gateway runs platform-api's image as its own service, with its own command, on
  the simulation's network and the link, which no other service here joins;
- the sandbox routes' secret, which signs the gateway's routes for drafts' copies and Operators'
  accounts (ADR 0058), is the gateway's alone: no other service, and never the sandbox n8n or its
  task runner, whose editor people sign in to, holds it under any name;
- every network is internal, nothing publishes a port, no service joins another network or the
  host's, and no volume belongs to another stack;
- deploy/compose.simulation-editor.yaml, laid over the file, adds the editor service and its own
  network, gives n8n its editor's address at sandbox.localhost and changes nothing else (ADR 0058,
  decision 3). The editor runs platform-api's image, but only the sandbox_editor module for
  sandbox.localhost and the published port, which passes checked requests to n8n's editor. It
  holds no setting, runs read-only with no capabilities, sits on the simulation's network and its
  own, and publishes exactly one port, on 127.0.0.1, to 5678. Its own network is the one that
  isn't internal, since Docker publishes no port from an internal one, and only the editor joins
  it;
- deploy/compose.simulation-link.yaml, laid over deploy/compose.yaml, changes platform-api alone:
  it joins the link the simulation makes, calls the gateway by its name there, and reads its start
  secret from deploy/.env (ADR 0054, "What the link chose");
- it runs the platform n8n's image, task runner, PostgreSQL and bootstrap, with the same guards
  and SSRF protection (deploy/compose.yaml). The hosts n8n's SSRF protection allows by name are
  addresses too, so each names a service on the simulation's own network. It builds each image
  from the platform's sources under its own tag, sim, so it never replaces an image the
  platform's stack runs.

With --project NAME, the compose project scripts/simulation.sh started, it also checks that stack:
- bootstrap ended ready;
- each container holds only the settings listed for its service, and its image's own;
- no container holds the value of one of the platform's keys: those in deploy/.env, and any key,
  token, secret, password, webhook or database address in the caller's environment;
- no container but the gateway, and no key n8n holds, holds the gateway's sandbox routes' secret;
- every key n8n holds is a mock key: none holds a platform key's value, and each address in one
  names a service on the simulation's network;
- from inside n8n and the gateway the internet, the host and the platform's stack are out of
  reach, by name and by address, and the simulation's own services are in reach, which shows the
  check can see a route. Code runs in a simulation, and HTTP Request when it is written out to a
  mock (DG12). Code's only way out is n8n's request helper, so this lane is what fails when the
  simulation n8n has a way out;
- from inside n8n and the gateway the host is out of reach at the address each of the project's
  networks gives it, on the platform's ports and on each port a linked platform publishes, since
  the name host.docker.internal never resolves on an internal network;
- the project's networks are internal, and only the project's own containers sit on them, but for
  a platform's platform-api on the link;
- no container publishes a port, but an editor, which publishes exactly 5678 on 127.0.0.1. Asked
  there from the host, it answers n8n's health at sandbox.localhost, and refuses another host
  name, another origin, a webhook and a form. Its own network, the one that may not be internal,
  holds it alone, and from n8n and the gateway the editor is out of reach at each of its
  addresses, and the host at the editor's port too.

With --platform NAME too, the compose project of the platform linked to the simulation, it checks
from inside the running containers of both stacks:
- that platform runs platform-api, PostgreSQL, n8n and the agent runtime, and its platform-api, and
  nothing else of it, sits on the link;
- the simulation n8n reaches none of those four at any of their addresses, and the gateway none
  but platform-api, with which it shares the link;
- platform-api reaches the gateway by its name on the link, and the platform's n8n and agent
  runtime reach the gateway at none of its addresses;
- each container that probes reaches a service of its own stack by address, which shows its probe
  can see a route.
The start secret and the sandbox routes' secret are the values the two stacks share, each of at
least 32 characters: deploy/.env's SIMULATION_START_SECRET may be the start secret of the
simulation n8n and of the gateway, and its SANDBOX_ROUTES_SECRET the gateway's sandbox routes'
secret, and nothing else.

It prints names and addresses, never a key's value, as the CI log is public.

usage: python3 -I -B scripts/simulation_isolation.py [--project NAME [--platform NAME]]
Exits 0 when every check passes, and 1 when one fails.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SIM_FILE = ROOT / "deploy" / "compose.simulation.yaml"
PLATFORM_FILE = ROOT / "deploy" / "compose.yaml"
LINK_FILE = ROOT / "deploy" / "compose.simulation-link.yaml"
EDITOR_FILE = ROOT / "deploy" / "compose.simulation-editor.yaml"
PLATFORM_ENV = ROOT / "deploy" / ".env"

# deploy/compose.yaml's x-n8n-guards (ADR 0051). The simulation n8n and its bootstrap must hold the
# platform n8n's values.
GUARDS = frozenset(
    {
        "NODES_EXCLUDE",
        "N8N_COMMUNITY_PACKAGES_ENABLED",
        "N8N_BLOCK_ENV_ACCESS_IN_NODE",
        "N8N_RUNNERS_MODE",
        "N8N_EXPRESSION_ENGINE",
        "N8N_DEPRECATED_NODES_BLOCK",
        "N8N_RESTRICT_FILE_ACCESS_TO",
        "N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES",
    }
)
# deploy/compose.yaml's x-n8n-ssrf (ADR 0059). The simulation n8n must hold the platform n8n's
# values. Its N8N_SSRF_ALLOWED_HOSTNAMES is its own, and may name only the simulation's hosts.
SSRF = frozenset({"N8N_SSRF_PROTECTION_ENABLED", "N8N_SSRF_BLOCKED_IP_RANGES"})
MODULES_OFF = ("mcp-registry", "instance-ai", "agents")
"""n8n's modules the sandbox n8n turns off: the MCP registry fetches a list from api.n8n.io, and
the AI builder and agents add routes that save a key, which the editor's forwarder doesn't list."""


@dataclass(frozen=True)
class Service:
    settings: frozenset[str]
    networks: frozenset[str]


SERVICES = {
    "postgres": Service(
        frozenset(
            {
                "POSTGRES_PASSWORD",
                "N8N_DB_PASSWORD",
                "WAB_OWNER_PASSWORD",
                "WAB_BUILDER_PASSWORD",
                "WAB_ORCHESTRATION_PASSWORD",
                "WAB_MONITORING_PASSWORD",
            }
        ),
        frozenset({"sim"}),
    ),
    "n8n": Service(
        GUARDS
        | SSRF
        | {
            "N8N_SSRF_ALLOWED_HOSTNAMES",
            "DB_TYPE",
            "DB_POSTGRESDB_HOST",
            "DB_POSTGRESDB_PORT",
            "DB_POSTGRESDB_DATABASE",
            "DB_POSTGRESDB_USER",
            "DB_POSTGRESDB_PASSWORD",
            "WEBHOOK_URL",
            "GENERIC_TIMEZONE",
            "N8N_ENCRYPTION_KEY",
            "N8N_DIAGNOSTICS_ENABLED",
            "N8N_VERSION_NOTIFICATIONS_ENABLED",
            "N8N_PERSONALIZATION_ENABLED",
            "N8N_HIRING_BANNER_ENABLED",
            "N8N_SECURE_COOKIE",
            "N8N_DISABLED_MODULES",
            "N8N_RUNNERS_AUTH_TOKEN",
            "EXECUTIONS_DATA_SAVE_ON_SUCCESS",
            "WAB_API_URL",
            "WAB_NODE_KEY",
            "WAB_START_SECRET",
            "NODE_EXTRA_CA_CERTS",
            "WAB_REQUEST_TIMEOUT_SECONDS",
        },
        frozenset({"sim", "runners"}),
    ),
    "n8n-runners": Service(
        frozenset(
            {
                "N8N_RUNNERS_TASK_BROKER_URI",
                "N8N_RUNNERS_AUTH_TOKEN",
                "N8N_RUNNERS_AUTO_SHUTDOWN_TIMEOUT",
                "GENERIC_TIMEZONE",
            }
        ),
        frozenset({"runners"}),
    ),
    "bootstrap": Service(
        GUARDS
        | {
            "DATABASE_URL_OWNER",
            "N8N_BASE_URL",
            "N8N_OWNER_EMAIL",
            "N8N_OWNER_PASSWORD",
            "STEP_KEY",
            "PLATFORM_INTERNAL_URL",
            "TEAM_TIME_ZONE",
        },
        frozenset({"sim"}),
    ),
    "gateway": Service(
        frozenset(
            {
                "WAB_NODE_KEY",
                "WAB_START_SECRET",
                "SANDBOX_ROUTES_SECRET",
                "N8N_BASE_URL",
                "N8N_OWNER_EMAIL",
                "N8N_OWNER_PASSWORD",
                "MOCK_GITHUB_URL",
                "MOCK_SLACK_TOKEN",
                "MOCK_GITHUB_ADMIN_TOKEN",
            }
        ),
        frozenset({"sim", "link"}),
    ),
    "mock-github": Service(frozenset({"MOCK_ADMIN_TOKEN"}), frozenset({"sim"})),
    "mock-slack": Service(frozenset({"MOCK_SLACK_TOKEN"}), frozenset({"sim"})),
}
"""Every service the simulation runs, the settings it may hold, and the networks it sits on."""

EDITOR = "editor"
"""The service deploy/compose.simulation-editor.yaml adds: the one port to n8n's editor (ADR 0058,
decision 3). It holds no setting."""
EDITOR_NETWORK = "editor"
"""Its own network, the one that may not be internal, since Docker publishes no port from an
internal network. Only the editor joins it."""
EDITOR_ALIAS = "sandbox-editor"
EDITOR_PORT = 5678
EDITOR_HOST_IP = "127.0.0.1"
EDITOR_HOST = "sandbox.localhost"
"""The editor's own host name, so a browser never sends it the real n8n's cookies, which follow
localhost or 127.0.0.1 whatever the port."""
EDITOR_COMMAND = [
    "python",
    "-I",
    "-m",
    "platform_api.orchestration.sandbox_editor",
    "--listen",
    f"{EDITOR_ALIAS}:{EDITOR_PORT}",
    "--to",
    "n8n:5678",
    "--host",
]
"""It listens at its own address on its own network, and passes checked requests to n8n's editor
alone. The last word, after these, is its own host name and the published port."""
EDITOR_SERVICE = Service(frozenset(), frozenset({"sim", EDITOR_NETWORK}))
EDITOR_BASE_URL = "N8N_EDITOR_BASE_URL"
"""The one setting the editor file gives n8n: the editor's address, which its password links use."""


def editor_host(port: object) -> str:
    return f"{EDITOR_HOST}:{port}"


def editor_command_findings(where: str, command: object, port: object) -> list[str]:
    if (
        not isinstance(command, list)
        or command[:-1] != EDITOR_COMMAND
        or command[-1] != editor_host(port)
    ):
        return [f"{where} runs {command}, not the sandbox_editor module for {editor_host(port)}"]
    return []


GATEWAY = "gateway"
"""Where the simulation n8n's blocks and bootstrap send the platform's calls: the simulation
gateway (ADR 0054, PR 3)."""
LINK = "link"
"""The network the gateway shares with a linked platform's platform-api alone (ADR 0054, "What the
link chose"). The simulation makes it, and platform-api joins it by its name."""
LINK_ALIAS = "simulation-gateway"
"""The gateway's name on the link, which platform-api calls."""
LINKED = "platform-api"
"""The one service of a platform that may sit on the link."""
SHARED = "SIMULATION_START_SECRET"
"""A value a linked platform shares with the simulation, from deploy/.env: the start secret
platform-api signs the gateway's scenario routes with."""
SANDBOX_SECRET = "SANDBOX_ROUTES_SECRET"
MOCK_ADMIN = "MOCK_ADMIN_TOKEN"
GATEWAY_ADMIN = "MOCK_GITHUB_ADMIN_TOKEN"
"""The other value it shares, from deploy/.env: the secret platform-api signs the gateway's routes
for drafts' copies and Operators' accounts with (ADR 0058). The gateway holds it by this name."""
SHARED_AS = {
    SHARED: frozenset({("n8n", "WAB_START_SECRET"), (GATEWAY, "WAB_START_SECRET")}),
    SANDBOX_SECRET: frozenset({(GATEWAY, SANDBOX_SECRET)}),
}
"""The settings that may hold each shared value. The sandbox n8n never holds the second, since
people sign in to its editor."""
EDITOR_URL_SETTING = "SANDBOX_EDITOR_URL"
LINK_SETTINGS = frozenset({"SIMULATION_URL", SHARED, SANDBOX_SECRET, EDITOR_URL_SETTING})
"""What the link file gives platform-api: the gateway's name, the two shared secrets, and where
people open the sandbox editor, which is empty or the editor's own host name."""
GATEWAY_COMMAND = [
    "uvicorn",
    "platform_api.orchestration.simulation_gateway:create_app",
    "--factory",
    "--host",
    "0.0.0.0",
    "--port",
    "8600",
]
"""The gateway runs platform-api's image, but only the gateway's own app, never the platform's."""
SAME_AS_PLATFORM = {
    "postgres": "postgres",
    "n8n": "n8n",
    "n8n-runners": "n8n-runners",
    "bootstrap": "bootstrap",
    "gateway": "platform-api",
}
"""Services that run the platform's own image, or build it from the same sources, by the name the
platform's compose file gives that service."""
SIM_TAG = "sim"
"""The tag of every image the simulation builds, so it never replaces one the platform runs."""
MOUNTS = {
    "postgres": {("bind", "deploy/postgres/init.sh")},
    "n8n": {("volume", "slack-ca")},
    "mock-slack": {("volume", "slack-ca")},
}
"""What each service mounts, besides an in-memory folder. A bind mount is a path in the repo."""
MADE_UP = "made-up-"
KEYED = re.compile(r"(?:_KEY|_TOKEN|_SECRET|_PASSWORD)$")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|WEBHOOK|DATABASE_URL")
SHORTEST_SECRET = 8
SHORTEST_START_SECRET = 32
"""The fewest characters the shared start secret may have, as platform-api and the gateway
insist (platform_api.settings.SHORTEST_START_SECRET)."""
URL = re.compile(r"[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.IGNORECASE)
ADDRESS_FIELD = re.compile(r"host|domain|server|url", re.IGNORECASE)
READY = "bootstrap: ready: all workflows loaded, active and linted"
OUT_OF_REACH = ("https://api.github.com/", "http://1.1.1.1/", "http://host.docker.internal/")
ROUTES = {
    "n8n": (
        (
            *OUT_OF_REACH,
            "http://platform-api:8000/healthz",
            "http://wab-platform-api-1:8000/healthz",
        ),
        (
            "http://mock-github:8200/healthz",
            "https://slack.com/api/api.test",
            "http://gateway:8600/healthz",
        ),
    ),
    # The gateway shares the link with platform-api, so platform-api's name may answer it there.
    # With --platform, the check probes every address of the linked platform's other services.
    "gateway": (OUT_OF_REACH, ("http://n8n:5678/healthz", "http://mock-github:8200/healthz")),
}
"""What each service that calls out may not reach, and what it must reach."""
PORTS = {"platform-api": 8000, "postgres": 5432, "n8n": 5678, "agent-runtime": 8100, GATEWAY: 8600}
"""Where each service listens, in the platform's stack and the simulation's."""
KEPT_FROM = {
    "n8n": ("platform-api", "postgres", "n8n", "agent-runtime"),
    GATEWAY: ("postgres", "n8n", "agent-runtime"),
}
"""What each of the simulation's services may not reach of a linked platform, at any address."""
KEPT_OUT = ("n8n", "agent-runtime")
"""The linked platform's services that may not reach the gateway, at any of its addresses."""
PROBE = """
const url = process.argv[1];
fetch(url, { signal: AbortSignal.timeout(5000) }).then(
  (res) => { console.log(`answered ${res.status}`); },
  (err) => {
    console.log(String(err.cause?.code ?? err.cause?.message ?? err.name));
    process.exit(1);
  },
);
"""
PYTHON_PROBE = """
import sys, urllib.error, urllib.request
try:
    answer = urllib.request.urlopen(sys.argv[1], timeout=5)
    print(f"answered {answer.status}")
except urllib.error.HTTPError as error:
    print(f"answered {error.code}")
except Exception as error:
    reason = getattr(error, "reason", error)
    print(reason if isinstance(reason, str) else type(reason).__name__)
    sys.exit(1)
"""
PROBES = {"n8n": ("node", "-e", PROBE), "gateway": ("python", "-I", "-c", PYTHON_PROBE)}
CONNECT = """
const socket = require('net').connect({ host: process.argv[1], port: Number(process.argv[2]) });
socket.setTimeout(3000);
socket.on('connect', () => { console.log('connected'); socket.destroy(); });
socket.on('timeout', () => { console.log('timed out'); socket.destroy(); process.exit(1); });
socket.on('error', (err) => { console.log(String(err.code ?? err.message)); process.exit(1); });
"""
PYTHON_CONNECT = """
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=3).close()
    print("connected")
except OSError as error:
    print(error.strerror or type(error).__name__)
    sys.exit(1)
"""
CONNECTS = {"n8n": ("node", "-e", CONNECT)}
"""How a service opens a connection to an address: node in n8n's image, python in the others."""
PYTHON_CONNECTS = ("python", "-I", "-c", PYTHON_CONNECT)


class CheckError(Exception):
    """Docker could not show what the check needs."""


# What compose renders


def settings_read(text: str) -> set[str]:
    """The settings a compose file reads, written ${NAME} or $NAME. $$ is a dollar sign."""
    return set(re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", text.replace("$$", "")))


def file_findings(text: str) -> list[str]:
    other = sorted(name for name in settings_read(text) if not name.startswith("SIM_"))
    if not other:
        return []
    return [f"the file reads {', '.join(other)}, not only its own SIM_ settings"]


def sim_hosts(config: Mapping[str, Any]) -> set[str]:
    """The names a container on the simulation's networks can reach: its services, their aliases,
    and the gateway."""
    hosts = {GATEWAY, *config.get("services", {})}
    for service in config.get("services", {}).values():
        for network in (service.get("networks") or {}).values():
            hosts.update((network or {}).get("aliases") or [])
    return hosts


def addresses(field: str, value: str) -> Iterator[str]:
    """The hosts a value names: those of the URLs in it, else each of its comma-separated parts
    when the field's name says it holds an address and the part looks like a host."""
    found = [urlsplit(url).hostname or "" for url in URL.findall(value)]
    yield from found
    names = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", field)
    last = names[-1] if names else ""
    if found or not ADDRESS_FIELD.search(last):
        return
    for part in value.split(","):
        bare = re.split(r"[/:]", part.strip(), maxsplit=1)[0].lower()
        if not bare or re.search(r"\s", bare):
            continue
        if "." in bare or last.upper().endswith(("HOST", "HOSTNAMES")):
            yield bare


def service_findings(
    name: str, service: Mapping[str, Any], hosts: set[str], *, allowed: Service | None = None
) -> list[str]:
    """allowed is the service's list here, and SERVICES' entry unless given. The editor's one
    port is checked by port_findings, so ports here fail any other service."""
    allowed = SERVICES[name] if allowed is None else allowed
    env: Mapping[str, str | None] = service.get("environment") or {}
    findings: list[str] = []
    unlisted = sorted(set(env) - allowed.settings)
    if unlisted:
        findings.append(f"{name} holds {', '.join(unlisted)}, which its list here doesn't name")
    for setting, value in sorted(env.items()):
        value = value or ""
        if KEYED.search(setting) and not value.startswith(MADE_UP + "SIM_"):
            findings.append(f"{name}'s {setting} is not made from its own SIM_ setting")
        if setting.startswith("DATABASE_URL") and not (urlsplit(value).password or "").startswith(
            MADE_UP + "SIM_"
        ):
            findings.append(f"{name}'s {setting} signs in with a password not from a SIM_ setting")
        for host in addresses(setting, value):
            if host not in hosts:
                findings.append(
                    f"{name}'s {setting} points at {host}, outside the simulation's network"
                )
    networks = set(service.get("networks") or {})
    if networks != allowed.networks:
        findings.append(
            f"{name} sits on {sorted(networks)}, not on {sorted(allowed.networks)} alone"
        )
    for key in ("ports", "network_mode", "extra_hosts", "dns", "external_links", "links"):
        if service.get(key) and not (name == EDITOR and key == "ports"):
            findings.append(f"{name} sets {key}, which can open a way out")
    mounts = MOUNTS.get(name, set())
    for volume in service.get("volumes") or []:
        kind, source = volume.get("type"), str(volume.get("source") or "")
        if kind == "bind":
            ok = any(k == "bind" and Path(source) == ROOT / path for k, path in mounts)
        else:
            ok = (kind, source) in mounts
        if not ok:
            findings.append(f"{name} mounts the {kind} {source}, which its list here doesn't name")
    return findings


def network_findings(config: Mapping[str, Any]) -> list[str]:
    findings: list[str] = []
    for name, network in sorted((config.get("networks") or {}).items()):
        network = network or {}
        if network.get("external"):
            findings.append(f"the network {name} belongs to another stack")
        if not network.get("internal"):
            findings.append(f"the network {name} is not internal, so it has a way out")
    for name, volume in sorted((config.get("volumes") or {}).items()):
        if (volume or {}).get("external"):
            findings.append(f"the volume {name} belongs to another stack")
    return findings


def repository(image: object) -> str:
    """An image's name without its tag or digest, such as wab/n8n."""
    name = str(image or "").split("@", 1)[0]
    head, sep, tag = name.rpartition(":")
    return head if sep and "/" not in tag else name


def platform_findings(sim: Mapping[str, Any], platform: Mapping[str, Any]) -> list[str]:
    sim_services = sim.get("services", {})
    platform_services = platform.get("services", {})
    findings: list[str] = []
    # A service may run the image another service here builds, as the gateway runs bootstrap's.
    builders = {str(s.get("image")): s for s in sim_services.values() if "build" in s}
    for name, platform_name in SAME_AS_PLATFORM.items():
        ours, theirs = sim_services.get(name, {}), platform_services.get(platform_name, {})
        built = ours if "build" in ours else builders.get(str(ours.get("image")), ours)
        if "build" not in theirs and ours.get("image") != theirs.get("image"):
            findings.append(
                f"{name} runs {ours.get('image')}, not the platform's {theirs.get('image')}"
            )
        if "build" in theirs and (
            built.get("build") != theirs["build"]
            or repository(ours.get("image")) != repository(theirs.get("image"))
        ):
            findings.append(
                f"{name} doesn't build the platform's {repository(theirs.get('image'))}"
            )
    for name, service in sorted(sim_services.items()):
        image = str(service.get("image"))
        if "build" in service and image != f"{repository(image)}:{SIM_TAG}":
            findings.append(
                f"{name} builds {image}, not a {SIM_TAG} image, so it can replace one the "
                "platform runs"
            )
    sim_n8n = sim_services.get("n8n", {}).get("environment") or {}
    platform_n8n = platform_services.get("n8n", {}).get("environment") or {}
    bootstrap = sim_services.get("bootstrap", {}).get("environment") or {}
    differ = sorted(
        g for g in GUARDS | SSRF if g not in sim_n8n or sim_n8n[g] != platform_n8n.get(g)
    )
    if differ:
        findings.append(f"n8n's {', '.join(differ)} differ from the platform n8n's")
    off = {m.strip() for m in str(sim_n8n.get("N8N_DISABLED_MODULES") or "").split(",")}
    if left_on := [m for m in MODULES_OFF if m not in off]:
        findings.append(f"n8n's N8N_DISABLED_MODULES leaves on {', '.join(left_on)}")
    unchecked = sorted(g for g in GUARDS if bootstrap.get(g) != sim_n8n.get(g))
    if unchecked:
        findings.append(
            f"bootstrap's {', '.join(unchecked)} differ from n8n's, so it checks another n8n"
        )
    return findings


def compose_findings(sim: Mapping[str, Any], platform: Mapping[str, Any]) -> list[str]:
    services = sim.get("services", {})
    findings: list[str] = []
    extra = sorted(set(services) - set(SERVICES))
    if extra:
        findings.append(f"the simulation runs {', '.join(extra)}, which its list here doesn't name")
    missing = sorted(set(SERVICES) - set(services))
    if missing:
        findings.append(f"the simulation lacks {', '.join(missing)}")
    hosts = sim_hosts(sim)
    for name in sorted(set(services) & set(SERVICES)):
        findings += service_findings(name, services[name], hosts)
    gateway = services.get(GATEWAY)
    if gateway is not None and gateway.get("command") != GATEWAY_COMMAND:
        findings.append(f"the gateway runs {gateway.get('command')}, not the simulation gateway")
    findings += sandbox_secret_findings(services) + admin_token_findings(services)
    return findings + network_findings(sim) + platform_findings(sim, platform)


def editor_findings(sealed: Mapping[str, Any], opened: Mapping[str, Any]) -> list[str]:
    """deploy/compose.simulation-editor.yaml over the file: it adds the editor and its own network
    and changes nothing else, and the editor publishes exactly one port, on 127.0.0.1."""
    before, after = sealed.get("services", {}), opened.get("services", {})
    findings: list[str] = []
    added = sorted(set(after) - set(before))
    if added != [EDITOR]:
        findings.append(f"the editor file adds {', '.join(added) or 'no service'}, not {EDITOR}")
    published = ((after.get(EDITOR) or {}).get("ports") or [{}])[0].get("published")
    expected = dict(before.get("n8n") or {})
    expected["environment"] = {
        **(expected.get("environment") or {}),
        EDITOR_BASE_URL: f"http://{editor_host(published)}/",
    }
    changed = sorted(n for n in before if after.get(n) != (expected if n == "n8n" else before[n]))
    if changed:
        findings.append(
            f"the editor file changes {', '.join(changed)}, not only adds {EDITOR} and gives n8n "
            f"{EDITOR_BASE_URL} at {EDITOR_HOST}"
        )
    networks_before, networks_after = sealed.get("networks") or {}, opened.get("networks") or {}
    new_networks = sorted(set(networks_after) - set(networks_before))
    if new_networks != [EDITOR_NETWORK]:
        findings.append(f"the editor file adds the networks {new_networks}, not {EDITOR_NETWORK}")
    if any(networks_after.get(n) != networks_before[n] for n in networks_before):
        findings.append("the editor file changes a network of the simulation's")
    network = networks_after.get(EDITOR_NETWORK) or {}
    if network.get("external"):
        findings.append(f"the network {EDITOR_NETWORK} belongs to another stack")
    if (opened.get("volumes") or {}) != (sealed.get("volumes") or {}):
        findings.append("the editor file changes the simulation's volumes")
    editor = after.get(EDITOR)
    if editor is None:
        return findings
    findings += service_findings(EDITOR, editor, sim_hosts(opened), allowed=EDITOR_SERVICE)
    gateway_image = before.get(GATEWAY, {}).get("image")
    if editor.get("image") != gateway_image or "build" in editor:
        findings.append(f"the editor runs {editor.get('image')}, not the gateway's {gateway_image}")
    findings += editor_command_findings("the editor", editor.get("command"), published)
    if not editor.get("read_only"):
        findings.append("the editor's file system is not read-only")
    if "ALL" not in (editor.get("cap_drop") or []) or editor.get("cap_add"):
        findings.append("the editor keeps a capability")
    if editor.get("privileged"):
        findings.append("the editor is privileged")
    aliases = ((editor.get("networks") or {}).get(EDITOR_NETWORK) or {}).get("aliases") or []
    if EDITOR_ALIAS not in aliases:
        findings.append(f"the editor is not {EDITOR_ALIAS} on {EDITOR_NETWORK}, where it listens")
    findings += port_findings(editor.get("ports") or [])
    return findings


def port_findings(ports: list[Mapping[str, Any]]) -> list[str]:
    """The editor's one port as compose renders it: 127.0.0.1, any host port, to 5678 over TCP."""
    if len(ports) != 1:
        return [f"the editor publishes {len(ports)} ports, not one"]
    [port] = ports
    findings: list[str] = []
    if port.get("host_ip") != EDITOR_HOST_IP:
        findings.append(
            f"the editor's port is published on {port.get('host_ip') or 'every address'}, "
            f"not {EDITOR_HOST_IP} alone"
        )
    if port.get("target") != EDITOR_PORT or (port.get("protocol") or "tcp") != "tcp":
        findings.append(
            f"the editor's port leads to {port.get('target')}/{port.get('protocol')}, "
            f"not {EDITOR_PORT}/tcp"
        )
    if not str(port.get("published") or "").isdigit():
        findings.append("the editor's port has no fixed host port")
    return findings


def link_findings(
    sim: Mapping[str, Any], platform: Mapping[str, Any], linked: Mapping[str, Any]
) -> list[str]:
    """deploy/compose.simulation-link.yaml over deploy/compose.yaml: platform-api alone joins the
    link the simulation makes, and is given only the gateway's name there and the start secret."""
    link_name = ((sim.get("networks") or {}).get(LINK) or {}).get("name")
    added = {
        key: network or {}
        for key, network in (linked.get("networks") or {}).items()
        if key not in (platform.get("networks") or {})
    }
    findings: list[str] = []
    others = sorted(key for key, network in added.items() if network.get("name") != link_name)
    if others:
        findings.append(f"the link file adds {', '.join(others)}, not only the simulation's link")
    joins = [key for key, network in added.items() if network.get("name") == link_name]
    for key in joins:
        if not added[key].get("external"):
            findings.append(f"the link file makes {link_name} itself, not the simulation's link")
    services, before = linked.get("services", {}), platform.get("services", {})
    changed = sorted(
        n for n in set(services) | set(before) if n != LINKED and services.get(n) != before.get(n)
    )
    if changed:
        findings.append(f"the link file changes {', '.join(changed)}, not {LINKED} alone")
    api, api_before = services.get(LINKED, {}), before.get(LINKED, {})
    networks = set(api.get("networks") or {})
    if len(joins) != 1 or networks != set(api_before.get("networks") or {}) | set(joins):
        findings.append(f"{LINKED} sits on {sorted(networks)}, not on its own and {link_name}")
    env, env_before = api.get("environment") or {}, api_before.get("environment") or {}
    given = {name for name in set(env) | set(env_before) if env.get(name) != env_before.get(name)}
    if given != LINK_SETTINGS:
        findings.append(f"the link file gives {LINKED} {', '.join(sorted(given))}")
    gateway = sim.get("services", {}).get(GATEWAY, {})
    names = {GATEWAY, *(((gateway.get("networks") or {}).get(LINK) or {}).get("aliases") or [])}
    host = urlsplit(str(env.get("SIMULATION_URL") or "")).hostname
    if host not in names:
        findings.append(f"{LINKED}'s SIMULATION_URL points at {host}, not the gateway on the link")
    for shared in (SHARED, SANDBOX_SECRET):
        if not str(env.get(shared) or "").startswith(MADE_UP + shared):
            findings.append(f"{LINKED}'s {shared} is not read from deploy/.env")
    editor_url = str(env.get(EDITOR_URL_SETTING) or "")
    if editor_url and re.fullmatch(rf"https?://{re.escape(EDITOR_HOST)}:\d+/?", editor_url) is None:
        findings.append(f"{LINKED}'s {EDITOR_URL_SETTING} is not the editor at {EDITOR_HOST}")
    rest = {k: v for k, v in api.items() if k not in ("networks", "environment")}
    rest_before = {k: v for k, v in api_before.items() if k not in ("networks", "environment")}
    if rest != rest_before:
        findings.append(f"the link file changes more of {LINKED} than its networks and settings")
    return findings


# What runs


def secret_values(env_file: str, environ: Mapping[str, str]) -> dict[str, str]:
    """The platform's keys by name: deploy/.env's, and the caller's, never the simulation's own."""
    values: dict[str, str] = {}
    for line in env_file.splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and not name.startswith("#"):
            values[name.strip()] = value.strip()
    values.update(environ)
    return {
        name: value
        for name, value in values.items()
        if SECRET_NAME.search(name)
        and not name.startswith("SIM_")
        and len(value) >= SHORTEST_SECRET
    }


def held_findings(
    where: str, held: Mapping[str, str], secrets: Mapping[str, str], *, service: str = ""
) -> list[str]:
    """Each platform key a value holds, but a shared value where a linked simulation's service
    holds it by the name it may: the start secret as its own start secret, and the sandbox
    routes' secret as the gateway's."""
    return [
        f"{where} holds the platform's {secret} in {name}"
        for name, value in sorted(held.items())
        for secret, secret_value in sorted(secrets.items())
        if secret_value in value
        and not ((service, name) in SHARED_AS.get(secret, ()) and value == secret_value)
    ]


def sandbox_secret_findings(services: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The gateway holds the sandbox routes' secret, from a setting of its own, and no other
    service holds its value under any name. Each SIM_ setting renders as a value of its own, so
    a value another service holds names the same setting."""
    env = (services.get(GATEWAY) or {}).get("environment") or {}
    secret = str(env.get(SANDBOX_SECRET) or "")
    if not secret:
        return [f"the gateway holds no {SANDBOX_SECRET}, so it refuses every draft and account"]
    findings: list[str] = []
    for name, service in sorted(services.items()):
        for setting, value in sorted(((service or {}).get("environment") or {}).items()):
            if (name, setting) != (GATEWAY, SANDBOX_SECRET) and secret in str(value or ""):
                findings.append(
                    f"{name}'s {setting} holds the gateway's {SANDBOX_SECRET}, which only the "
                    "gateway may hold"
                )
    return findings


def admin_token_findings(services: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Mock GitHub's admin routes take a token, and the gateway holds the same one, so it alone
    steers what a scenario reads. The sandbox n8n's blocks reach mock GitHub too, so no other
    service holds its value under any name."""
    held = str(((services.get("mock-github") or {}).get("environment") or {}).get(MOCK_ADMIN) or "")
    gateway = (services.get(GATEWAY) or {}).get("environment") or {}
    if not held:
        return [f"mock-github holds no {MOCK_ADMIN}, so mock GitHub's admin token guards nothing"]
    if gateway.get(GATEWAY_ADMIN) != held:
        return [f"the gateway's {GATEWAY_ADMIN} isn't mock GitHub's admin token"]
    return [
        f"{name}'s {setting} holds mock GitHub's admin token, which only the gateway may hold"
        for name, service in sorted(services.items())
        for setting, value in sorted(((service or {}).get("environment") or {}).items())
        if (name, setting) not in (("mock-github", MOCK_ADMIN), (GATEWAY, GATEWAY_ADMIN))
        and held in str(value or "")
    ]


def held_sandbox_secret_findings(containers: list[Mapping[str, Any]]) -> list[str]:
    """No running container but the gateway holds the value of the gateway's sandbox routes'
    secret, under any name."""
    gateway = [c for c in containers if labels(c)[1] == GATEWAY]
    secrets = {
        value
        for c in gateway
        for name, _, value in (item.partition("=") for item in c["Config"].get("Env") or [])
        if name == SANDBOX_SECRET and value
    }
    if not gateway:
        return []
    if not secrets:
        return [f"the gateway holds no {SANDBOX_SECRET}, so it refuses every draft and account"]
    findings: list[str] = []
    for container in containers:
        service = labels(container)[1]
        for item in container["Config"].get("Env") or []:
            name, _, value = item.partition("=")
            if (service, name) == (GATEWAY, SANDBOX_SECRET):
                continue
            if any(secret in value for secret in secrets):
                findings.append(
                    f"{container['Name'].lstrip('/')} holds the gateway's {SANDBOX_SECRET} in "
                    f"{name}"
                )
    return findings


def gateway_sandbox_secret(containers: list[Mapping[str, Any]]) -> dict[str, str]:
    """The gateway's sandbox routes' secret by name, for the check of n8n's keys."""
    for container in containers:
        if labels(container)[1] != GATEWAY:
            continue
        for item in container["Config"].get("Env") or []:
            name, _, value = item.partition("=")
            if name == SANDBOX_SECRET and value:
                return {f"gateway's {SANDBOX_SECRET}": value}
    return {}


def strings(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield from strings(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from strings(item, f"{path}[{index}]")


def credential_findings(
    credentials: list[Mapping[str, Any]], secrets: Mapping[str, str], hosts: set[str]
) -> list[str]:
    findings: list[str] = []
    for credential in credentials:
        label = f"n8n's key '{credential.get('name')}' ({credential.get('type')})"
        fields = dict(strings(credential.get("data") or {}))
        findings += held_findings(label, fields, secrets)
        for field, value in sorted(fields.items()):
            for host in addresses(field, value):
                if host not in hosts:
                    findings.append(
                        f"{label} points {field} at {host}, outside the simulation's network"
                    )
    return findings


def route_findings(service: str, reached: Mapping[str, tuple[bool, str]]) -> list[str]:
    out_of_reach, in_reach = ROUTES[service]
    findings: list[str] = []
    for url in out_of_reach:
        ok, how = reached[url]
        if ok:
            findings.append(f"{service} reaches {url} ({how})")
    for url in in_reach:
        ok, how = reached[url]
        if not ok:
            findings.append(f"{service} can't reach {url} ({how}), so the check sees no route")
    return findings


def labels(container: Mapping[str, Any]) -> tuple[str, str]:
    """A container's compose project and service, or empty words for one compose didn't start."""
    found = container["Config"].get("Labels") or {}
    return found.get("com.docker.compose.project", ""), found.get("com.docker.compose.service", "")


def container_findings(
    containers: list[Mapping[str, Any]],
    networks: list[Mapping[str, Any]],
    image_env: Mapping[str, set[str]],
    secrets: Mapping[str, str],
    *,
    strangers: Mapping[str, Mapping[str, Any]] | None = None,
    platform: str | None = None,
) -> list[str]:
    """strangers holds each container from outside the project on the link, by its id. Only a
    platform's platform-api may sit there, and only the named platform's when one is named."""
    strangers = strangers or {}
    findings: list[str] = []
    ours = {c["Id"] for c in containers}
    our_networks = {n["Name"] for n in networks}
    services = {**SERVICES, EDITOR: EDITOR_SERVICE}
    editors = {c["Id"] for c in containers if labels(c)[1] == EDITOR}
    port = editor_port(containers)
    if port is not None:
        n8n = services["n8n"]
        services["n8n"] = Service(n8n.settings | {EDITOR_BASE_URL}, n8n.networks)
    for container in containers:
        name = container["Name"].lstrip("/")
        service = container["Config"]["Labels"].get("com.docker.compose.service", "")
        env = dict(item.partition("=")[::2] for item in container["Config"].get("Env") or [])
        if service not in services:
            findings.append(
                f"{name} runs {service or 'no service'}, which the list here doesn't name"
            )
        else:
            allowed = services[service].settings | image_env.get(container["Image"], set())
            unlisted = sorted(set(env) - allowed)
            if unlisted:
                findings.append(f"{name} holds {', '.join(unlisted)}, which its list doesn't name")
        findings += held_findings(name, env, secrets, service=service)
        if EDITOR_BASE_URL in env and env[EDITOR_BASE_URL] != f"http://{editor_host(port)}/":
            findings.append(f"{name}'s {EDITOR_BASE_URL} is not the editor at {EDITOR_HOST}")
        host = container["HostConfig"]
        mode = host.get("NetworkMode") or ""
        if mode not in our_networks:
            findings.append(f"{name} uses the network mode {mode or 'none'}")
        bindings = host.get("PortBindings") or {}
        if service == EDITOR:
            findings += running_editor_findings(name, container)
        elif any(bindings):
            findings.append(f"{name} publishes a port")
        joined = set(container["NetworkSettings"].get("Networks") or {})
        if joined - our_networks:
            findings.append(f"{name} also sits on {', '.join(sorted(joined - our_networks))}")
    for network in networks:
        compose_name = (network.get("Labels") or {}).get("com.docker.compose.network")
        on_it = set(network.get("Containers") or {})
        if compose_name == EDITOR_NETWORK:
            if on_it - editors:
                findings.append(
                    f"the network {network['Name']} holds more than the editor, and it is not "
                    "internal"
                )
        elif not network.get("Internal"):
            findings.append(f"the network {network['Name']} is not internal")
        outside = sorted(on_it - ours)
        if (network.get("Labels") or {}).get("com.docker.compose.network") == LINK:
            for cid in outside:
                project, service = labels(strangers[cid]) if cid in strangers else ("", "")
                if service != LINKED or not project or (platform and project != platform):
                    who = (
                        f"{project}'s {service}" if service else "a container compose didn't start"
                    )
                    findings.append(
                        f"{who} sits on {network['Name']}, where only the gateway and "
                        f"{platform or 'a platform'}'s {LINKED} may"
                    )
        elif outside:
            findings.append(
                f"{len(outside)} container(s) from outside the project sit on {network['Name']}"
            )
    return findings


def running_editor_findings(name: str, container: Mapping[str, Any]) -> list[str]:
    """The running editor publishes 5678 on 127.0.0.1 alone, runs the sandbox_editor module,
    read-only with no capabilities, and sits on the simulation's network and its own."""
    host = container["HostConfig"]
    bindings = host.get("PortBindings") or {}
    findings: list[str] = []
    published = [b for found in bindings.values() for b in found or []]
    if set(bindings) != {f"{EDITOR_PORT}/tcp"} or len(published) != 1:
        findings.append(f"{name} publishes {sorted(bindings)}, not {EDITOR_PORT}/tcp alone")
    elif published[0].get("HostIp") != EDITOR_HOST_IP:
        findings.append(
            f"{name} publishes on {published[0].get('HostIp') or 'every address'}, "
            f"not {EDITOR_HOST_IP} alone"
        )
    findings += editor_command_findings(
        name, container["Config"].get("Cmd"), published[0].get("HostPort") if published else None
    )
    if not host.get("ReadonlyRootfs"):
        findings.append(f"{name}'s file system is not read-only")
    if "ALL" not in (host.get("CapDrop") or []) or host.get("CapAdd") or host.get("Privileged"):
        findings.append(f"{name} keeps a capability")
    return findings


def editor_port(containers: list[Mapping[str, Any]]) -> int | None:
    """The host port the editor publishes, or None without an editor."""
    for container in containers:
        if labels(container)[1] != EDITOR:
            continue
        for found in (container["HostConfig"].get("PortBindings") or {}).values():
            for binding in found or []:
                if str(binding.get("HostPort") or "").isdigit():
                    return int(binding["HostPort"])
    return None


def addresses_of(container: Mapping[str, Any]) -> list[str]:
    networks = container["NetworkSettings"].get("Networks") or {}
    return sorted({n["IPAddress"] for n in networks.values() if (n or {}).get("IPAddress")})


def linked_platform_findings(
    platform: str, by_service: Mapping[str, Mapping[str, Any]], link_name: str
) -> list[str]:
    findings = [
        f"the platform {platform} runs no {service}"
        for service in sorted(set(KEPT_FROM["n8n"]) - set(by_service))
    ]
    api = by_service.get(LINKED)
    if api is not None and link_name not in (api["NetworkSettings"].get("Networks") or {}):
        findings.append(f"{platform}'s {LINKED} is not on the link, {link_name}")
    return findings


@dataclass(frozen=True)
class Probe:
    """A connection one container opens to an address, which it must or must not reach."""

    origin: str
    container: str
    command: tuple[str, ...]
    host: str
    port: int
    target: str
    reach: bool


def probe_from(
    stack: Mapping[str, Mapping[str, Any]], service: str, label: str = ""
) -> Callable[[str, int, str, bool], Probe]:
    """Probes from one service's container, by node in n8n's image and python in the others."""
    container, command = stack[service]["Id"], CONNECTS.get(service, PYTHON_CONNECTS)
    return lambda host, port, target, reach: Probe(
        label or service, container, command, host, port, target, reach
    )


def own_database(stack: Mapping[str, Mapping[str, Any]]) -> str:
    return (addresses_of(stack["postgres"]) or [""])[0] if "postgres" in stack else ""


def host_probes(
    sim: Mapping[str, Mapping[str, Any]], hosts: Sequence[str], ports: Sequence[int]
) -> list[Probe]:
    """From the simulation's n8n and gateway to the host, at the address each simulation network
    gives it, on each port, with the simulation's own PostgreSQL as the route each must see."""
    probes: list[Probe] = []
    for service in sorted(set(KEPT_FROM) & set(sim)):
        probe = probe_from(sim, service)
        probes.append(probe(own_database(sim), PORTS["postgres"], "its own postgres", True))
        probes += [probe(host, port, "the host", False) for host in hosts for port in ports]
    return probes


def platform_probes(
    sim: Mapping[str, Mapping[str, Any]], platform: Mapping[str, Mapping[str, Any]]
) -> list[Probe]:
    """From the simulation's n8n and gateway into a linked platform, and back from its
    platform-api, n8n and agent runtime, each of those with a route of its own it must see."""
    probes: list[Probe] = []
    for service in sorted(set(KEPT_FROM) & set(sim)):
        probe = probe_from(sim, service)
        for target in KEPT_FROM[service]:
            for host in addresses_of(platform.get(target, {"NetworkSettings": {}})):
                probes.append(probe(host, PORTS[target], f"the platform's {target}", False))
    if LINKED in platform:
        probe = probe_from(platform, LINKED, f"the platform's {LINKED}")
        probes.append(probe(LINK_ALIAS, PORTS[GATEWAY], "the gateway on the link", True))
    for service in sorted(set(KEPT_OUT) & set(platform)):
        probe = probe_from(platform, service, f"the platform's {service}")
        probes.append(probe(own_database(platform), PORTS["postgres"], "its own postgres", True))
        for host in addresses_of(sim.get(GATEWAY, {"NetworkSettings": {}})):
            probes.append(probe(host, PORTS[GATEWAY], "the gateway", False))
    return probes


def editor_probes(sim: Mapping[str, Mapping[str, Any]], editor: Mapping[str, Any]) -> list[Probe]:
    """From the simulation's n8n and gateway to the editor, at each of its addresses and by its
    name, on its port: it listens only on its own network, so neither may open it. From the
    editor to n8n's editor, which it must reach, so its probe can see a route."""
    probes: list[Probe] = []
    for service in sorted(set(KEPT_FROM) & set(sim)):
        probe = probe_from(sim, service)
        for host in [*addresses_of(editor), EDITOR]:
            probes.append(probe(host, EDITOR_PORT, "the editor", False))
    probe = probe_from({EDITOR: editor}, EDITOR)
    probes.append(probe("n8n", PORTS["n8n"], "n8n's editor", True))
    return probes


EDITOR_ASKS = (
    ("/healthz", None, None, 200),
    ("/healthz", "127.0.0.1", None, 421),
    ("/healthz", "localhost", None, 421),
    ("/rest/settings", None, "http://localhost:5678", 403),
    ("/webhook/probe", None, None, 404),
    ("/form/probe", None, None, 404),
)
"""What the host asks the editor at 127.0.0.1, by path, the host name sent (None for the editor's
own) and Origin, and the status it must answer: n8n's health at its own name, and refusals for
another name, another origin, a webhook and a form."""


def ask_editor(port: int, path: str, host: str, origin: str | None, timeout: float) -> int | str:
    headers = {"Host": f"{host}:{port}", **({"Origin": origin} if origin else {})}
    request = urllib.request.Request(f"http://{EDITOR_HOST_IP}:{port}{path}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        with error:
            return int(error.code)
    except (OSError, ValueError) as error:
        return type(error).__name__


def editor_answer_findings(port: int | None, timeout: float = 5) -> list[str]:
    """From the host, at 127.0.0.1 and the editor's port: n8n's health at the editor's own host
    name, and a refusal for each request the editor must not pass on."""
    if port is None:
        return ["the editor publishes no port"]
    findings: list[str] = []
    for path, host, origin, expected in EDITOR_ASKS:
        name = host or EDITOR_HOST
        got = ask_editor(port, path, name, origin, timeout)
        what = f"{path} for {name}" + (f" from {origin}" if origin else "")
        print(f"  from the host, the editor at 127.0.0.1, {what}: answered {got}")
        if got != expected:
            findings.append(f"the editor answered {got} to {what}, not {expected}")
    return findings


def network_gateways(networks: list[Mapping[str, Any]]) -> list[str]:
    """The host's address on each network, which Docker gives as the network's gateway."""
    return sorted(
        {
            config["Gateway"]
            for network in networks
            for config in ((network.get("IPAM") or {}).get("Config") or [])
            if config.get("Gateway")
        }
    )


def host_ports(platform: Mapping[str, Mapping[str, Any]]) -> list[int]:
    """The ports the platform's services listen on, and each a linked platform publishes."""
    ports = {PORTS["platform-api"], PORTS["n8n"], PORTS["postgres"]}
    for container in platform.values():
        for bindings in ((container.get("HostConfig") or {}).get("PortBindings") or {}).values():
            ports.update(int(b["HostPort"]) for b in bindings or [] if b.get("HostPort"))
    return sorted(ports)


def shared_secret_findings(secrets: Mapping[str, str]) -> list[str]:
    """A linked platform's two shared secrets, from deploy/.env, each as long as both sides insist,
    and not the same, as the simulation n8n holds the start secret."""
    findings: list[str] = []
    for shared in (SHARED, SANDBOX_SECRET):
        secret = secrets.get(shared)
        if secret is None:
            findings.append(f"deploy/.env has no {shared}. Run deploy/make-env.sh.")
        elif len(secret) < SHORTEST_START_SECRET:
            findings.append(
                f"deploy/.env's {shared} is shorter than {SHORTEST_START_SECRET} characters"
            )
    if secrets.get(SHARED) is not None and secrets.get(SHARED) == secrets.get(SANDBOX_SECRET):
        findings.append(f"deploy/.env's {SANDBOX_SECRET} is its {SHARED}, which n8n holds")
    return findings


def probe_findings(results: list[tuple[Probe, bool, str]]) -> list[str]:
    findings: list[str] = []
    for probe, ok, how in results:
        where = f"{probe.target} at {probe.host}:{probe.port}"
        if ok and not probe.reach:
            findings.append(f"{probe.origin} reaches {where} ({how})")
        if probe.reach and not ok:
            findings.append(
                f"{probe.origin} can't reach {where} ({how}), so the check sees no route"
            )
    return findings


# Docker


def docker(*args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False, env=env)


def must(run: subprocess.CompletedProcess[str], what: str) -> str:
    if run.returncode != 0:
        raise CheckError(f"could not {what}: {run.stderr.strip()[:300]}")
    return run.stdout


def render(*paths: Path) -> dict[str, Any]:
    """The files as compose renders them, one over another, with each setting they insist on made
    up as made-up-NAME. Its own env file stands in for deploy/.env. The caller's SIM_ settings and
    the name of the link it uses are left out, so the files are read as written."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("SIM_") and k != "SIMULATION_LINK_NETWORK"
    }
    made_up = sorted({name for path in paths for name in insisted(path.read_text())})
    files = [arg for path in paths for arg in ("-f", str(path))]
    # Closed before docker runs, as Windows won't let docker open a file Python still holds.
    with tempfile.TemporaryDirectory() as folder:
        env_file = Path(folder) / "made-up.env"
        env_file.write_text("".join(f"{name}={MADE_UP}{name}\n" for name in made_up))
        out = must(
            docker(
                "compose",
                "--env-file",
                str(env_file),
                *files,
                "config",
                "--format",
                "json",
                env=env,
            ),
            f"render {', '.join(str(path.relative_to(ROOT)) for path in paths)}",
        )
    return json.loads(out)


def insisted(text: str) -> list[str]:
    return sorted(set(re.findall(r"\$\{([A-Z0-9_]+):\?", text)))


def static_findings() -> list[str]:
    missing = [path for path in (SIM_FILE, LINK_FILE, EDITOR_FILE) if not path.exists()]
    if missing:
        return [f"{path.relative_to(ROOT)} does not exist" for path in missing]
    sim = render(SIM_FILE)
    platform = render(PLATFORM_FILE)
    linked = render(PLATFORM_FILE, LINK_FILE)
    opened = render(SIM_FILE, EDITOR_FILE)
    return (
        file_findings(SIM_FILE.read_text())
        + file_findings(EDITOR_FILE.read_text())
        + compose_findings(sim, platform)
        + editor_findings(sim, opened)
        + link_findings(sim, platform, linked)
    )


def inspect(kind: str, ids: list[str]) -> list[dict[str, Any]]:
    if not ids:
        return []
    return json.loads(must(docker(kind, "inspect", *ids), f"inspect the project's {kind}s"))


def n8n_credentials(container: str) -> list[dict[str, Any]]:
    """Every key n8n holds, decrypted with its own encryption key, inside its own container."""
    path = "/tmp/simulation-isolation-keys.json"
    try:
        run = docker(
            "exec",
            container,
            "n8n",
            "export:credentials",
            "--all",
            "--decrypted",
            f"--output={path}",
        )
        if "No credentials found" in run.stdout + run.stderr:
            return []
        must(run, "export n8n's keys")
        return json.loads(must(docker("exec", container, "cat", path), "read n8n's keys"))
    finally:
        docker("exec", container, "rm", "-f", path)


def reach(container: str, service: str, url: str) -> tuple[bool, str]:
    run = docker("exec", container, *PROBES[service], url)
    return run.returncode == 0, (run.stdout.strip() or run.stderr.strip())[:80]


def connect(probe: Probe) -> tuple[bool, str]:
    run = docker("exec", probe.container, *probe.command, probe.host, str(probe.port))
    return run.returncode == 0, (run.stdout.strip() or run.stderr.strip())[:80]


def project_containers(project: str) -> list[dict[str, Any]]:
    label = f"label=com.docker.compose.project={project}"
    ids = must(docker("ps", "--all", "--quiet", "--filter", label), f"list {project}").split()
    return inspect("container", ids)


def probed_findings(probes: list[Probe]) -> list[str]:
    results = [(probe, *connect(probe)) for probe in probes]
    for probe, ok, how in results:
        where = f"{probe.target} at {probe.host}:{probe.port}"
        print(f"  from {probe.origin}, {where}: {'reached' if ok else 'not reached'} ({how})")
    return probe_findings(results)


def live_findings(project: str, platform: str | None = None) -> list[str]:
    label = f"label=com.docker.compose.project={project}"
    containers = project_containers(project)
    if not containers:
        return [f"the project {project} runs no container"]
    network_ids = must(
        docker("network", "ls", "--quiet", "--filter", label), "list the project's networks"
    ).split()
    networks = inspect("network", network_ids)
    by_service = {c["Config"]["Labels"].get("com.docker.compose.service"): c for c in containers}
    link = next(
        (n for n in networks if (n.get("Labels") or {}).get("com.docker.compose.network") == LINK),
        None,
    )
    ours = {c["Id"] for c in containers}
    outside = sorted(set((link or {}).get("Containers") or {}) - ours)
    strangers = {c["Id"]: c for c in inspect("container", outside)}
    findings: list[str] = []

    bootstrap = by_service.get("bootstrap")
    if bootstrap is None:
        findings.append("bootstrap never ran")
    else:
        state = bootstrap["State"]
        logs = docker("logs", bootstrap["Id"])
        if state.get("Status") != "exited" or state.get("ExitCode") != 0:
            findings.append(
                f"bootstrap is {state.get('Status')} with exit code {state.get('ExitCode')}"
            )
        if READY not in logs.stdout + logs.stderr:
            findings.append("bootstrap never said the simulation n8n is ready")

    images = {c["Image"] for c in containers}
    image_env = {
        image["Id"]: {item.partition("=")[0] for item in image["Config"].get("Env") or []}
        for image in inspect("image", sorted(images))
    }
    env_file = PLATFORM_ENV.read_text() if PLATFORM_ENV.exists() else ""
    secrets = secret_values(env_file, os.environ)
    findings += container_findings(
        containers, networks, image_env, secrets, strangers=strangers, platform=platform
    )
    findings += held_sandbox_secret_findings(containers)

    gateway = by_service.get(GATEWAY)
    if gateway is not None and gateway["Config"].get("Cmd") != GATEWAY_COMMAND:
        findings.append(
            f"the gateway runs {gateway['Config'].get('Cmd')}, not the simulation gateway"
        )
    running = {
        service: container
        for service, container in by_service.items()
        if service in ROUTES and container["State"].get("Running")
    }
    findings += [f"{service} is not running" for service in sorted(set(ROUTES) - set(running))]
    if "n8n" not in running:
        return findings
    hosts = sim_hosts(render(SIM_FILE))
    credentials = n8n_credentials(running["n8n"]["Id"])
    kept_from_n8n = {**secrets, **gateway_sandbox_secret(containers)}
    findings += credential_findings(credentials, kept_from_n8n, hosts)
    routes = 0
    for service, container in sorted(running.items()):
        out_of_reach, in_reach = ROUTES[service]
        reached = {url: reach(container["Id"], service, url) for url in (*out_of_reach, *in_reach)}
        findings += route_findings(service, reached)
        routes += len(reached)
        for url, (ok, how) in reached.items():
            print(f"  from {service}, {url}: {'reached' if ok else 'not reached'} ({how})")
    print(
        f"checked {len(containers)} containers, {len(networks)} networks, {len(credentials)} keys "
        f"in n8n, and {routes} routes from n8n and the gateway, against {len(secrets)} of the "
        "platform's keys"
    )
    sim = {**running, **{s: c for s, c in by_service.items() if s == "postgres"}}
    linked: dict[str, Any] = {}
    if platform:
        findings += shared_secret_findings(secrets)
        linked = {
            labels(c)[1]: c for c in project_containers(platform) if c["State"].get("Running")
        }
        if link is None:
            findings.append("the simulation has no link")
        else:
            findings += linked_platform_findings(platform, linked, link["Name"])
    editor = by_service.get(EDITOR)
    published = {} if editor is None else {EDITOR: editor}
    probes = host_probes(sim, network_gateways(networks), host_ports({**linked, **published}))
    if platform:
        probes += platform_probes(sim, linked)
    if editor is not None and editor["State"].get("Running"):
        probes += editor_probes(sim, editor)
        port = editor_port(containers)
        findings += editor_answer_findings(port)
    findings += probed_findings(probes)
    print(
        f"probed {len(probes)} addresses: the host's on each network"
        + (f", and those between the simulation and the platform {platform}" if platform else "")
        + (", and the editor's" if editor is not None else "")
    )
    return findings


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -I -B scripts/simulation_isolation.py",
        description="Check the simulation n8n holds no real key and reaches only the mocks.",
    )
    parser.add_argument("--project", help="the simulation's compose project, to check it running")
    parser.add_argument("--platform", help="the compose project of the platform linked to it")
    args = parser.parse_args(argv)
    if args.platform and not args.project:
        parser.error("--platform needs --project")
    try:
        findings = static_findings()
        if args.project:
            findings += live_findings(args.project, args.platform)
    except CheckError as error:
        findings = [str(error)]
    for finding in findings:
        print(f"FAIL: {finding}")
    if findings:
        return 1
    where = "deploy/compose.simulation.yaml, its editor file and its link file"
    if args.project:
        where += f", and the project {args.project}"
    if args.platform:
        where += f" linked to {args.platform}"
    print(f"PASS: {where}: the simulation n8n holds no real key and reaches only the mocks.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
