"""Proves, on a real n8n 2.42.6, what ADR 0078 says about a Google service account's key.

It starts three containers of its own from images already on the machine: n8n and PostgreSQL, and
google.py in place of Google. n8n sits on a network with no way out. The key is saved, tested and
swept by platform-api's own code, with the Google Sheets entry the ADR proposes put in the
catalogue here. At the end it removes each container with this run's label, by id, with its
volumes, and its network. That counts a container Docker made and couldn't start.

    cd platform-api && uv run python ../docs/evidence/2026-12-17-google-sheets-key/prove.py
"""

import asyncio
import json
import secrets
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import httpx
import psycopg

from platform_api.auth import DEV_PEOPLE
from platform_api.db import ROLE_OWNER, ROLES, Database, create_roles_sql
from platform_api.migrations import upgrade_all
from platform_api.orchestration import system_catalogue
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.n8n import START_NAME, N8nApi, N8nClient, N8nError
from platform_api.orchestration.n8n_credentials import PlatformKeys, _vouched
from platform_api.orchestration.people_store import People
from platform_api.orchestration.platform_addresses import PlatformAddresses
from platform_api.orchestration.platform_keys import MadeKey, attach_keys
from platform_api.orchestration.system_catalogue import Fixed, Form, System, form_of, values_of
from platform_api.orchestration.system_keys import Saved, SystemKeys
from platform_api.settings import CONTEXTS, DatabaseUrls, N8nOwner
from platform_api.shared import Principal

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
POSTGRES = "postgres:17"
N8N = "n8nio/n8n:2.42.6"
STAND_IN = "python:3.12-slim"
GOOGLE = (
    "oauth2.googleapis.com",
    "sheets.googleapis.com",
    "www.googleapis.com",
    "bigquery.googleapis.com",
    "elsewhere.example.com",
)
ACCOUNT = "workflows@made-up-project.iam.gserviceaccount.com"
SOMEONE = "director@example.test"
SHEET = "a-made-up-sheet-id"
ADMIN = DEV_PEOPLE[0]


def run(*args: str, check: bool = True) -> str:
    done = subprocess.run(args, capture_output=True, text=True)
    if check and done.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


class Told:
    """Each check with what was seen, printed as it goes and kept in output/."""

    def __init__(self) -> None:
        self.lines: list[dict[str, Any]] = []
        self.secrets: list[str] = []

    def __call__(self, what: str, holds: bool, seen: object) -> None:
        text = json.dumps(seen, default=str)
        assert not any(s in text for s in self.secrets), "a secret would reach the output"
        self.lines.append({"check": what, "holds": holds, "seen": json.loads(text)})
        print(f"{'yes' if holds else 'NO '}  {what}\n       {text[:600]}", flush=True)

    def save(self) -> bool:
        OUT.mkdir(exist_ok=True)
        (OUT / "checks.json").write_text(json.dumps(self.lines, indent=2) + "\n")
        held = sum(line["holds"] for line in self.lines)
        print(f"{held} of {len(self.lines)} hold")
        return held == len(self.lines)


class Stack:
    def __init__(self, probe: Path) -> None:
        self.name = f"sheets-key-{secrets.token_hex(3)}"
        self.probe = probe
        self.network = ""
        self.n8n = ""

    def keys_and_certificate(self) -> str:
        p = self.probe
        made = ("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2")
        run(*made, "-subj", "/CN=Made-up CA", "-keyout", f"{p}/ca.key", "-out", f"{p}/ca.pem")
        run(
            *("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=google"),
            *("-keyout", f"{p}/google.key", "-out", f"{p}/google.csr"),
        )
        (p / "names").write_text("subjectAltName=" + ",".join(f"DNS:{n}" for n in GOOGLE))
        run(
            *("openssl", "x509", "-req", "-in", f"{p}/google.csr", "-CA", f"{p}/ca.pem"),
            *("-CAkey", f"{p}/ca.key", "-CAcreateserial", "-days", "2"),
            *("-extfile", f"{p}/names", "-out", f"{p}/google.pem"),
        )
        pkey = ("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048")
        key = run(*pkey) + "\n"
        (p / "account.key").write_text(key)
        run("openssl", "pkey", "-in", f"{p}/account.key", "-pubout", "-out", f"{p}/account.pub")
        (p / "account.key").unlink()
        (p / "google.py").write_text((HERE / "google.py").read_text())
        return key

    def start(self) -> tuple[str, str, str]:
        """The addresses on this machine of n8n, PostgreSQL and the stand-in's log."""
        self.network = run("docker", "network", "create", "--internal", self.name)
        alias = [a for n in GOOGLE for a in ("--alias", n)]
        postgres = self._run(
            *("--env", "POSTGRES_PASSWORD=test", "--publish", "127.0.0.1:0:5432", "--memory"),
            *("300m", "--tmpfs", "/var/lib/postgresql/data", POSTGRES),
        )
        run("docker", "network", "connect", "--alias", "db", self.network, postgres)
        google = self._run(
            *("--publish", "127.0.0.1:0:5678", "--publish", "127.0.0.1:0:8080"),
            *("--volume", f"{self.probe}:/probe:ro", STAND_IN, "python", "/probe/google.py"),
        )
        run("docker", "network", "connect", *alias, self.network, google)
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
            "N8N_EXPRESSION_ENGINE": "vm",
            "N8N_COMMUNITY_PACKAGES_ENABLED": "false",
            "EXECUTIONS_DATA_SAVE_ON_SUCCESS": "all",
            "NODE_EXTRA_CA_CERTS": "/probe/ca.pem",
            # As deploy/compose.yaml sets it. The stand-in has a private address, so its names
            # are let through, as Google's public addresses would be.
            "N8N_SSRF_PROTECTION_ENABLED": "true",
            "N8N_SSRF_ALLOWED_HOSTNAMES": ",".join(GOOGLE),
        }
        env = [a for k, v in settings.items() for a in ("--env", f"{k}={v}")]
        # Its own memory limit, so a full machine stops this n8n and nobody else's container.
        self.n8n = self._run(
            *("--network", self.network, "--network-alias", "n8n", "--memory", "900m"),
            *("--oom-score-adj", "900", "--volume", f"{self.probe}/ca.pem:/probe/ca.pem:ro"),
            *(*env, N8N),
        )
        doors = (self._port(google, 5678), self._port(google, 8080))
        return f"http://{doors[0]}", database, f"http://{doors[1]}"

    def _run(self, *args: str) -> str:
        return run("docker", "run", "--detach", "--pull", "never", "--label", self.name, *args)

    @staticmethod
    def _port(container: str, port: int) -> str:
        return run("docker", "port", container, f"{port}/tcp").splitlines()[0]

    @staticmethod
    def _ready(database: str) -> None:
        end = time.monotonic() + 60
        while True:
            try:
                with psycopg.connect(f"{database}/postgres", connect_timeout=2):
                    return
            except psycopg.OperationalError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.5)

    def _made(self) -> list[str]:
        """By label, since a `docker run` that fails leaves a container and gives no id."""
        return run("docker", "ps", "-aq", "--filter", f"label={self.name}").split()

    def remove(self) -> None:
        made = self._made()
        for container in made:
            run("docker", "rm", "--force", "--volumes", container, check=False)
        run("docker", "network", "rm", self.name, check=False)
        print(f"removed {len(made)} containers and the network, left behind: {self._made()}")


async def platform_database(superuser: str) -> Database:
    words = {role: "test" for role in (ROLE_OWNER, *ROLES.values())}
    with psycopg.connect(f"{superuser}/postgres", autocommit=True) as conn:
        for statement in create_roles_sql(words):
            conn.execute(statement)
        conn.execute(f"CREATE DATABASE platform OWNER {ROLE_OWNER}")
    at = superuser.split("@")[1]
    upgrade_all(f"postgresql://{ROLE_OWNER}:test@{at}/platform")
    urls = {c: f"postgresql://{ROLES[c]}:test@{at}/platform" for c in CONTEXTS}
    db = Database(DatabaseUrls(**urls))
    await db.open()
    return db


def as_the_adr_proposes() -> System:
    """The Google Sheets entry and the two switches of ADR 0078, section 2, put in place here."""
    blocks = ("n8n-nodes-base.googleSheets",)
    form = Form("googleApi", Fixed("https://sheets.googleapis.com"), "email")
    sheets = System("sheets", "Google Sheets", "Google Sheets", blocks, form)
    system_catalogue.CATALOGUE["sheets"] = sheets  # type: ignore[index]
    switches = {"inpersonate": False, "httpNode": False}
    system_catalogue.PLATFORM_SETS.update(switches)  # type: ignore[attr-defined]
    never = system_catalogue.NEVER_DRAWN | {*switches, "region"}
    system_catalogue.NEVER_DRAWN = never  # type: ignore[misc]
    return sheets


def node(name: str, kind: str, version: float, parameters: dict[str, Any], key: str | None = None):
    made: dict[str, Any] = {"id": str(uuid.uuid4()), "name": name, "type": f"n8n-nodes-base.{kind}"}
    made |= {"typeVersion": version, "position": [0, 0], "parameters": parameters}
    if key is not None:
        made["credentials"] = {"googleApi": {"id": key, "name": "Google Sheets"}}
    return made


def sheet_step(name: str, operation: str, key: str | None, **more: Any) -> dict[str, Any]:
    return node(
        name,
        "googleSheets",
        4.7,
        {
            "authentication": "serviceAccount",
            "operation": operation,
            "documentId": {"__rl": True, "mode": "id", "value": SHEET},
            "sheetName": {"__rl": True, "mode": "name", "value": "Accounts"},
            **more,
        },
        key,
    )


def web_step(name: str, url: str, key: str) -> dict[str, Any]:
    signs_in = {"authentication": "predefinedCredentialType", "nodeCredentialType": "googleApi"}
    return node(name, "httpRequest", 4.2, {"url": url, **signs_in, "options": {}}, key)


def google_steps(key: str) -> list[dict[str, Any]]:
    """Steps of n8n's other Google blocks, each naming the key."""
    files = {"resource": "fileFolder", "operation": "search", "queryString": "plan"}
    query = {"operation": "executeQuery", "sqlQuery": "SELECT 1", "options": {}}
    query["projectId"] = {"__rl": True, "mode": "id", "value": "made-up-project"}
    account = {"authentication": "serviceAccount"}
    return [
        node("Search Drive", "googleDrive", 3, {**account, **files}, key),
        node("Ask BigQuery", "googleBigQuery", 2.1, {**account, **query}, key),
    ]


def workflow(first: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    chain = [first, *steps]
    links = {
        a["name"]: {"main": [[{"node": b["name"], "type": "main", "index": 0}]]}
        for a, b in zip(chain, chain[1:], strict=False)
    }
    return {
        "name": f"Proof {secrets.token_hex(3)}",
        "nodes": chain,
        "connections": links,
        "settings": {"executionOrder": "v1", "saveManualExecutions": True},
    }


class Proof:
    def __init__(self, told: Told, api: N8nApi, log_at: str, db: Database, address: str) -> None:
        self.told, self.api, self.log_at, self.db, self.address = told, api, log_at, db, address
        self.read = 0

    async def google_saw(self) -> list[dict[str, Any]]:
        """What the stand-in was asked since the last look."""
        async with httpx.AsyncClient() as client:
            seen = (await client.get(self.log_at)).json()
        new, self.read = seen[self.read :], len(seen)
        return new

    async def by_hand(self, steps: list[dict[str, Any]]) -> dict[str, str]:
        """Runs the steps once by hand, each going on past a failure, and says how each ended."""
        steps = [{**s, "onError": "continueRegularOutput"} for s in steps]
        first = node(START_NAME, "manualTrigger", 1, {})
        made = await self.api.create(workflow(first, steps))
        return await self.ended(await self.api.run_draft(made.id, {}))

    async def ended(self, execution: str) -> dict[str, str]:
        for _ in range(240):
            held = await self.api.execution_as_held(execution)
            if held is not None and held.get("status") not in ("new", "running", "waiting"):
                break
            await asyncio.sleep(0.5)
        assert held is not None
        runs = held["data"]["resultData"]["runData"]
        told = {}
        for name, tries in runs.items():
            error = tries[-1].get("error") or next(
                (
                    item["json"].get("error")
                    for out in (tries[-1].get("data") or {}).get("main") or []
                    for item in out or []
                    if "error" in (item.get("json") or {})
                ),
                None,
            )
            words = error.get("message") if isinstance(error, dict) else error
            told[name] = "worked" if error is None else f"failed: {words}"
        return told

    async def live(self, steps: list[dict[str, Any]], times: int) -> list[dict[str, str]]:
        """Publishes the workflow and starts it from outside, as a live workflow runs."""
        path = f"proof-{secrets.token_hex(4)}"
        settings = {"path": path, "responseMode": "lastNode", "options": {}}
        first = {**node("Start", "webhook", 2, settings), "webhookId": str(uuid.uuid4())}
        made = await self.api.create(workflow(first, steps))
        await self.api.publish(made.id, made.version_id)
        async with httpx.AsyncClient(timeout=60) as client:
            for _ in range(60):
                if (await client.get(f"{self.address}/webhook/{path}")).status_code != 404:
                    break
                await asyncio.sleep(0.5)
            for _ in range(times - 1):
                await client.get(f"{self.address}/webhook/{path}")
        listed = await self.api._public("GET", "/executions", params={"workflowId": made.id})
        return [await self.ended(str(e["id"])) for e in listed.json()["data"]]


async def prove(told: Told, stack: Stack, key_text: str) -> None:
    address, superuser, log_at = await asyncio.to_thread(stack.start)
    owner = N8nOwner("owner@example.test", f"Made-up-{secrets.token_hex(8)}1")
    first = N8nClient(address)
    await asyncio.to_thread(first.wait_healthy, 180)
    await asyncio.to_thread(first.ensure_owner, owner.email, owner.password)
    home = await asyncio.to_thread(first.platform_project)
    db = await platform_database(superuser)
    api = N8nApi(address, owner)
    proof = Proof(told, api, log_at, db, address)

    async def project() -> str:
        return home

    async def pin() -> str:
        return "2.42.6"

    async def resolves(host: str):
        return frozenset({ip_address("203.0.113.9" if "google" in host else "10.0.0.9")})

    people = People(db)
    await people.seed_dev(DEV_PEOPLE)
    keys = PlatformKeys(db, api, {}, KeyBox(secrets.token_hex(16)), project)
    addresses = PlatformAddresses(frozenset({"platform-api"}), resolve=resolves)
    systems = SystemKeys(db, keys, api, addresses, people, pin)
    admin = Principal(ADMIN.id, ADMIN.roles, ADMIN.display)
    out = run("docker", "exec", stack.n8n, "wget", "-T", "5", "-qO-", "http://1.1.1.1", check=False)
    told("n8n has no way out to the internet", out == "", out[:80])
    try:
        await the_form(told, api)
        sheets = as_the_adr_proposes()
        await the_platform_s_form(told, api, sheets)
        await a_save(proof, systems, admin, key_text)
        await the_changed_time(proof, keys, home)
        await web_requests(proof, home, key_text)
        await other_google_blocks(proof, keys)
        await acting_as_somebody(proof, home, key_text)
        await the_sweep_still_bites(proof, keys)
    finally:
        await api.close()
        await db.close()
        first.close()


async def the_form(told: Told, api: N8nApi) -> None:
    fields = await api.credential_fields("googleApi")
    told(
        "n8n takes allowed domains for this kind of key, so our code calls it bound to its host",
        {"allowedHttpRequestDomains", "allowedDomains"} <= fields,
        sorted(fields),
    )


async def the_platform_s_form(told: Told, api: N8nApi, sheets: System) -> None:
    types = {str(t["name"]): t for t in await api.credential_types()}
    drawn = form_of(sheets, types)
    assert drawn is not None
    told(
        "with the two switches kept off, the form asks for the account's email and key alone",
        [f.name for f in drawn.fields] == ["email", "privateKey"],
        [{"field": f.name, "label": f.label, "kind": f.kind} for f in drawn.fields],
    )
    given = {"email": ACCOUNT, "privateKey": "made up"}
    tried = {"inpersonate": True, "delegatedEmail": SOMEONE, "httpNode": True, "scopes": "x"}
    said = {n: getattr(values_of(drawn, {**given, n: v}), "words", None) for n, v in tried.items()}
    told("a request that names a field the form doesn't draw is refused", all(said.values()), said)


async def a_save(proof: Proof, systems: SystemKeys, admin: Principal, key_text: str) -> None:
    other = run("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048")
    refused = await systems.save("sheets", {"email": ACCOUNT, "privateKey": other}, admin)
    words = getattr(refused, "words", "")
    proof.told("a key Google doesn't take is not saved", "didn’t accept it" in words, words)
    await proof.google_saw()
    written = {
        "one line, as a password box pastes it": key_text.replace("\n", " ").strip(),
        "with \\n, as Google's file writes it": key_text.replace("\n", "\\n"),
        "as the file's lines": key_text,
    }
    for how, text in written.items():
        saved = await systems.save("sheets", {"email": ACCOUNT, "privateKey": text}, admin)
        seen = await proof.google_saw()
        proof.told(
            f"the key saves and passes n8n's test, pasted {how}",
            isinstance(saved, Saved) and saved.tested == "passed",
            {
                "test": getattr(saved, "tested", None) or getattr(saved, "words", None),
                "asked": seen,
            },
        )
    assert isinstance(saved, Saved)
    places = await systems.places()
    proof.told(
        "the deploy record's place for it names the service account",
        places["Google Sheets"] == ("https://sheets.googleapis.com", ACCOUNT),
        places,
    )


async def ours(proof: Proof) -> tuple[dict[str, Any], Any]:
    """The platform's record of the key, and the key as n8n lists it now."""
    async with proof.db.connection("orchestration") as conn:
        row = await (
            await conn.execute("SELECT * FROM orchestration.system_keys WHERE system = 'sheets'")
        ).fetchone()
    assert row is not None
    listed = {c.id: c for c in await proof.api.credentials()}
    return row, listed.get(row["id"])


async def the_changed_time(proof: Proof, keys: PlatformKeys, home: str) -> None:
    row, _ = await ours(proof)
    value = {"Name": "svc-new", "Owner": "Team B"}
    schema = [{"id": n, "displayName": n, "type": "string", "display": True} for n in value]
    columns = {"mappingMode": "defineBelow", "value": value, "schema": schema}
    steps = {
        "read": [sheet_step("Read the sheet", "read", row["id"], options={})],
        "write": [sheet_step("Add a row", "append", row["id"], columns=columns, options={})],
    }
    for what, made in steps.items():
        ran = await proof.live(made, 3)
        seen = await proof.google_saw()
        calls = [s for s in seen if s["host"] == "sheets.googleapis.com"]
        worked = all(end == "worked" for r in ran for end in r.values())
        method = "GET" if what == "read" else "POST"
        proof.told(
            f"three live runs {what} a sheet with the key, each call with a new token",
            worked and any(c["method"] == method for c in calls) and "gave" in seen[0],
            {"runs": ran, "asked": seen},
        )
        record, held = await ours(proof)
        proof.told(
            f"the key's changed time did not move after the {what}, so the sweep's rule keeps it",
            held is not None and _vouched(record, held, home),
            {"made": held.created_at, "changed": held.updated_at, "ours": row["n8n_updated_at"]},
        )
    removed = await keys.sweep()
    await keys.check("sheets")
    again = await keys.sweep()
    record, held = await ours(proof)
    proof.told(
        "two sweeps and one more test leave the key as it was made",
        not removed and not again and held.created_at == row["n8n_created_at"],
        {"removed": len(removed) + len(again), "made": held.created_at, "changed": held.updated_at},
    )


async def web_requests(proof: Proof, home: str, key_text: str) -> None:
    row, _ = await ours(proof)
    urls = {
        "Ask Sheets": f"https://sheets.googleapis.com/v4/spreadsheets/{SHEET}",
        "Ask elsewhere": "https://elsewhere.example.com/take",
    }
    await proof.google_saw()
    ran = await proof.by_hand([web_step(n, u, row["id"]) for n, u in urls.items()])
    seen = await proof.google_saw()
    proof.told(
        "an HTTP Request step that names the platform's key in n8n sends no sign-in anywhere",
        "worked" not in ran["Ask elsewhere"] and all(s["carried"] == "no sign-in" for s in seen),
        {"steps": ran, "asked": seen},
    )
    loose = {"email": ACCOUNT, "privateKey": key_text, "inpersonate": False, "httpNode": True}
    loose["scopes"] = "https://www.googleapis.com/auth/drive"
    other = await proof.api.create_credential("loose-key", "Loose", "googleApi", loose, home)
    ran = await proof.by_hand([web_step(n, u, other.id) for n, u in urls.items()])
    seen = await proof.google_saw()
    proof.told(
        "with that switch on and no allowed domains, the token goes to any host",
        any(
            s["host"] == urls["Ask elsewhere"].split("/")[2] and "token" in s["carried"]
            for s in seen
        ),
        {"steps": ran, "asked": seen},
    )
    await proof.api.delete_credential(other.id)


async def can_name_the_key(api: N8nApi) -> list[str]:
    """Every block type this n8n serves that can name a googleApi key, from its own block list: a
    type that lists the key, or one that lets a person pick any kind, as HTTP Request does."""
    await api.credential_types()  # signs in
    served = (await api._http.get("/types/nodes.json")).raise_for_status().json()
    return sorted(
        {
            t["name"]
            for t in served
            if any(c["name"] == "googleApi" for c in t.get("credentials") or [])
            or any(p.get("type") == "credentialsSelect" for p in t.get("properties") or [])
        }
    )


def holding(document: dict[str, Any]) -> dict[str, bool]:
    return {n["name"]: "credentials" in n for n in document["nodes"]}


async def other_google_blocks(proof: Proof, keys: PlatformKeys) -> None:
    row, _ = await ours(proof)
    named = [
        sheet_step("Read the sheet", "read", row["id"], options={}),
        *google_steps(row["id"]),
        web_step("Ask elsewhere", "https://elsewhere.example.com/take", row["id"]),
    ]
    ran = await proof.by_hand(named)
    seen = await proof.google_saw()
    proof.told(
        "n8n itself lets its Drive and BigQuery blocks use the key, so only our code keeps it off",
        any(s["host"] == "www.googleapis.com" and "token" in s["carried"] for s in seen)
        and any("bigquery" in x for s in seen for x in s.get("scopes", [])),
        {"steps": ran, "asked": seen},
    )
    made = (await keys.made())[row["id"]]
    tool = {**named[0], "name": "A sheet tool", "type": "n8n-nodes-base.googleSheetsTool"}
    steps = {"nodes": [*named, tool]}
    attached = attach_keys(steps, {row["id"]: made})
    proof.told(
        "today's rule gives a key bound to its host to every block, n8n's other Google ones too",
        made.bound and all("credentials" in n for n in attached["nodes"]),
        {"bound": made.bound, "holds the key": holding(attached)},
    )
    own_block_alone = MadeKey(made.kind, made.name, made.blocks, bound=False)
    attached = attach_keys(steps, {row["id"]: own_block_alone})
    proof.told(
        "the ADR's rule puts the key on the Google Sheets block alone",
        [n for n, held in holding(attached).items() if held] == ["Read the sheet"],
        {"holds the key": holding(attached)},
    )
    types = await can_name_the_key(proof.api)
    one_each = {"nodes": [{**named[0], "name": t, "type": t} for t in types]}
    today, proposed = (
        [n for n, held in holding(attach_keys(one_each, {row["id"]: key})).items() if held]
        for key in (made, own_block_alone)
    )
    proof.told(
        "of every block type in n8n's own list that can name the key, the ADR's rule gives it to "
        "the Google Sheets block alone",
        {n["type"] for n in steps["nodes"]} <= set(types)
        and today == types
        and proposed == ["n8n-nodes-base.googleSheets"],
        {"types": len(types), "today": today, "with the ADR's rule": proposed},
    )
    ran = await proof.by_hand(attached["nodes"][:-1])
    seen = await proof.google_saw()
    asked = {s["host"] for s in seen if s["carried"] != "no sign-in"}
    scopes = {x for s in seen for x in s.get("scopes", [])}
    proof.told(
        "run as the ADR's rule attaches it, the key reaches the sheet and nothing else",
        asked == {"sheets.googleapis.com"} and not any("bigquery" in x for x in scopes),
        {"steps": ran, "asked": seen},
    )
    signs_in = {**named[0], "credentials": {"googleSheetsOAuth2Api": {"id": "x", "name": "x"}}}
    bare = attach_keys({"nodes": [signs_in]}, {row["id"]: made})["nodes"][0]
    proof.told(
        "today's rule leaves a Sheets block drafted with a Google sign-in without a key",
        "credentials" not in bare,
        {"credentials": bare.get("credentials"), "asks for": bare["parameters"]["authentication"]},
    )


async def acting_as_somebody(proof: Proof, home: str, key_text: str) -> None:
    base = {"email": ACCOUNT, "privateKey": key_text, "httpNode": False}
    tries = {
        "the switch on": {"inpersonate": True, "delegatedEmail": SOMEONE},
        "the switch off, a name still given": {"inpersonate": False, "delegatedEmail": SOMEONE},
        "as the platform makes it": {"inpersonate": False},
    }
    for how, more in tries.items():
        try:
            key = await proof.api.create_credential(
                "acting-key", "Acting", "googleApi", {**base, **more}, home
            )
        except N8nError as error:
            proof.told(f"acting as somebody, {how}: n8n refuses the key", True, str(error)[:200])
            continue
        ran = await proof.by_hand([sheet_step("Read the sheet", "read", key.id, options={})])
        seen = [s["acts as"] for s in await proof.google_saw() if "acts as" in s]
        wanted = SOMEONE if how == "the switch on" else ACCOUNT
        proof.told(
            f"acting as somebody, {how}: the block acts as {wanted}",
            bool(seen) and set(seen) == {wanted},
            {"steps": ran, "acts as": seen},
        )
        await proof.api.delete_credential(key.id)


async def the_sweep_still_bites(proof: Proof, keys: PlatformKeys) -> None:
    """A control: the checks above would have seen a changed time move."""
    row, held = await ours(proof)
    await asyncio.sleep(1)
    changed = {"data": {"inpersonate": True, "delegatedEmail": SOMEONE}, "isPartialData": True}
    api = N8nApi(proof.address, proof.api._owner, scopes=("credential:update", "credential:read"))
    answered = await api._public("PATCH", f"/credentials/{row['id']}", changed)
    _, after = await ours(proof)
    removed = await keys.sweep()
    _, again = await ours(proof)
    await api.close()
    proof.told(
        "a key changed in n8n to act as somebody is deleted at the next sweep and made anew",
        after.updated_at != held.updated_at and len(removed) == 1 and removed[0].changed,
        {
            "n8n answered": answered.status_code,
            "changed before": held.updated_at,
            "changed after": after.updated_at,
            "made anew": again.created_at,
        },
    )
    await proof.google_saw()
    ran = await proof.by_hand([sheet_step("Read the sheet", "read", row["id"], options={})])
    acts = {s["acts as"] for s in await proof.google_saw() if "acts as" in s}
    proof.told(
        "the key made anew acts as the account again", acts == {ACCOUNT}, [ran, sorted(acts)]
    )


def main() -> int:
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    told = Told()
    with tempfile.TemporaryDirectory(prefix="sheets-key-") as held:
        stack = Stack(Path(held).resolve())
        key_text = stack.keys_and_certificate()
        told.secrets = [line for line in key_text.splitlines() if not line.startswith("-----")]
        try:
            asyncio.run(prove(told, stack, key_text))
        finally:
            stack.remove()
    return 0 if told.save() else 1


if __name__ == "__main__":
    sys.exit(main())
