"""scripts/simulation_isolation.py fails when the simulation n8n (ADR 0054) could hold a real key
or reach past the mocks, and names what it found without ever showing a key's value.

Run from the repo root:
    python3 -I -B -m unittest discover -s scripts -p test_simulation_isolation.py
"""

import contextlib
import http.server
import os
import subprocess
import threading
import unittest
from collections.abc import Iterator
from typing import Any
from unittest import mock

import simulation_isolation as check

# Built at run time, as scripts/simulation.sh makes the simulation's own keys. None is a real key.
PLATFORM_KEY = "pk" + "7f3a9c" * 8
SIM_KEY = "sk" + "1b2e4d" * 8


def made_up(name: str) -> str:
    return f"{check.MADE_UP}{name}"


def good_sim() -> dict[str, Any]:
    """deploy/compose.simulation.yaml as compose renders it, with made-up settings."""
    guards = {name: f"value of {name}" for name in check.GUARDS}
    return {
        "services": {
            "postgres": {
                "image": "postgres:17@sha256:0",
                "environment": {
                    "POSTGRES_PASSWORD": made_up("SIM_POSTGRES_PASSWORD"),
                    "N8N_DB_PASSWORD": made_up("SIM_N8N_DB_PASSWORD"),
                    "WAB_OWNER_PASSWORD": made_up("SIM_OWNER_PASSWORD"),
                    "WAB_BUILDER_PASSWORD": made_up("SIM_OTHER_PASSWORD"),
                    "WAB_ORCHESTRATION_PASSWORD": made_up("SIM_OTHER_PASSWORD"),
                    "WAB_MONITORING_PASSWORD": made_up("SIM_OTHER_PASSWORD"),
                },
                "networks": {"sim": None},
                "tmpfs": ["/var/lib/postgresql/data"],
                "volumes": [
                    {
                        "type": "bind",
                        "source": str(check.ROOT / "deploy/postgres/init.sh"),
                        "target": "/docker-entrypoint-initdb.d/init.sh",
                        "read_only": True,
                    }
                ],
            },
            "n8n": {
                "image": "wab/n8n:sim",
                "build": {"context": str(check.ROOT), "dockerfile": "deploy/n8n/Dockerfile"},
                "environment": {
                    **guards,
                    "DB_TYPE": "postgresdb",
                    "DB_POSTGRESDB_HOST": "postgres",
                    "DB_POSTGRESDB_PORT": "5432",
                    "DB_POSTGRESDB_DATABASE": "n8n",
                    "DB_POSTGRESDB_USER": "n8n",
                    "DB_POSTGRESDB_PASSWORD": made_up("SIM_N8N_DB_PASSWORD"),
                    "WEBHOOK_URL": "http://n8n:5678/",
                    "GENERIC_TIMEZONE": "Asia/Singapore",
                    "N8N_ENCRYPTION_KEY": made_up("SIM_N8N_ENCRYPTION_KEY"),
                    "N8N_RUNNERS_AUTH_TOKEN": made_up("SIM_RUNNERS_TOKEN"),
                    "WAB_API_URL": "http://gateway:8600",
                    "WAB_NODE_KEY": made_up("SIM_NODE_KEY"),
                    "WAB_START_SECRET": made_up("SIM_START_SECRET"),
                    "NODE_EXTRA_CA_CERTS": "/wab-test-ca/ca.pem",
                    "N8N_DISABLED_MODULES": "mcp-registry,instance-ai,agents",
                    "WAB_REQUEST_TIMEOUT_SECONDS": "30",
                    "N8N_SSRF_PROTECTION_ENABLED": "true",
                    "N8N_SSRF_BLOCKED_IP_RANGES": "default,100.64.0.0/10",
                    "N8N_SSRF_ALLOWED_HOSTNAMES": "gateway,mock-github,slack.com",
                },
                "networks": {"sim": None, "runners": {"aliases": ["n8n-broker"]}},
                "volumes": [{"type": "volume", "source": "slack-ca", "target": "/wab-test-ca"}],
            },
            "n8n-runners": {
                "image": "n8nio/runners:2.42.6@sha256:0",
                "environment": {
                    "N8N_RUNNERS_TASK_BROKER_URI": "http://n8n-broker:5679",
                    "N8N_RUNNERS_AUTH_TOKEN": made_up("SIM_RUNNERS_TOKEN"),
                    "N8N_RUNNERS_AUTO_SHUTDOWN_TIMEOUT": "15",
                    "GENERIC_TIMEZONE": "Asia/Singapore",
                },
                "networks": {"runners": None},
            },
            "bootstrap": {
                "image": "wab/platform-api:sim",
                "build": {"context": str(check.ROOT / "platform-api"), "target": "runtime"},
                "environment": {
                    **guards,
                    "DATABASE_URL_OWNER": "postgresql://wab_owner:"
                    + made_up("SIM_OWNER_PASSWORD")
                    + "@postgres:5432/platform",
                    "N8N_BASE_URL": "http://n8n:5678",
                    "N8N_OWNER_EMAIL": "owner@simulation.example",
                    "N8N_OWNER_PASSWORD": made_up("SIM_OWNER_LOGIN"),
                    "STEP_KEY": made_up("SIM_STEP_KEY"),
                    "PLATFORM_INTERNAL_URL": "http://gateway:8600",
                },
                "networks": {"sim": None},
            },
            "gateway": {
                "image": "wab/platform-api:sim",
                "command": check.GATEWAY_COMMAND,
                "environment": {
                    "WAB_NODE_KEY": made_up("SIM_NODE_KEY"),
                    "WAB_START_SECRET": made_up("SIM_START_SECRET"),
                    "SANDBOX_ROUTES_SECRET": made_up("SIM_SANDBOX_ROUTES_SECRET"),
                    "N8N_BASE_URL": "http://n8n:5678",
                    "N8N_OWNER_EMAIL": "owner@simulation.example",
                    "N8N_OWNER_PASSWORD": made_up("SIM_N8N_OWNER_PASSWORD"),
                    "MOCK_GITHUB_URL": "http://mock-github:8200",
                    "MOCK_SLACK_TOKEN": made_up("SIM_MOCK_SLACK_TOKEN"),
                    "MOCK_GITHUB_ADMIN_TOKEN": made_up("SIM_MOCK_GITHUB_ADMIN_TOKEN"),
                },
                "networks": {"sim": None, "link": {"aliases": ["simulation-gateway"]}},
            },
            "mock-github": {
                "image": "wab/mock-github:sim",
                "build": {"context": str(check.ROOT / "e2e/mock_github"), "target": "runtime"},
                "environment": {"MOCK_ADMIN_TOKEN": made_up("SIM_MOCK_GITHUB_ADMIN_TOKEN")},
                "networks": {"sim": None},
            },
            "mock-slack": {
                "image": "wab/mock-slack:sim",
                "build": {"context": str(check.ROOT / "e2e/mock_slack"), "target": "runtime"},
                "environment": {"MOCK_SLACK_TOKEN": made_up("SIM_MOCK_SLACK_TOKEN")},
                "networks": {"sim": {"aliases": ["slack.com"]}},
                "volumes": [{"type": "volume", "source": "slack-ca", "target": "/ca"}],
            },
        },
        "networks": {
            "sim": {"name": "simn8n_sim", "internal": True},
            "runners": {"name": "simn8n_runners", "internal": True},
            "link": {"name": "simn8n_link", "internal": True},
        },
        "volumes": {"slack-ca": {"name": "simn8n_slack-ca"}},
    }


def platform_of(sim: dict[str, Any]) -> dict[str, Any]:
    """deploy/compose.yaml as far as the check reads it: the same pins, sources and guards, and
    the platform's own tag on what it builds."""
    services = sim["services"]
    builders = {s["image"]: s for s in services.values() if "build" in s}
    platform: dict[str, Any] = {"services": {}}
    for name, theirs in check.SAME_AS_PLATFORM.items():
        service = {
            "image": services[name]["image"].replace(":sim", ":dev"),
            "environment": {
                g: services["n8n"]["environment"][g] for g in check.GUARDS | check.SSRF
            },
        }
        built = builders.get(services[name]["image"], services[name])
        if "build" in built:
            service["build"] = dict(built["build"])
        platform["services"][theirs] = service
    return platform


def findings(sim: dict[str, Any]) -> list[str]:
    return check.compose_findings(sim, platform_of(good_sim()))


def open_fds() -> set[str] | None:
    for listing in ("/proc/self/fd", "/dev/fd"):
        if os.path.isdir(listing):
            return set(os.listdir(listing))
    return None


class RenderTest(unittest.TestCase):
    def test_docker_gets_an_env_file_closed_before_it_runs_and_removed_after(self) -> None:
        """Windows won't let docker open a file Python still holds (I11)."""
        seen: dict[str, Any] = {}

        def docker(*args: str, env: Any = None) -> subprocess.CompletedProcess[str]:
            path = args[args.index("--env-file") + 1]
            with open(path) as given:
                seen["text"] = given.read()
            seen["fds"] = open_fds()
            seen["path"] = path
            return subprocess.CompletedProcess(args, 0, "{}", "")

        before = open_fds()
        with mock.patch.object(check, "docker", docker):
            self.assertEqual(check.render(check.SIM_FILE), {})
        self.assertEqual(seen["fds"], before, "render holds no file open while docker runs")
        self.assertIn(f"SIM_N8N_ENCRYPTION_KEY={check.MADE_UP}", seen["text"])
        self.assertFalse(os.path.exists(seen["path"]), "the env file is gone after render")


class ComposeTest(unittest.TestCase):
    def test_the_simulation_as_built_passes(self) -> None:
        self.assertEqual(findings(good_sim()), [])

    def test_the_file_reads_only_its_own_settings(self) -> None:
        text = 'a: ${SIM_NODE_KEY:?run} b: "$$(node -e x)" c: wab/n8n:sim'
        self.assertEqual(check.file_findings(text), [])
        for other in (
            "${N8N_ENCRYPTION_KEY:?x}",
            "$GITHUB_TOKEN",
            "${N8N_KEY_JIRA_TOKEN:-}",
            "${WAB_IMAGE_TAG:-dev}",
        ):
            with self.subTest(other=other):
                self.assertTrue(check.file_findings(text + " " + other))

    def test_a_real_key_on_n8n_fails(self) -> None:
        for name in ("GITHUB_TOKEN", "N8N_KEY_SLACK_TOKEN", "AGENT_MODEL_API_KEY", "HTTPS_PROXY"):
            with self.subTest(name=name):
                sim = good_sim()
                sim["services"]["n8n"]["environment"][name] = made_up("SIM_X")
                self.assertIn(name, " ".join(findings(sim)))

    def test_a_real_key_or_the_platforms_database_on_the_gateway_fails(self) -> None:
        for name in ("DATABASE_URL", "JIRA_API_TOKEN", "TEAMS_WEBHOOK_URL", "AGENT_API_KEY"):
            with self.subTest(name=name):
                sim = good_sim()
                sim["services"]["gateway"]["environment"][name] = made_up("SIM_X")
                self.assertIn(f"gateway holds {name}", " ".join(findings(sim)))

    def test_the_sandbox_routes_secret_is_the_gateways_alone(self) -> None:
        """People sign in to the sandbox n8n's editor (ADR 0058), so neither n8n nor its task
        runner may hold the secret of the routes that make drafts' copies and accounts, by that
        name or any other."""
        for service, name in (
            ("n8n", "SANDBOX_ROUTES_SECRET"),
            ("n8n", "WAB_START_SECRET"),
            ("n8n", "WAB_NODE_KEY"),
            ("n8n-runners", "N8N_RUNNERS_AUTH_TOKEN"),
            ("n8n-runners", "SANDBOX_ROUTES_SECRET"),
            ("bootstrap", "STEP_KEY"),
            ("mock-slack", "MOCK_SLACK_TOKEN"),
        ):
            with self.subTest(service=service, name=name):
                sim = good_sim()
                sim["services"][service].setdefault("environment", {})[name] = made_up(
                    "SIM_SANDBOX_ROUTES_SECRET"
                )
                found = " ".join(findings(sim))
                self.assertIn(
                    f"{service}'s {name} holds the gateway's SANDBOX_ROUTES_SECRET", found
                )

    def test_a_sandbox_routes_secret_n8n_holds_too_fails(self) -> None:
        for shared in ("SIM_START_SECRET", "SIM_NODE_KEY"):
            with self.subTest(shared=shared):
                sim = good_sim()
                sim["services"]["gateway"]["environment"]["SANDBOX_ROUTES_SECRET"] = made_up(shared)
                self.assertIn("n8n's", " ".join(findings(sim)))

    def test_a_gateway_without_the_sandbox_routes_secret_fails(self) -> None:
        sim = good_sim()
        del sim["services"]["gateway"]["environment"]["SANDBOX_ROUTES_SECRET"]
        self.assertIn("holds no SANDBOX_ROUTES_SECRET", " ".join(findings(sim)))

    def test_a_key_not_made_up_for_the_simulation_fails(self) -> None:
        for service, name, value in (
            ("n8n", "N8N_ENCRYPTION_KEY", made_up("N8N_ENCRYPTION_KEY")),
            ("n8n", "WAB_NODE_KEY", "a-key-written-in-the-file"),
            ("n8n-runners", "N8N_RUNNERS_AUTH_TOKEN", made_up("N8N_RUNNERS_AUTH_TOKEN")),
            ("bootstrap", "STEP_KEY", ""),
            ("gateway", "WAB_START_SECRET", made_up("WAB_START_SECRET")),
            ("gateway", "N8N_OWNER_PASSWORD", "a-password-written-in-the-file"),
            ("gateway", "MOCK_SLACK_TOKEN", "mock-slack-token"),
            ("mock-slack", "MOCK_SLACK_TOKEN", "mock-slack-token"),
            (
                "bootstrap",
                "DATABASE_URL_OWNER",
                "postgresql://wab_owner:" + made_up("WAB_OWNER_PASSWORD") + "@postgres/platform",
            ),
        ):
            with self.subTest(name=name):
                sim = good_sim()
                sim["services"][service]["environment"][name] = value
                self.assertIn(f"{service}'s {name}", " ".join(findings(sim)))

    def test_an_address_outside_the_simulation_fails(self) -> None:
        for service, name, value in (
            ("n8n", "WAB_API_URL", "http://platform-api:8000"),
            ("n8n", "DB_POSTGRESDB_HOST", "wab-postgres-1"),
            ("n8n", "WEBHOOK_URL", "https://n8n.example.com/"),
            ("bootstrap", "N8N_BASE_URL", "http://wab-n8n-1:5678"),
            ("n8n-runners", "N8N_RUNNERS_TASK_BROKER_URI", "http://n8n.internal.example:5679"),
            ("gateway", "N8N_BASE_URL", "http://wab-n8n-1:5678"),
            ("gateway", "MOCK_GITHUB_URL", "https://api.github.com"),
            ("n8n", "N8N_SSRF_ALLOWED_HOSTNAMES", "gateway,platform-api"),
            ("n8n", "N8N_SSRF_ALLOWED_HOSTNAMES", "gateway,mock-github,api.github.com"),
        ):
            with self.subTest(name=name):
                sim = good_sim()
                sim["services"][service]["environment"][name] = value
                self.assertIn("outside the simulation's network", " ".join(findings(sim)))

    def test_a_way_out_of_the_network_fails(self) -> None:
        cases = {
            "a network that is not internal": lambda s: s["networks"]["sim"].update(internal=False),
            "another stack's network": lambda s: s["networks"]["sim"].update(external=True),
            "a published port": lambda s: s["services"]["n8n"].update(
                ports=[{"target": 5678, "published": "5678"}]
            ),
            "the host's network": lambda s: s["services"]["mock-github"].update(
                network_mode="host"
            ),
            "a name pointed outside": lambda s: s["services"]["n8n"].update(
                extra_hosts=["mock-github=203.0.113.7"]
            ),
            "n8n on one more network": lambda s: s["services"]["n8n"]["networks"].update(
                default=None
            ),
            "the task runner beside the mocks": lambda s: s["services"]["n8n-runners"][
                "networks"
            ].update(sim=None),
            "the gateway beside the task runner": lambda s: s["services"]["gateway"][
                "networks"
            ].update(runners=None),
            "the gateway's port published": lambda s: s["services"]["gateway"].update(
                ports=[{"target": 8600, "published": "8600"}]
            ),
            "no gateway": lambda s: s["services"].pop("gateway"),
            "another service": lambda s: s["services"].update(
                {"platform-api": {"networks": {"sim": None}}}
            ),
            "another stack's volume": lambda s: s["volumes"]["slack-ca"].update(external=True),
        }
        for label, change in cases.items():
            with self.subTest(label):
                sim = good_sim()
                change(sim)
                self.assertTrue(findings(sim))

    def test_a_mount_outside_its_list_fails(self) -> None:
        for service, volume in (
            ("n8n", {"type": "bind", "source": str(check.ROOT / "deploy/.env"), "target": "/e"}),
            ("bootstrap", {"type": "bind", "source": "/var/run/docker.sock", "target": "/s"}),
            ("postgres", {"type": "volume", "source": "pgdata", "target": "/var/lib/data"}),
        ):
            with self.subTest(service=service):
                sim = good_sim()
                sim["services"][service].setdefault("volumes", []).append(volume)
                self.assertIn(f"{service} mounts", " ".join(findings(sim)))

    def test_n8n_runs_the_platform_image_and_guards(self) -> None:
        sim = good_sim()
        sim["services"]["n8n-runners"]["image"] = "n8nio/runners:latest"
        self.assertIn("n8n-runners runs n8nio/runners:latest", " ".join(findings(sim)))
        for change in (
            lambda s: s["services"]["n8n"].update(image="n8nio/n8n:sim"),
            lambda s: s["services"]["n8n"]["build"].update(dockerfile="other/Dockerfile"),
            lambda s: s["services"]["bootstrap"].pop("build"),
            lambda s: s["services"]["gateway"].update(build={"context": "e2e/mock_github"}),
            lambda s: s["services"]["gateway"].update(image="wab/other:sim"),
            lambda s: s["services"]["gateway"].update(image="wab/platform-api:dev"),
            lambda s: s["services"]["bootstrap"]["build"].update(target="test"),
        ):
            sim = good_sim()
            change(sim)
            self.assertIn("doesn't build the platform's", " ".join(findings(sim)))
        sim = good_sim()
        sim["services"]["n8n"]["environment"]["N8N_RUNNERS_MODE"] = "internal"
        sim["services"]["bootstrap"]["environment"]["N8N_RUNNERS_MODE"] = "internal"
        self.assertIn("N8N_RUNNERS_MODE differ from the platform", " ".join(findings(sim)))
        sim = good_sim()
        sim["services"]["bootstrap"]["environment"]["NODES_EXCLUDE"] = "[]"
        self.assertIn("checks another n8n", " ".join(findings(sim)))
        for name, value in (
            ("N8N_SSRF_PROTECTION_ENABLED", "false"),
            ("N8N_SSRF_BLOCKED_IP_RANGES", "default"),
        ):
            with self.subTest(name=name):
                sim = good_sim()
                sim["services"]["n8n"]["environment"][name] = value
                self.assertIn(f"{name} differ from the platform", " ".join(findings(sim)))

    def test_only_the_gateway_may_steer_mock_github(self) -> None:
        """The sandbox n8n's blocks reach mock GitHub, so its admin routes take a token that the
        gateway alone holds."""
        token = made_up("SIM_MOCK_GITHUB_ADMIN_TOKEN")
        cases = {
            "the mock's routes open": lambda s: s["services"]["mock-github"].pop("environment"),
            "the gateway without it": lambda s: s["services"]["gateway"]["environment"].pop(
                "MOCK_GITHUB_ADMIN_TOKEN"
            ),
            "two tokens": lambda s: s["services"]["gateway"]["environment"].update(
                MOCK_GITHUB_ADMIN_TOKEN=made_up("SIM_OTHER_TOKEN")
            ),
            "n8n holds it": lambda s: s["services"]["n8n"]["environment"].update(
                WAB_NODE_KEY=token
            ),
        }
        for label, change in cases.items():
            with self.subTest(label):
                sim = good_sim()
                change(sim)
                self.assertIn("mock GitHub's admin token", " ".join(findings(sim)))

    def test_n8n_turns_off_the_modules_that_save_a_key_or_call_out(self) -> None:
        for value in ("mcp-registry", "mcp-registry,instance-ai", "agents, instance-ai", None):
            with self.subTest(value=value):
                sim = good_sim()
                sim["services"]["n8n"]["environment"]["N8N_DISABLED_MODULES"] = value
                self.assertIn("N8N_DISABLED_MODULES leaves on", " ".join(findings(sim)))
        sim = good_sim()
        modules = " agents,instance-ai, mcp-registry"
        sim["services"]["n8n"]["environment"]["N8N_DISABLED_MODULES"] = modules
        self.assertEqual(findings(sim), [])

    def test_an_image_built_under_the_platforms_tag_fails(self) -> None:
        for name, image in (
            ("n8n", "wab/n8n:dev"),
            ("bootstrap", "wab/platform-api:dev"),
            ("mock-slack", "wab/mock-slack:dev"),
        ):
            with self.subTest(name=name):
                sim = good_sim()
                sim["services"][name]["image"] = image
                self.assertIn(f"{name} builds {image}, not a sim image", " ".join(findings(sim)))

    def test_only_the_gateway_sits_on_the_link(self) -> None:
        cases = {
            "n8n on the link": lambda s: s["services"]["n8n"]["networks"].update(link=None),
            "postgres on the link": lambda s: s["services"]["postgres"]["networks"].update(
                link=None
            ),
            "a mock on the link": lambda s: s["services"]["mock-github"]["networks"].update(
                link=None
            ),
            "the gateway off the link": lambda s: s["services"]["gateway"]["networks"].pop("link"),
            "a link with a way out": lambda s: s["networks"]["link"].update(internal=False),
            "a link from another stack": lambda s: s["networks"]["link"].update(external=True),
        }
        for label, change in cases.items():
            with self.subTest(label):
                sim = good_sim()
                change(sim)
                self.assertTrue(findings(sim))


def opened_sim() -> dict[str, Any]:
    """deploy/compose.simulation.yaml with deploy/compose.simulation-editor.yaml over it."""
    sim = good_sim()
    sim["services"]["n8n"]["environment"]["N8N_EDITOR_BASE_URL"] = "http://sandbox.localhost:5690/"
    sim["services"]["editor"] = {
        "image": "wab/platform-api:sim",
        "command": [*check.EDITOR_COMMAND, "sandbox.localhost:5690"],
        "depends_on": {"n8n": {"condition": "service_healthy"}},
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "networks": {"sim": {}, "editor": {"aliases": ["sandbox-editor"]}},
        "ports": [
            {
                "mode": "ingress",
                "host_ip": "127.0.0.1",
                "target": 5678,
                "published": "5690",
                "protocol": "tcp",
            }
        ],
    }
    sim["networks"]["editor"] = {"name": "simn8n_editor"}
    return sim


def editor_findings(opened: dict[str, Any]) -> list[str]:
    return check.editor_findings(good_sim(), opened)


class EditorFileTest(unittest.TestCase):
    """The one port to the sandbox n8n's editor (ADR 0058, decision 3)."""

    def test_the_editor_as_built_passes(self) -> None:
        self.assertEqual(editor_findings(opened_sim()), [])

    def test_the_sealed_simulation_still_publishes_nothing(self) -> None:
        sim = good_sim()
        sim["services"]["n8n"]["ports"] = [
            {"host_ip": "127.0.0.1", "target": 5678, "published": "5678"}
        ]
        self.assertIn("n8n sets ports", " ".join(findings(sim)))

    def test_a_port_on_more_than_localhost_fails(self) -> None:
        for host_ip in ("", "0.0.0.0", "::", "192.168.1.5"):
            with self.subTest(host_ip=host_ip):
                opened = opened_sim()
                port = opened["services"]["editor"]["ports"][0]
                if host_ip:
                    port["host_ip"] = host_ip
                else:
                    del port["host_ip"]
                self.assertIn("not 127.0.0.1 alone", " ".join(editor_findings(opened)))

    def test_another_port_or_target_fails(self) -> None:
        cases = {
            "two ports": lambda e: e["ports"].append(dict(e["ports"][0], target=5679)),
            "no port": lambda e: e.update(ports=[]),
            "the broker": lambda e: e["ports"][0].update(target=5679),
            "udp": lambda e: e["ports"][0].update(protocol="udp"),
            "a port range": lambda e: e["ports"][0].update(published="5690-5699"),
        }
        for label, change in cases.items():
            with self.subTest(label):
                opened = opened_sim()
                change(opened["services"]["editor"])
                self.assertTrue(editor_findings(opened))

    def test_the_editor_file_changes_nothing_else(self) -> None:
        cases = {
            "n8n publishes": lambda f: f["services"]["n8n"].update(
                ports=[{"host_ip": "127.0.0.1", "target": 5678, "published": "5678"}]
            ),
            "n8n joins the editor network": lambda f: f["services"]["n8n"]["networks"].update(
                editor=None
            ),
            "the gateway joins it": lambda f: f["services"]["gateway"]["networks"].update(
                editor=None
            ),
            "n8n gains another setting": lambda f: f["services"]["n8n"]["environment"].update(
                N8N_PROXY_HOPS="1"
            ),
            "n8n's editor at localhost": lambda f: f["services"]["n8n"]["environment"].update(
                N8N_EDITOR_BASE_URL="http://localhost:5690/"
            ),
            "n8n's editor at 127.0.0.1": lambda f: f["services"]["n8n"]["environment"].update(
                N8N_EDITOR_BASE_URL="http://127.0.0.1:5690/"
            ),
            "n8n's editor at another port": lambda f: f["services"]["n8n"]["environment"].update(
                N8N_EDITOR_BASE_URL="http://sandbox.localhost:5691/"
            ),
            "the sim network opens": lambda f: f["networks"]["sim"].pop("internal"),
            "another service": lambda f: f["services"].update(debug={"image": "busybox"}),
            "another network": lambda f: f["networks"].update(other={"name": "x"}),
            "the editor network belongs to another stack": lambda f: f["networks"]["editor"].update(
                external=True
            ),
            "a volume": lambda f: f.update(volumes={**f.get("volumes", {}), "x": {}}),
        }
        for label, change in cases.items():
            with self.subTest(label):
                opened = opened_sim()
                change(opened)
                self.assertTrue(editor_findings(opened))

    def test_the_editor_holds_nothing_and_runs_only_the_sandbox_editor(self) -> None:
        cases = {
            "a setting": lambda e: e.update(environment={"WAB_NODE_KEY": made_up("SIM_NODE_KEY")}),
            "the sandbox routes' secret": lambda e: e.update(
                environment={"SANDBOX_ROUTES_SECRET": made_up("SIM_SANDBOX_ROUTES_SECRET")}
            ),
            "a shell": lambda e: e.update(
                command=["sh", "-c", "socat TCP-LISTEN:5678 TCP:n8n:5678"]
            ),
            "another target": lambda e: e.update(
                command=[*check.EDITOR_COMMAND[:-3], "gateway:8600", "--host", e["command"][-1]]
            ),
            "the real n8n's host name": lambda e: e["command"].__setitem__(-1, "localhost:5690"),
            "127.0.0.1": lambda e: e["command"].__setitem__(-1, "127.0.0.1:5690"),
            "another port": lambda e: e["command"].__setitem__(-1, "sandbox.localhost:5691"),
            "no host": lambda e: e.update(command=list(check.EDITOR_COMMAND[:-1])),
            "the gateway's app": lambda e: e.update(command=check.GATEWAY_COMMAND),
            "another image": lambda e: e.update(image="alpine/socat:latest"),
            "a build": lambda e: e.update(build={"context": "."}),
            "a writable file system": lambda e: e.pop("read_only"),
            "its capabilities": lambda e: e.pop("cap_drop"),
            "a capability back": lambda e: e.update(cap_add=["NET_RAW"]),
            "privileged": lambda e: e.update(privileged=True),
            "a mount": lambda e: e.update(
                volumes=[{"type": "bind", "source": "/", "target": "/h"}]
            ),
            "the link": lambda e: e["networks"].update(link=None),
            "the host's network": lambda e: e.update(network_mode="host"),
            "no alias where it listens": lambda e: e["networks"].update(editor={}),
        }
        for label, change in cases.items():
            with self.subTest(label):
                opened = opened_sim()
                change(opened["services"]["editor"])
                self.assertTrue(editor_findings(opened))


def platform_files() -> dict[str, Any]:
    """deploy/compose.yaml as compose renders it, as far as the link check reads it."""
    return {
        "services": {
            "platform-api": {
                "image": "wab/platform-api:dev",
                "environment": {"WAB_NODE_KEY": made_up("WAB_NODE_KEY")},
                "networks": {"default": None},
                "ports": [{"target": 8000, "published": "8000"}],
            },
            "n8n": {"image": "wab/n8n:dev", "networks": {"default": None, "runners": None}},
            "postgres": {"image": "postgres:17", "networks": {"default": None}},
            "agent-runtime": {"image": "wab/agent-runtime:dev", "networks": {"default": None}},
        },
        "networks": {
            "default": {"name": "wab_default"},
            "runners": {"name": "wab_runners", "internal": True},
        },
    }


def linked_files() -> dict[str, Any]:
    """deploy/compose.yaml with deploy/compose.simulation-link.yaml over it."""
    linked = platform_files()
    api = linked["services"]["platform-api"]
    api["networks"]["simulation-link"] = None
    api["environment"] |= {
        "SIMULATION_URL": "http://simulation-gateway:8600",
        "SIMULATION_START_SECRET": made_up("SIMULATION_START_SECRET"),
        "SANDBOX_ROUTES_SECRET": made_up("SANDBOX_ROUTES_SECRET"),
        "SANDBOX_EDITOR_URL": "",
    }
    linked["networks"]["simulation-link"] = {"name": "simn8n_link", "external": True}
    return linked


def link_findings(linked: dict[str, Any]) -> list[str]:
    return check.link_findings(good_sim(), platform_files(), linked)


class LinkFileTest(unittest.TestCase):
    def test_platform_api_alone_on_the_simulations_link_passes(self) -> None:
        self.assertEqual(link_findings(linked_files()), [])

    def test_another_platform_service_on_the_link_fails(self) -> None:
        for service in ("n8n", "postgres", "agent-runtime"):
            with self.subTest(service=service):
                linked = linked_files()
                linked["services"][service]["networks"]["simulation-link"] = None
                self.assertIn(service, " ".join(link_findings(linked)))

    def test_a_link_that_is_not_the_simulations_fails(self) -> None:
        cases = {
            "a network the platform makes": lambda f: f["networks"]["simulation-link"].pop(
                "external"
            ),
            "another stack's network": lambda f: f["networks"]["simulation-link"].update(
                name="simn8n_sim"
            ),
            "one more network": lambda f: (
                f["networks"].update(other={"name": "x", "external": True}),
                f["services"]["platform-api"]["networks"].update(other=None),
            ),
            "platform-api off the link": lambda f: f["services"]["platform-api"]["networks"].pop(
                "simulation-link"
            ),
        }
        for label, change in cases.items():
            with self.subTest(label):
                linked = linked_files()
                change(linked)
                self.assertTrue(link_findings(linked))

    def test_platform_api_calls_the_gateway_by_its_name_on_the_link(self) -> None:
        for url in (
            "http://n8n:5678",
            "http://platform-api:8000",
            "https://gateway.example.com",
            "",
        ):
            with self.subTest(url=url):
                linked = linked_files()
                linked["services"]["platform-api"]["environment"]["SIMULATION_URL"] = url
                self.assertIn("SIMULATION_URL", " ".join(link_findings(linked)))
        linked = linked_files()
        linked["services"]["platform-api"]["environment"]["SIMULATION_URL"] = "http://gateway:8600"
        self.assertEqual(link_findings(linked), [])

    def test_a_start_secret_written_in_the_file_fails(self) -> None:
        for name in ("SIMULATION_START_SECRET", "SANDBOX_ROUTES_SECRET"):
            with self.subTest(name=name):
                linked = linked_files()
                linked["services"]["platform-api"]["environment"][name] = "abc123"
                self.assertIn(name, " ".join(link_findings(linked)))

    def test_the_sandbox_editor_address_is_empty_or_its_own_host_name(self) -> None:
        for url, ok in (
            ("", True),
            ("http://sandbox.localhost:5690", True),
            ("http://localhost:5690", False),
            ("http://127.0.0.1:5690", False),
            ("http://evil.example:5690", False),
        ):
            with self.subTest(url=url):
                linked = linked_files()
                linked["services"]["platform-api"]["environment"]["SANDBOX_EDITOR_URL"] = url
                found = " ".join(link_findings(linked))
                self.assertEqual("SANDBOX_EDITOR_URL" not in found, ok, found)

    def test_a_link_without_the_sandbox_routes_secret_fails(self) -> None:
        linked = linked_files()
        del linked["services"]["platform-api"]["environment"]["SANDBOX_ROUTES_SECRET"]
        self.assertIn("SANDBOX_ROUTES_SECRET", " ".join(link_findings(linked)))

    def test_the_link_file_changes_platform_api_and_nothing_else(self) -> None:
        cases = {
            "another setting": lambda f: f["services"]["platform-api"]["environment"].update(
                JIRA_API_TOKEN=made_up("JIRA_API_TOKEN")
            ),
            "the model turned on": lambda f: f["services"]["platform-api"]["environment"].update(
                SIMULATION_MODEL="on"
            ),
            "another port": lambda f: f["services"]["platform-api"].update(ports=[]),
            "another service": lambda f: f["services"].update(debug={"image": "busybox"}),
            "n8n changed": lambda f: f["services"]["n8n"].update(image="wab/n8n:other"),
        }
        for label, change in cases.items():
            with self.subTest(label):
                linked = linked_files()
                change(linked)
                self.assertTrue(link_findings(linked))


class RunningTest(unittest.TestCase):
    def secrets(self) -> dict[str, str]:
        env_file = (
            f"N8N_ENCRYPTION_KEY={PLATFORM_KEY}\nN8N_OWNER_EMAIL=owner@example.com\n"
            "GITHUB_TOKEN=\n# STEP_KEY=commented-out-value\nTEAM_TIME_ZONE=Asia/Singapore\n"
        )
        environ = {"SIM_NODE_KEY": SIM_KEY, "GITHUB_TOKEN": "gh" + "x" * 20, "PATH": "/bin:/usr"}
        return check.secret_values(env_file, environ)

    def test_the_platform_keys_are_its_own_and_never_the_simulations(self) -> None:
        self.assertEqual(sorted(self.secrets()), ["GITHUB_TOKEN", "N8N_ENCRYPTION_KEY"])

    def test_a_platform_key_in_a_container_is_named_but_not_shown(self) -> None:
        held = {"DATABASE_URL_OWNER": f"postgresql://wab_owner:{PLATFORM_KEY}@postgres/platform"}
        found = check.held_findings("simn8n-bootstrap-1", held, self.secrets())
        self.assertEqual(
            found,
            ["simn8n-bootstrap-1 holds the platform's N8N_ENCRYPTION_KEY in DATABASE_URL_OWNER"],
        )
        self.assertNotIn(PLATFORM_KEY, " ".join(found))
        self.assertEqual(check.held_findings("n8n", {"WAB_NODE_KEY": SIM_KEY}, self.secrets()), [])

    def test_only_mock_keys_pass(self) -> None:
        hosts = check.sim_hosts(good_sim())
        mock = [
            {
                "name": "GitHub",
                "type": "githubApi",
                "data": {"server": "http://mock-github:8200", "accessToken": SIM_KEY},
            },
            {
                "name": "Jira",
                "type": "jiraSoftwareServerPatApi",
                "data": {"domain": "http://gateway:8600", "personalAccessToken": SIM_KEY},
            },
            {
                "name": "Slack",
                "type": "slackApi",
                "data": {"accessToken": "mock-slack-token", "allowedHttpRequestDomains": "all"},
            },
        ]
        self.assertEqual(check.credential_findings(mock, self.secrets(), hosts), [])

    def test_a_real_key_in_n8n_fails(self) -> None:
        hosts = check.sim_hosts(good_sim())
        for data, said in (
            ({"server": "https://api.github.com", "accessToken": SIM_KEY}, "api.github.com"),
            ({"domain": "jira.example.com", "token": SIM_KEY}, "jira.example.com"),
            (
                {"server": "http://mock-github:8200", "accessToken": PLATFORM_KEY},
                "N8N_ENCRYPTION_KEY",
            ),
            ({"headers": [{"value": f"Bearer {PLATFORM_KEY}"}]}, "N8N_ENCRYPTION_KEY"),
        ):
            with self.subTest(said=said):
                key = [{"name": "Real", "type": "githubApi", "data": data}]
                found = " ".join(check.credential_findings(key, self.secrets(), hosts))
                self.assertIn(said, found)
                self.assertNotIn(PLATFORM_KEY, found)

    def test_a_route_out_fails_and_a_mock_out_of_reach_fails(self) -> None:
        for service, (out_of_reach, in_reach) in check.ROUTES.items():
            with self.subTest(service=service):
                reached = {url: (False, "ENOTFOUND") for url in out_of_reach}
                reached |= {url: (True, "answered 200") for url in in_reach}
                self.assertEqual(check.route_findings(service, reached), [])
                out = dict(reached, **{"https://api.github.com/": (True, "answered 200")})
                self.assertIn(
                    f"{service} reaches https://api.github.com/",
                    " ".join(check.route_findings(service, out)),
                )
                blind = dict(reached, **{in_reach[0]: (False, "ENOTFOUND")})
                self.assertIn("sees no route", " ".join(check.route_findings(service, blind)))

    def test_n8n_must_reach_the_gateway_and_the_gateway_only_the_simulation(self) -> None:
        n8n_out, n8n_in = check.ROUTES["n8n"]
        gateway_out, gateway_in = check.ROUTES["gateway"]
        self.assertIn("http://gateway:8600/healthz", n8n_in)
        self.assertIn("http://n8n:5678/healthz", gateway_in)
        self.assertIn("http://platform-api:8000/healthz", n8n_out)
        for out in (n8n_out, gateway_out):
            self.assertIn("https://api.github.com/", out)
            self.assertIn("http://1.1.1.1/", out)
            self.assertIn("http://host.docker.internal/", out)
        # The gateway shares the link with platform-api, so platform-api's own name may answer it.
        # The linked platform's other services are checked by address (platform_probes).
        self.assertFalse([url for url in gateway_out if "platform-api" in url])

    def containers(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        def container(cid: str, service: str, env: list[str], networks: list[str]) -> dict:
            return {
                "Id": cid,
                "Name": f"/simn8n-{service}-1",
                "Image": f"sha256:{service}",
                "Config": {"Labels": {"com.docker.compose.service": service}, "Env": env},
                "HostConfig": {"NetworkMode": networks[0], "PortBindings": {}},
                "NetworkSettings": {"Networks": {n: {} for n in networks}},
            }

        containers = [
            container(
                "c1",
                "n8n",
                ["PATH=/bin", f"WAB_NODE_KEY={SIM_KEY}"],
                ["simn8n_sim", "simn8n_runners"],
            ),
            container("c2", "mock-github", ["PATH=/bin"], ["simn8n_sim"]),
        ]
        networks = [
            {"Name": "simn8n_sim", "Internal": True, "Containers": {"c1": {}, "c2": {}}},
            {"Name": "simn8n_runners", "Internal": True, "Containers": {"c1": {}}},
        ]
        return containers, networks

    def container_findings(self, change: Any = None) -> list[str]:
        containers, networks = self.containers()
        if change:
            change(containers, networks)
        image_env = {"sha256:n8n": {"PATH"}, "sha256:mock-github": {"PATH"}}
        return check.container_findings(containers, networks, image_env, self.secrets())

    def test_the_running_stack_as_built_passes(self) -> None:
        self.assertEqual(self.container_findings(), [])

    def test_a_way_out_or_a_stranger_in_the_running_stack_fails(self) -> None:
        cases = {
            "a container from another project": lambda c, n: n[0]["Containers"].update(x={}),
            "a network that is not internal": lambda c, n: n[0].update(Internal=False),
            "n8n also on the bridge": lambda c, n: c[0]["NetworkSettings"]["Networks"].update(
                bridge={}
            ),
            "the host's network": lambda c, n: c[1]["HostConfig"].update(NetworkMode="host"),
            "a published port": lambda c, n: c[0]["HostConfig"].update(
                PortBindings={"5678/tcp": [{"HostPort": "5678"}]}
            ),
            "a setting not on the list": lambda c, n: c[0]["Config"]["Env"].append(
                "GITHUB_TOKEN=x"
            ),
            "a platform key": lambda c, n: c[1]["Config"]["Env"].append(f"X={PLATFORM_KEY}"),
            "a service not on the list": lambda c, n: c[1]["Config"]["Labels"].update(
                {"com.docker.compose.service": "platform-api"}
            ),
        }
        for label, change in cases.items():
            with self.subTest(label):
                found = self.container_findings(change)
                self.assertTrue(found)
                self.assertNotIn(PLATFORM_KEY, " ".join(found))


START_SECRET = "ss" + "5c8e0a" * 8
"""The simulation's start secret, as deploy/make-env.sh makes it for a laptop or a CI run."""


def platform_container(cid: str, service: str, project: str, addresses: dict[str, str]) -> dict:
    return {
        "Id": cid,
        "Name": f"/{project}-{service}-1",
        "Config": {
            "Labels": {
                "com.docker.compose.service": service,
                "com.docker.compose.project": project,
            }
        },
        "State": {"Running": True},
        "NetworkSettings": {
            "Networks": {name: {"IPAddress": ip} for name, ip in addresses.items()}
        },
    }


def linked_platform() -> dict[str, dict]:
    """A platform linked to the simulation: platform-api on its own network and the link."""
    return {
        "platform-api": platform_container(
            "p1", "platform-api", "wab", {"wab_default": "172.20.0.5", "simn8n_link": "172.30.0.3"}
        ),
        "postgres": platform_container("p2", "postgres", "wab", {"wab_default": "172.20.0.2"}),
        "n8n": platform_container(
            "p3", "n8n", "wab", {"wab_default": "172.20.0.3", "wab_runners": "172.21.0.2"}
        ),
        "agent-runtime": platform_container(
            "p4", "agent-runtime", "wab", {"wab_default": "172.20.0.4"}
        ),
    }


def simulation_running() -> dict[str, dict]:
    return {
        "n8n": platform_container(
            "s1", "n8n", "simn8n", {"simn8n_sim": "172.40.0.4", "simn8n_runners": "172.41.0.2"}
        ),
        "gateway": platform_container(
            "s2", "gateway", "simn8n", {"simn8n_sim": "172.40.0.5", "simn8n_link": "172.30.0.2"}
        ),
        "postgres": platform_container("s3", "postgres", "simn8n", {"simn8n_sim": "172.40.0.2"}),
    }


SANDBOX_SECRET = "sr" + "9d4f2b" * 8
"""The sandbox routes' secret, as deploy/make-env.sh makes it."""


class LinkedTest(unittest.TestCase):
    def secrets(self) -> dict[str, str]:
        env_file = (
            f"N8N_ENCRYPTION_KEY={PLATFORM_KEY}\nSIMULATION_START_SECRET={START_SECRET}\n"
            f"SANDBOX_ROUTES_SECRET={SANDBOX_SECRET}\n"
        )
        return check.secret_values(env_file, {})

    def test_the_sandbox_routes_secret_is_shared_only_as_the_gateways(self) -> None:
        secrets = self.secrets()
        held = {"SANDBOX_ROUTES_SECRET": SANDBOX_SECRET}
        self.assertEqual(check.held_findings("gateway", held, secrets, service="gateway"), [])
        for service, name in (
            ("n8n", "SANDBOX_ROUTES_SECRET"),
            ("n8n", "WAB_START_SECRET"),
            ("n8n-runners", "N8N_RUNNERS_AUTH_TOKEN"),
            ("gateway", "WAB_START_SECRET"),
        ):
            with self.subTest(service=service, name=name):
                found = check.held_findings(
                    service, {name: SANDBOX_SECRET}, secrets, service=service
                )
                self.assertEqual(
                    found, [f"{service} holds the platform's SANDBOX_ROUTES_SECRET in {name}"]
                )
                self.assertNotIn(SANDBOX_SECRET, " ".join(found))

    def test_n8n_never_holds_the_sandbox_routes_secret_as_a_key(self) -> None:
        hosts = check.sim_hosts(good_sim())
        key = [{"name": "Hook", "type": "httpHeaderAuth", "data": {"value": SANDBOX_SECRET}}]
        found = check.credential_findings(key, self.secrets(), hosts)
        self.assertIn("SANDBOX_ROUTES_SECRET", " ".join(found))
        self.assertNotIn(SANDBOX_SECRET, " ".join(found))

    def test_the_start_secret_is_shared_only_as_the_start_secret(self) -> None:
        secrets = self.secrets()
        for service in ("n8n", "gateway"):
            held = {"WAB_START_SECRET": START_SECRET}
            self.assertEqual(check.held_findings(service, held, secrets, service=service), [])
        for service, name, value in (
            ("mock-slack", "WAB_START_SECRET", START_SECRET),
            ("n8n", "WAB_NODE_KEY", START_SECRET),
            ("gateway", "N8N_OWNER_PASSWORD", START_SECRET),
            ("gateway", "WAB_START_SECRET", START_SECRET + "x"),
        ):
            with self.subTest(service=service, name=name):
                found = check.held_findings(service, {name: value}, secrets, service=service)
                self.assertEqual(
                    found, [f"{service} holds the platform's SIMULATION_START_SECRET in {name}"]
                )

    def test_n8n_never_holds_the_start_secret_as_a_key(self) -> None:
        hosts = check.sim_hosts(good_sim())
        key = [{"name": "Hook", "type": "httpHeaderAuth", "data": {"value": START_SECRET}}]
        found = check.credential_findings(key, self.secrets(), hosts)
        self.assertIn("SIMULATION_START_SECRET", " ".join(found))
        self.assertNotIn(START_SECRET, " ".join(found))

    def link_findings(self, change: Any = None, platform: str | None = "wab") -> list[str]:
        sim = simulation_running()
        gateway = dict(sim["gateway"], Image="sha256:gateway", HostConfig={"PortBindings": {}})
        gateway["HostConfig"]["NetworkMode"] = "simn8n_sim"
        gateway["Config"] = dict(gateway["Config"], Env=["PATH=/bin"])
        networks = [
            {"Name": "simn8n_sim", "Internal": True, "Containers": {"s2": {}}},
            {
                "Name": "simn8n_link",
                "Internal": True,
                "Labels": {"com.docker.compose.network": "link"},
                "Containers": {"s2": {}, "p1": {}},
            },
        ]
        strangers = {"p1": linked_platform()["platform-api"]}
        if change:
            change(networks, strangers)
        return check.container_findings(
            [gateway],
            networks,
            {"sha256:gateway": {"PATH"}},
            self.secrets(),
            strangers=strangers,
            platform=platform,
        )

    def test_platform_api_alone_beside_the_gateway_on_the_link_passes(self) -> None:
        self.assertEqual(self.link_findings(), [])
        self.assertEqual(self.link_findings(platform=None), [])

    def test_anything_else_on_the_link_fails(self) -> None:
        def stranger(service: str, project: str = "wab") -> Any:
            def change(networks: list[dict], strangers: dict[str, dict]) -> None:
                networks[1]["Containers"]["p9"] = {}
                strangers["p9"] = platform_container("p9", service, project, {})

            return change

        cases = {
            "the platform's n8n": stranger("n8n"),
            "the platform's postgres": stranger("postgres"),
            "the platform's agent-runtime": stranger("agent-runtime"),
            "another stack's platform-api": stranger("platform-api", "wab-e2e"),
            "a container compose didn't start": stranger(""),
            "a stranger on the simulation's own network": lambda n, s: n[0]["Containers"].update(
                p1={}
            ),
            "a link with a way out": lambda n, s: n[1].update(Internal=False),
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.assertTrue(self.link_findings(change))

    def test_a_linked_platform_is_whole_and_on_the_link(self) -> None:
        self.assertEqual(
            check.linked_platform_findings("wab", linked_platform(), "simn8n_link"), []
        )
        missing = linked_platform()
        missing.pop("agent-runtime")
        self.assertIn(
            "agent-runtime",
            " ".join(check.linked_platform_findings("wab", missing, "simn8n_link")),
        )
        unlinked = linked_platform()
        unlinked["platform-api"]["NetworkSettings"]["Networks"].pop("simn8n_link")
        self.assertIn(
            "not on the link",
            " ".join(check.linked_platform_findings("wab", unlinked, "simn8n_link")),
        )

    def probes(self) -> list[Any]:
        return check.platform_probes(simulation_running(), linked_platform())

    def test_each_platform_address_is_probed_from_the_simulation(self) -> None:
        kept = {(p.origin, p.host, p.port) for p in self.probes() if not p.reach}
        for host, port in (
            ("172.20.0.5", 8000),
            ("172.30.0.3", 8000),
            ("172.20.0.2", 5432),
            ("172.20.0.3", 5678),
            ("172.21.0.2", 5678),
            ("172.20.0.4", 8100),
        ):
            with self.subTest(host=host):
                self.assertIn(("n8n", host, port), kept)
        for host, port in (
            ("172.20.0.2", 5432),
            ("172.20.0.3", 5678),
            ("172.21.0.2", 5678),
            ("172.20.0.4", 8100),
        ):
            with self.subTest(host=host):
                self.assertIn(("gateway", host, port), kept)
        self.assertFalse([p for p in kept if p[0] == "gateway" and p[2] == 8000])
        for origin in ("the platform's n8n", "the platform's agent-runtime"):
            for host in ("172.40.0.5", "172.30.0.2"):
                self.assertIn((origin, host, 8600), kept)

    def test_each_probe_has_a_route_it_must_see(self) -> None:
        seen = {(p.origin, p.host, p.port) for p in self.probes() if p.reach}
        self.assertEqual(
            seen,
            {
                ("the platform's platform-api", "simulation-gateway", 8600),
                ("the platform's n8n", "172.20.0.2", 5432),
                ("the platform's agent-runtime", "172.20.0.2", 5432),
            },
        )

    def test_a_route_across_fails_and_a_blind_probe_fails(self) -> None:
        probes = self.probes()
        answered = [(p, p.reach, "connected" if p.reach else "ENETUNREACH") for p in probes]
        self.assertEqual(check.probe_findings(answered), [])
        across = [
            (p, True, "connected") if p.port == 5432 and not p.reach else (p, ok, how)
            for p, ok, how in answered
        ]
        found = " ".join(check.probe_findings(across))
        self.assertIn("n8n reaches the platform's postgres at 172.20.0.2:5432", found)
        self.assertIn("gateway reaches the platform's postgres", found)
        blind = [(p, False, "ENETUNREACH") if p.reach else (p, ok, how) for p, ok, how in answered]
        self.assertIn("sees no route", " ".join(check.probe_findings(blind)))

    def test_the_start_secret_has_at_least_32_characters(self) -> None:
        self.assertEqual(check.shared_secret_findings(self.secrets()), [])
        sandbox = f"SANDBOX_ROUTES_SECRET={SANDBOX_SECRET}\n"
        for env_file, said in (
            ("SIMULATION_START_SECRET=" + "a1" * 15 + "b\n" + sandbox, "shorter than 32"),
            ("SIMULATION_START_SECRET=\n" + sandbox, "no SIMULATION_START_SECRET"),
            (sandbox, "no SIMULATION_START_SECRET"),
            (f"SIMULATION_START_SECRET={START_SECRET}\n", "no SANDBOX_ROUTES_SECRET"),
            (
                f"SIMULATION_START_SECRET={START_SECRET}\nSANDBOX_ROUTES_SECRET=" + "a1" * 15,
                "SANDBOX_ROUTES_SECRET is shorter than 32",
            ),
            (
                f"SIMULATION_START_SECRET={START_SECRET}\nSANDBOX_ROUTES_SECRET={START_SECRET}",
                "which n8n holds",
            ),
        ):
            with self.subTest(said=said):
                found = check.shared_secret_findings(check.secret_values(env_file, {}))
                self.assertIn(said, " ".join(found))
                self.assertNotIn("a1" * 15, " ".join(found))


def container_with(service: str, env: dict[str, str]) -> dict[str, Any]:
    container = platform_container(f"c-{service}", service, "simn8n", {})
    container["Config"]["Env"] = [f"{name}={value}" for name, value in env.items()]
    return container


def running_editor(**host: Any) -> dict[str, Any]:
    container = platform_container(
        "e1", "editor", "simn8n", {"simn8n_sim": "172.40.0.9", "simn8n_editor": "172.50.0.2"}
    )
    container["Image"] = "sha256:gateway"
    container["Config"]["Env"] = ["PATH=/opt/venv/bin"]
    container["Config"]["Cmd"] = [*check.EDITOR_COMMAND, "sandbox.localhost:5690"]
    container["HostConfig"] = {
        "NetworkMode": "simn8n_sim",
        "PortBindings": {"5678/tcp": [{"HostIp": "127.0.0.1", "HostPort": "5690"}]},
        "ReadonlyRootfs": True,
        "CapDrop": ["ALL"],
        **host,
    }
    return container


def editor_networks(on_editor: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [
        {"Name": "simn8n_sim", "Internal": True, "Containers": {"e1": {}}},
        {
            "Name": "simn8n_editor",
            "Internal": False,
            "Labels": {"com.docker.compose.network": "editor"},
            "Containers": on_editor if on_editor is not None else {"e1": {}},
        },
    ]


class EditorRunningTest(unittest.TestCase):
    """The running editor: one port on 127.0.0.1, its own network holds it alone, and nothing in
    the sandbox can open it."""

    def found(
        self, editor: dict[str, Any], networks: list[dict[str, Any]] | None = None
    ) -> list[str]:
        others = [] if networks is None else [running_editor_other()]
        return check.container_findings(
            [editor, *others],
            networks or editor_networks(),
            {"sha256:gateway": {"PATH"}},
            {},
        )

    def test_the_editor_as_run_passes(self) -> None:
        self.assertEqual(self.found(running_editor()), [])

    def test_a_port_on_another_address_or_another_port_fails(self) -> None:
        for label, bindings in {
            "every address": {"5678/tcp": [{"HostIp": "", "HostPort": "5690"}]},
            "0.0.0.0": {"5678/tcp": [{"HostIp": "0.0.0.0", "HostPort": "5690"}]},
            "two bindings": {
                "5678/tcp": [
                    {"HostIp": "127.0.0.1", "HostPort": "5690"},
                    {"HostIp": "::1", "HostPort": "5690"},
                ]
            },
            "the broker too": {
                "5678/tcp": [{"HostIp": "127.0.0.1", "HostPort": "5690"}],
                "5679/tcp": [{"HostIp": "127.0.0.1", "HostPort": "5691"}],
            },
        }.items():
            with self.subTest(label):
                found = self.found(running_editor(PortBindings=bindings))
                self.assertTrue(found)

    def test_a_writable_or_capable_editor_fails(self) -> None:
        for host in (
            {"ReadonlyRootfs": False},
            {"CapDrop": []},
            {"CapAdd": ["NET_ADMIN"]},
            {"Privileged": True},
        ):
            with self.subTest(host=host):
                self.assertTrue(self.found(running_editor(**host)))

    def test_another_command_or_a_setting_fails(self) -> None:
        editor = running_editor()
        editor["Config"]["Cmd"] = ["sh", "-c", "env"]
        self.assertIn("not the sandbox_editor", " ".join(self.found(editor)))
        editor = running_editor()
        editor["Config"]["Env"].append("WAB_NODE_KEY=x" * 3)
        self.assertIn("WAB_NODE_KEY", " ".join(self.found(editor)))

    def test_another_container_on_the_editors_network_fails(self) -> None:
        networks = editor_networks({"e1": {}, "n1": {}})
        self.assertIn(
            "holds more than the editor", " ".join(self.found(running_editor(), networks))
        )

    def test_any_other_network_that_is_not_internal_fails(self) -> None:
        networks = editor_networks()
        networks[0]["Internal"] = False
        self.assertIn(
            "simn8n_sim is not internal", " ".join(self.found(running_editor(), networks))
        )

    def test_a_port_on_any_other_container_still_fails(self) -> None:
        n8n = running_editor_other()
        n8n["HostConfig"]["PortBindings"] = {
            "5678/tcp": [{"HostIp": "127.0.0.1", "HostPort": "5678"}]
        }
        found = check.container_findings(
            [running_editor(), n8n],
            editor_networks(),
            {"sha256:gateway": {"PATH"}, "sha256:n8n": {"PATH"}},
            {},
        )
        self.assertIn("simn8n-n8n-1 publishes a port", " ".join(found))

    def test_the_editors_port_is_found_and_probed_from_the_host_side(self) -> None:
        self.assertEqual(check.editor_port([running_editor()]), 5690)
        self.assertIsNone(check.editor_port([running_editor_other()]))
        self.assertIn(5690, check.host_ports({"editor": running_editor()}))

    def test_nothing_in_the_sandbox_can_open_the_editor(self) -> None:
        probes = check.editor_probes(simulation_running(), running_editor())
        kept = {(p.origin, p.host) for p in probes if not p.reach}
        self.assertEqual(
            kept,
            {
                (origin, host)
                for origin in ("n8n", "gateway")
                for host in ("172.40.0.9", "172.50.0.2", "editor")
            },
        )
        self.assertTrue(all(p.port == 5678 for p in probes))
        [seen] = [p for p in probes if p.reach]
        self.assertEqual((seen.origin, seen.host, seen.port), ("editor", "n8n", 5678))
        answered = [(p, True, "connected") for p in probes]
        self.assertIn("n8n reaches the editor", " ".join(check.probe_findings(answered)))

    def test_an_editor_that_does_not_answer_fails(self) -> None:
        self.assertEqual(check.editor_answer_findings(None), ["the editor publishes no port"])
        found = " ".join(check.editor_answer_findings(1, timeout=0.5))
        self.assertIn("answered URLError to /healthz for sandbox.localhost, not 200", found)

    def test_an_editor_that_checks_host_origin_and_path_passes(self) -> None:
        with fake_editor(checks=True) as port:
            self.assertEqual(check.editor_answer_findings(port), [])

    def test_an_editor_that_passes_everything_fails(self) -> None:
        with fake_editor(checks=False) as port:
            found = " ".join(check.editor_answer_findings(port))
        for what in ("for 127.0.0.1", "for localhost", "from http://localhost:5678", "/webhook/"):
            self.assertIn(what, found)

    def test_a_running_n8n_with_another_editor_address_fails(self) -> None:
        n8n = running_editor_other()
        n8n["Config"]["Env"].append("N8N_EDITOR_BASE_URL=http://localhost:5690/")
        found = check.container_findings(
            [running_editor(), n8n],
            editor_networks(),
            {"sha256:gateway": {"PATH"}, "sha256:n8n": {"PATH"}},
            {},
        )
        self.assertIn("N8N_EDITOR_BASE_URL is not the editor", " ".join(found))
        n8n["Config"]["Env"][-1] = "N8N_EDITOR_BASE_URL=http://sandbox.localhost:5690/"
        found = check.container_findings(
            [running_editor(), n8n],
            editor_networks(),
            {"sha256:gateway": {"PATH"}, "sha256:n8n": {"PATH"}},
            {},
        )
        self.assertEqual(found, [])
        found = check.container_findings([n8n], editor_networks({}), {"sha256:n8n": {"PATH"}}, {})
        self.assertIn("N8N_EDITOR_BASE_URL", " ".join(found))

    def test_a_running_editor_for_another_host_fails(self) -> None:
        editor = running_editor()
        editor["Config"]["Cmd"][-1] = "localhost:5690"
        self.assertIn("not the sandbox_editor module", " ".join(self.found(editor)))


@contextlib.contextmanager
def fake_editor(*, checks: bool) -> Iterator[int]:
    """An editor on 127.0.0.1 that answers as the sandbox_editor module does, or passes
    everything."""

    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            port = self.server.server_address[1]
            status = 200
            if checks and self.headers.get("Host") != f"sandbox.localhost:{port}":
                status = 421
            elif checks and self.headers.get("Origin") not in (
                None,
                f"http://sandbox.localhost:{port}",
            ):
                status = 403
            elif checks and self.path.startswith(("/webhook", "/form")):
                status = 404
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def running_editor_other() -> dict[str, Any]:
    n8n = platform_container("n1", "n8n", "simn8n", {"simn8n_sim": "172.40.0.4"})
    n8n["Image"] = "sha256:n8n"
    n8n["Config"]["Env"] = ["PATH=/bin"]
    n8n["HostConfig"] = {"NetworkMode": "simn8n_sim", "PortBindings": {}}
    return n8n


class SandboxSecretRunningTest(unittest.TestCase):
    """The running stack: only the gateway holds its sandbox routes' secret."""

    def stack(self, **extra: dict[str, str]) -> list[dict[str, Any]]:
        envs = {
            "gateway": {"SANDBOX_ROUTES_SECRET": SANDBOX_SECRET, "WAB_START_SECRET": START_SECRET},
            "n8n": {"WAB_START_SECRET": START_SECRET, "WAB_NODE_KEY": SIM_KEY},
            "n8n-runners": {"N8N_RUNNERS_AUTH_TOKEN": "rt" + "0" * 30},
        }
        for service, env in extra.items():
            envs[service.replace("_", "-")] = {**envs.get(service.replace("_", "-"), {}), **env}
        return [container_with(service, env) for service, env in envs.items()]

    def test_the_gateway_alone_holding_it_passes(self) -> None:
        self.assertEqual(check.held_sandbox_secret_findings(self.stack()), [])

    def test_n8n_or_its_runner_holding_it_under_any_name_fails(self) -> None:
        for service, name in (
            ("n8n", "SANDBOX_ROUTES_SECRET"),
            ("n8n", "N8N_CUSTOM"),
            ("n8n_runners", "N8N_RUNNERS_AUTH_TOKEN"),
            ("n8n_runners", "N8N_RUNNERS_ALLOWED_ENV"),
        ):
            with self.subTest(service=service, name=name):
                found = check.held_sandbox_secret_findings(
                    self.stack(**{service: {name: f"x{SANDBOX_SECRET}x"}})
                )
                self.assertEqual(
                    found,
                    [
                        f"simn8n-{service.replace('_', '-')}-1 holds the gateway's "
                        f"SANDBOX_ROUTES_SECRET in {name}"
                    ],
                )
                self.assertNotIn(SANDBOX_SECRET, " ".join(found))

    def test_a_gateway_without_it_fails(self) -> None:
        stack = self.stack(gateway={"SANDBOX_ROUTES_SECRET": ""})
        self.assertIn(
            "holds no SANDBOX_ROUTES_SECRET", " ".join(check.held_sandbox_secret_findings(stack))
        )

    def test_n8n_keys_are_checked_against_it(self) -> None:
        secret = check.gateway_sandbox_secret(self.stack())
        self.assertEqual(list(secret.values()), [SANDBOX_SECRET])
        key = [{"name": "Hook", "type": "httpHeaderAuth", "data": {"value": SANDBOX_SECRET}}]
        found = check.credential_findings(key, secret, check.sim_hosts(good_sim()))
        self.assertIn("SANDBOX_ROUTES_SECRET", " ".join(found))
        self.assertNotIn(SANDBOX_SECRET, " ".join(found))


def simulation_networks() -> list[dict[str, Any]]:
    def network(name: str, gateway: str) -> dict[str, Any]:
        return {"Name": name, "Internal": True, "IPAM": {"Config": [{"Gateway": gateway}]}}

    return [
        network("simn8n_sim", "172.40.0.1"),
        network("simn8n_runners", "172.41.0.1"),
        network("simn8n_link", "172.30.0.1"),
    ]


class HostTest(unittest.TestCase):
    """The host, at the address each of the simulation's networks gives it, is out of reach of
    the simulation n8n and the gateway, linked or not. host.docker.internal never resolves on an
    internal network, so its name alone proves nothing."""

    def test_each_networks_gateway_is_the_hosts_address(self) -> None:
        self.assertEqual(
            check.network_gateways(simulation_networks()),
            ["172.30.0.1", "172.40.0.1", "172.41.0.1"],
        )
        bare = [{"Name": "x", "IPAM": {"Config": [{"Subnet": "10.0.0.0/24"}]}}]
        self.assertEqual(check.network_gateways(bare), [])

    def test_the_platforms_ports_and_those_a_linked_platform_publishes_are_probed(self) -> None:
        self.assertEqual(check.host_ports({}), [5432, 5678, 8000])
        platform = linked_platform()
        platform["platform-api"]["HostConfig"] = {
            "PortBindings": {"8000/tcp": [{"HostIp": "", "HostPort": "18000"}]}
        }
        platform["n8n"]["HostConfig"] = {
            "PortBindings": {"5678/tcp": [{"HostIp": "127.0.0.1", "HostPort": "25678"}]}
        }
        self.assertEqual(check.host_ports(platform), [5432, 5678, 8000, 18000, 25678])

    def test_the_host_is_probed_from_n8n_and_the_gateway_at_each_address(self) -> None:
        hosts = check.network_gateways(simulation_networks())
        probes = check.host_probes(simulation_running(), hosts, [5432, 8000])
        kept = {(p.origin, p.host, p.port) for p in probes if not p.reach}
        self.assertEqual(
            kept,
            {
                (origin, host, port)
                for origin in ("n8n", "gateway")
                for host in hosts
                for port in (5432, 8000)
            },
        )
        self.assertTrue(all(p.target == "the host" for p in probes if not p.reach))
        seen = {(p.origin, p.host, p.port) for p in probes if p.reach}
        self.assertEqual(seen, {("n8n", "172.40.0.2", 5432), ("gateway", "172.40.0.2", 5432)})

    def test_the_host_in_reach_fails(self) -> None:
        probes = check.host_probes(simulation_running(), ["172.40.0.1"], [8000])
        answered = [(p, True, "connected") for p in probes]
        found = " ".join(check.probe_findings(answered))
        self.assertIn("n8n reaches the host at 172.40.0.1:8000", found)
        self.assertIn("gateway reaches the host at 172.40.0.1:8000", found)


if __name__ == "__main__":
    unittest.main()
