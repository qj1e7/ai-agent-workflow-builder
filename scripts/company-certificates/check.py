"""Runs n8n's own GitLab and Jira blocks against systems whose certificate comes from a company's
own authority (ADR 0071, section 9), on our n8n image with COMPANY_CERTIFICATES set. CI runs it on
the image the pack smoke built.

It starts our n8n, PostgreSQL and stand_in.py in place of the company's GitLab and Jira. n8n sits on
a network with no way out. The authority and every certificate are made at the start and gone at the
end. GitLab's key is saved and tested by platform-api's own code. Settings, Systems has no form
for a Jira Data Center key, so that key goes into n8n by hand, to show n8n's block would reach it.

    cd platform-api && uv run python ../scripts/company-certificates/check.py

N8N_IMAGE names another build of that image. What platform-api itself trusts is a plain test,
platform-api/tests/test_company_certificates.py."""

import asyncio
import json
import secrets
import signal
import subprocess
import sys
import tempfile
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import httpx
import psycopg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GOOGLE = HERE.parent / "google-sheets-key"
# This folder leaves the path, as both folders hold a check.py and a stand_in.py.
sys.path[:] = [str(GOOGLE), str(ROOT / "platform-api"), *sys.path[1:]]

import check as sheets  # noqa: E402
from tests.made_up_authority import DAY, Authority, private_text  # noqa: E402

from platform_api.auth import DEV_PEOPLE  # noqa: E402
from platform_api.orchestration.model_settings import KeyBox  # noqa: E402
from platform_api.orchestration.n8n import N8nApi, N8nClient  # noqa: E402
from platform_api.orchestration.n8n_credentials import PlatformKeys  # noqa: E402
from platform_api.orchestration.people_store import People  # noqa: E402
from platform_api.orchestration.platform_addresses import PlatformAddresses  # noqa: E402
from platform_api.orchestration.system_keys import Saved, SystemKeys  # noqa: E402
from platform_api.settings import N8nOwner  # noqa: E402
from platform_api.shared import Principal  # noqa: E402

GITLAB, JIRA = "gitlab.ncs.example", "jira.ncs.example"
FAULTS = {
    "stranger.ncs.example": "a certificate from an authority nobody named",
    "other.ncs.example": "a certificate for another host",
    "expired.ncs.example": "an expired certificate",
}
HOSTS = (GITLAB, JIRA, *FAULTS)
TRUSTS = """
const tls = require('node:tls');
const { readFileSync } = require('node:fs');
const all = tls.getCACertificates('default');
const ours = readFileSync('/probe/company.pem', 'utf8').trim();
console.log(JSON.stringify({
  company: all.some((one) => one.trim() === ours),
  public: tls.rootCertificates.every((one) => all.includes(one)),
}));
"""


class Stack(sheets.Stack):
    def __init__(self, probe: Path) -> None:
        super().__init__(probe)
        self.name = f"company-certificates-{secrets.token_hex(3)}"

    def certificates(self) -> None:
        company = Authority()
        made = {host: company.for_host(host) for host in (GITLAB, JIRA)}
        made["stranger.ncs.example"] = Authority("Nobody named").for_host("stranger.ncs.example")
        made["other.ncs.example"] = company.for_host(GITLAB)
        made["expired.ncs.example"] = company.for_host("expired.ncs.example", -3 * DAY, -DAY)
        for host, text in made.items():
            (self.probe / f"{host}.pem").write_text(text)
        files = {
            "hosts": "\n".join(HOSTS),
            "company.pem": company.pem,
            "broken.pem": company.pem.replace("\n", "\nAAAA", 2),
            "empty.pem": "",
            "expired.pem": company.pem + Authority("Old company", -3 * DAY, -DAY).pem,
            "server.pem": made[GITLAB].split("-----BEGIN PRIVATE")[0],
            "key.pem": company.pem + private_text(company.key),
            "trusts.sh": f'#!/bin/sh\nnode -e "{TRUSTS.replace(chr(10), " ")}"\n',
            "stand_in.py": (HERE / "stand_in.py").read_text(),
        }
        for name, text in files.items():
            (self.probe / name).write_text(text)
        (self.probe / "trusts.sh").chmod(0o755)

    def start(self) -> tuple[str, str, str]:
        self.network = sheets.run("docker", "network", "create", "--internal", self.name)
        postgres = self._run(
            *("--env", "POSTGRES_PASSWORD=test", "--publish", "127.0.0.1:0:5432"),
            *("--memory", "300m", "--tmpfs", "/var/lib/postgresql/data", sheets.POSTGRES),
        )
        sheets.run("docker", "network", "connect", "--alias", "db", self.network, postgres)
        systems = self._run(
            *("--publish", "127.0.0.1:0:5678", "--publish", "127.0.0.1:0:8080"),
            *("--volume", f"{self.probe}:/probe:ro", "--volume", f"{GOOGLE}:/google:ro"),
            *(sheets.PYTHON, "python", "/probe/stand_in.py"),
        )
        names = [a for host in HOSTS for a in ("--alias", host)]
        sheets.run("docker", "network", "connect", *names, self.network, systems)
        database = f"postgresql://postgres:test@{self._port(postgres, 5432)}"
        self._ready(database)
        with psycopg.connect(f"{database}/postgres", autocommit=True) as conn:
            conn.execute("CREATE DATABASE n8n")
        settings = {
            "DB_TYPE": "postgresdb",
            "DB_POSTGRESDB_HOST": "db",
            "DB_POSTGRESDB_DATABASE": "n8n",
            "DB_POSTGRESDB_USER": "postgres",
            "DB_POSTGRESDB_PASSWORD": "test",
            "N8N_ENCRYPTION_KEY": secrets.token_hex(16),
            "N8N_SECURE_COOKIE": "false",
            "N8N_DIAGNOSTICS_ENABLED": "false",
            "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
            "N8N_PERSONALIZATION_ENABLED": "false",
            "N8N_DISABLED_MODULES": "mcp-registry",
            "EXECUTIONS_DATA_SAVE_ON_SUCCESS": "all",
            "COMPANY_CERTIFICATES": "/probe/company.pem",
            "N8N_SSRF_PROTECTION_ENABLED": "true",
            "N8N_SSRF_ALLOWED_HOSTNAMES": ",".join(HOSTS),
        }
        self.n8n = self._run(
            *("--network", self.network, "--network-alias", "n8n", "--memory", "900m"),
            *("--oom-score-adj", "900", "--volume", f"{self.probe}:/probe:ro"),
            *(a for k, v in settings.items() for a in ("--env", f"{k}={v}")),
            sheets.N8N,
        )
        doors = (self._port(systems, 5678), self._port(systems, 8080))
        return f"http://{doors[0]}", database, f"http://{doors[1]}"

    def once(self, *args: str) -> tuple[int, str]:
        """Starts the image as it starts itself, until it ends."""
        done = subprocess.run(
            ("docker", "run", "--rm", "--label", self.name, "--network", "none")
            + ("--memory", "900m", "--volume", f"{self.probe}:/probe:ro", *args, sheets.N8N),
            capture_output=True,
            text=True,
            timeout=60,
        )
        return done.returncode, (done.stdout + done.stderr).strip()


def the_start(told: sheets.Told, stack: Stack) -> None:
    for file, words in {
        "gone.pem": "isn’t a file that can be read",
        "empty.pem": "holds no certificate",
        "broken.pem": "can’t be read",
        "server.pem": "one server’s certificate",
        "key.pem": "holds a private key",
    }.items():
        code, said = stack.once("--env", f"COMPANY_CERTIFICATES=/probe/{file}")
        told(f"n8n does not start with {file}", code == 1 and words in said, said)
    body = private_text(Authority().key).splitlines()[1]
    code, said = stack.once("--env", f"COMPANY_CERTIFICATES={body}")
    told(
        "a key pasted without its header never reaches n8n's log",
        code == 1 and body not in said,
        "",
    )
    code, said = stack.once("--env", "N8N_SSRF_ALLOWED_HOSTNAMES=platform-api,*.ncs.example")
    told("n8n does not start with a whole domain let through", code == 1, said)

    swapped = ("--volume", f"{stack.probe}/trusts.sh:/docker-entrypoint.sh:ro")
    company = (stack.probe / "company.pem").read_text()
    for how, given in {"a file": "/probe/company.pem", "its text": company}.items():
        _, said = stack.once(*swapped, "--env", f"COMPANY_CERTIFICATES={given}")
        trusts = json.loads(said.splitlines()[-1])
        told(
            f"given {how}, n8n trusts the company's and every public one",
            trusts == {"company": True, "public": True},
            trusts,
        )
    _, said = stack.once(*swapped, "--env", "COMPANY_CERTIFICATES=/probe/expired.pem")
    told(
        "with an expired one in the file n8n starts, and its log names it",
        "CN=Old company ended on" in said and '"public":true' in said,
        said,
    )
    _, said = stack.once(*swapped, "--env", "COMPANY_CERTIFICATES=")
    trusts = json.loads(said.splitlines()[-1])
    told(
        "with nothing set, n8n trusts the public ones alone",
        trusts == {"company": False, "public": True},
        trusts,
    )


def gitlab_step(name: str, key: str, operation: str) -> dict[str, Any]:
    asks = {"resource": "issue", "operation": operation, "owner": "ops", "repository": "infra"}
    more = {"issueNumber": 7} if operation == "get" else {"title": "Patch n8n", "body": "-"}
    more |= {} if operation == "get" else {"labels": [], "assignee_ids": []}
    made = sheets.node(name, "gitlab", 1, {"authentication": "accessToken", **asks, **more})
    return made | {"credentials": {"gitlabApi": {"id": key, "name": "GitLab"}}}


def jira_step(name: str, key: str) -> dict[str, Any]:
    asks = {"jiraVersion": "serverPat", "resource": "issue", "operation": "get"}
    made = sheets.node(name, "jira", 1, {**asks, "issueKey": "OPS-7"})
    return made | {"credentials": {"jiraSoftwareServerPatApi": {"id": key, "name": "Jira"}}}


async def prove(told: sheets.Told, stack: Stack) -> None:
    address, superuser, log_at = await asyncio.to_thread(stack.start)
    owner = N8nOwner("owner@example.test", f"Made-up-{secrets.token_hex(8)}1")
    first = N8nClient(address)
    await asyncio.to_thread(first.wait_healthy, 180)
    await asyncio.to_thread(first.ensure_owner, owner.email, owner.password)
    home = await asyncio.to_thread(first.platform_project)
    db = await sheets.platform_database(superuser)
    api = N8nApi(address, owner)
    proof = sheets.Proof(told, api, log_at, db, address)

    async def project() -> str:
        return home

    async def pin() -> str:
        return "2.42.6"

    async def resolves(host: str):
        return frozenset({ip_address("10.1.2.3" if host in HOSTS else "10.0.0.9")})

    people = People(db)
    await people.seed_dev(DEV_PEOPLE)
    addresses = PlatformAddresses(
        frozenset({"platform-api"}), resolve=resolves, private_hosts=frozenset(HOSTS)
    )
    outside = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    box = KeyBox(secrets.token_hex(16))
    keys = PlatformKeys(db, api, {}, box, project, outside=outside, addresses=addresses)
    systems = SystemKeys(db, keys, api, addresses, people, pin)
    admin = Principal(DEV_PEOPLE[0].id, DEV_PEOPLE[0].roles, DEV_PEOPLE[0].display)
    token = secrets.token_hex(12)
    told.secrets = [token]
    try:
        for host, fault in FAULTS.items():
            given = {"server": f"https://{host}", "accessToken": token}
            refused = await systems.save("gitlab", given, admin)
            words = getattr(refused, "words", "")
            told(
                f"the form refuses {fault}, and says why",
                ("has ended" if "expired" in fault else "the platform doesn’t trust") in words,
                refused,
            )
            made = {
                kind: await api.create_credential(f"by-hand-{n}", "By hand", kind, data, home)
                for n, (kind, data) in enumerate(
                    {
                        "gitlabApi": given,
                        "jiraSoftwareServerPatApi": {
                            "domain": f"https://{host}",
                            "personalAccessToken": token,
                        },
                    }.items()
                )
            }
            ran = await proof.by_hand(
                [
                    gitlab_step("Read GitLab", made["gitlabApi"].id, "get"),
                    jira_step("Read Jira", made["jiraSoftwareServerPatApi"].id),
                ]
            )
            for key in made.values():
                await api.delete_credential(key.id)
            seen = await proof.google_saw()
            told(
                f"n8n's blocks refuse it, and {host} is sent nothing",
                seen == [] and "worked" not in (ran["Read GitLab"], ran["Read Jira"]),
                ran,
            )

        given = {"server": f"https://{GITLAB}", "accessToken": token}
        saved = await systems.save("gitlab", given, admin)
        told(
            "the company's GitLab saves, and its connection test passes",
            isinstance(saved, Saved) and saved.tested == "passed",
            {"saved": saved, "asked": await proof.google_saw()},
        )
        async with db.connection("orchestration") as conn:
            found = await conn.execute("SELECT id FROM orchestration.system_keys")
            row = await found.fetchone()
        assert row is not None
        pat = {"domain": f"https://{JIRA}", "personalAccessToken": token}
        key = await api.create_credential(
            "jira-dc", "By hand", "jiraSoftwareServerPatApi", pat, home
        )
        told("n8n's own test of a Jira Data Center key passes", *await api.test_credential(key.id))
        await proof.google_saw()
        ran = await proof.by_hand(
            [
                gitlab_step("Read GitLab", row["id"], "get"),
                gitlab_step("Write GitLab", row["id"], "create"),
                jira_step("Read Jira", key.id),
            ]
        )
        told(
            "n8n's GitLab and Jira blocks read and write through the company's certificate",
            len(ran) == 4 and set(ran.values()) == {"worked"},
            {"steps": ran, "asked": await proof.google_saw()},
        )
    finally:
        await outside.aclose()
        await api.close()
        await db.close()
        first.close()


def main() -> int:
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    told = sheets.Told()
    with tempfile.TemporaryDirectory(prefix="company-certificates-") as held:
        stack = Stack(Path(held).resolve())
        stack.certificates()
        stack.probe.chmod(0o755)
        try:
            the_start(told, stack)
            asyncio.run(prove(told, stack))
        finally:
            stack.remove()
    return 0 if told.all_hold() else 1


if __name__ == "__main__":
    sys.exit(main())
