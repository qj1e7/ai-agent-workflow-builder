"""n8n 2.42.6's answers to the calls the platform makes while it runs, as spike P7 recorded them
(docs/evidence/prototypes/p7-n8n-engine-facts), kept in memory."""

import asyncio
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

OWNER_EMAIL = "owner@example.com"
OWNER_PASSWORD = "Aa1-owner-password"
OWNER_ID = "ef530bdb-d627-4255-ad0a-b678b6c7c5bb"
OWNER_PROJECT = "proj-owner"
"""The owner's own project, where the public API makes a workflow or a key unless told otherwise."""
ACTIVATED = {"status": "published", "triggers": "activated"}
NAME_TAKEN = {"code": 0, "message": "There is already an entry with this name"}
"""n8n 2.42.6's HTTP 500 for a second API key with a label its user already holds."""

type Hook = Callable[[str], None]
type RunHook = Callable[[str, dict[str, Any] | None, str | None], None]
"""A new execution's id, with the item a run of the draft starts from, or what it retries."""


def _new_version() -> str:
    return str(uuid.uuid4())


@dataclass
class FakeN8n:
    workflows: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    executions: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    timeline: dict[str, list[dict[str, Any]]] = field(
        default_factory=dict[str, list[dict[str, Any]]]
    )
    publishing: list[str] = field(default_factory=list[str])
    """publication-status answers still to give, in_progress first, before published. One read
    "published with a trigger pending" says published while a trigger has not moved yet."""
    projects: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    keys: list[str] = field(default_factory=list[str])
    listed_keys: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    """The API keys n8n lists, each with its label, owner and when it was made."""
    key_requests: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    """Each API key asked for, the ones n8n refused included."""
    key_ids: dict[str, str] = field(default_factory=dict[str, str])
    """Each API key n8n made, by its id: a deleted key stops working."""
    key_clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    """When n8n says it made an API key."""
    name_clashes: int = 0
    """How many of the next API keys n8n refuses as a name taken, whatever their label."""
    interleaves: bool = False
    """Each call lets other tasks run first, as a network would, so two at once interleave."""
    logins: int = 0
    session_ends: bool = False
    """The owner's session runs out before the next /rest call."""
    minted: int = 0
    deleted_keys: int = 0
    calls: list[str] = field(default_factory=list[str])
    sent: list[str] = field(default_factory=list[str])
    """Each request's whole address and body, so a test can look for what n8n must never get."""
    after_put: Hook | None = None
    after_checksum_read: Hook | None = None
    keeps: Callable[[dict[str, Any]], dict[str, Any]] = lambda document: document
    """What n8n keeps of a document it is sent. Unchanged unless a test says otherwise."""
    draft_runs: list[tuple[str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, dict[str, Any]]]
    )
    """Each run of a draft by hand: the workflow, and the body n8n was sent."""
    retries: list[str] = field(default_factory=list[str])
    stops: list[str] = field(default_factory=list[str])
    """Each execution n8n was asked to stop."""
    deletes: list[str] = field(default_factory=list[str])
    """Each execution n8n was asked to delete."""
    delete_answers: list[int] = field(default_factory=list[int])
    refuse_deletes: set[str] = field(default_factory=set[str])
    lose_draft_answers: int = 0
    """How many draft runs next n8n runs whose answer never reaches our API."""
    execution_list_answers: list[int] = field(default_factory=list[int])
    """How n8n answers the next lists of executions, in turn. One it refuses lists nothing."""
    """Executions whose delete n8n always refuses, with a 500."""
    """How n8n answers the next deletes, in turn. One it refuses deletes nothing."""
    retry_answer: str = "stops"
    """How n8n answers a retry: "stops" once the retry stopped, "slow" never in time, "slow
    refusal" never in time and with no retry made, or with "succeeded" when the execution needs
    no retry."""
    scopes: dict[str, set[str]] = field(default_factory=dict[str, set[str]])
    """Each key n8n made and its scopes. A key a test seeds holds every scope."""
    data_reads: list[str] = field(default_factory=list[str])
    """Each execution read with its data, which n8n sends in full."""
    on_run: RunHook | None = None
    next_execution: int = 300
    history: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=dict[str, dict[str, dict[str, Any]]]
    )
    """Each workflow's versions n8n still holds, by version id. A test prunes one as n8n does
    after a day (P7 Q7)."""
    archived: set[str] = field(default_factory=set[str])
    made: int = 0
    """How many workflows n8n has made: it never gives a deleted workflow's id to another."""
    users: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    """Each member account by n8n's id for it: its email and whether its invite is unused."""
    deleted_users: list[tuple[str, str | None]] = field(
        default_factory=list[tuple[str, str | None]]
    )
    """Each account deleted, with the project its own space moved to."""
    invite_link: str | None = None
    """The password link n8n answers for an invite. Unset, each invite gets its own."""
    transfer_keeps: Callable[[dict[str, Any]], dict[str, Any]] = lambda settings: settings
    """What a transfer leaves of the workflow's settings. Unchanged, as E6 saw live."""
    transfer_answers: list[int] = field(default_factory=list[int])
    """How n8n answers the next transfers, in turn. A transfer it refuses moves nothing."""
    transfers_lost: int = 0
    """How many of the next transfers move the workflow but lose their answer."""
    unpublish_answers: list[int] = field(default_factory=list[int])
    """How n8n answers the next unpublishes, in turn. One it refuses leaves the workflow live."""
    stop_answers: list[int] = field(default_factory=list[int])
    """How n8n answers the next stops, in turn. One it refuses stops nothing."""
    list_page: int | None = None
    """How many workflows one page of a project's list holds. All of them unless a test says."""
    list_answers: list[int] = field(default_factory=list[int])
    """How n8n answers the next lists of a project's workflows, in turn, before it lists."""
    user_delete_answers: list[int] = field(default_factory=list[int])
    """How n8n answers the next deletes of an account, in turn. One it refuses deletes nothing."""
    credentials: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    """Each key in n8n's credential store by its id: its name, type, data and owning project."""
    credential_tests: dict[str, tuple[str, str]] = field(default_factory=dict[str, tuple[str, str]])
    """How n8n's connection test of a key answers, by its id. OK unless a test says."""
    test_answer: Callable[[dict[str, Any]], tuple[str, str] | int] | None = None
    """How n8n's connection test answers a key by what it holds, as for a key under test whose id
    the platform picks at random: a status and words, or an HTTP status for a test n8n failed."""
    credential_types: list[dict[str, Any]] = field(default_factory=lambda: _credential_types())
    """n8n 2.42.6's own description of the drawable System key types, from spike DG-S1."""
    ticks: int = 0
    """n8n's clock for when it made or last changed a key, a second a change."""

    def _now(self) -> str:
        self.ticks += 1
        return f"2026-11-15T08:{self.ticks // 60:02d}:{self.ticks % 60:02d}.000Z"

    def add_credential(
        self, project_id: str, kind: str = "slackApi", credential_id: str | None = None
    ) -> str:
        """Someone adds a key in n8n's editor, in their own space or the owner's."""
        key = credential_id or f"cred{len(self.credentials) + 1}"
        at = self._now()
        self.credentials[key] = {
            "id": key,
            "name": f"{kind} of {project_id}",
            "type": kind,
            "data": {"accessToken": "someone's own"},
            "createdAt": at,
            "updatedAt": at,
            "projectId": project_id,
        }
        return key

    def edit_credential(self, credential_id: str, **data: str) -> None:
        """Its holder edits a key in n8n's editor, as to send it somewhere else."""
        self.credentials[credential_id]["data"].update(data)
        self.credentials[credential_id]["updatedAt"] = self._now()

    def _credential_out(self, credential: dict[str, Any]) -> dict[str, Any]:
        shared = [
            {
                "id": credential["projectId"],
                "name": credential["projectId"],
                "role": "credential:owner",
                "createdAt": credential["createdAt"],
                "updatedAt": credential["createdAt"],
            }
        ]
        kept = ("id", "name", "type", "createdAt", "updatedAt")
        return {**{k: credential[k] for k in kept}, "shared": shared}

    def client(self) -> httpx.AsyncClient:
        async def after_others(request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0)
            return self.handle(request)

        handler = after_others if self.interleaves else self.handle
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://n8n")

    def edit(self, workflow_id: str) -> None:
        """Someone saves the draft in n8n's editor."""
        workflow = self.workflows[workflow_id]
        workflow["versionId"] = _new_version()
        workflow["checksum"] = _new_version()
        workflow["nodes"][0]["notes"] = "changed in the editor"
        self._remember(workflow_id)

    def publish_as(
        self, workflow_id: str, user_id: str, change: Callable[[dict[str, Any]], None]
    ) -> str:
        """A member changes the draft in n8n's editor, saves it and publishes it, as P7 Q4 did:
        the timeline names them by their n8n user id."""
        workflow = self.workflows[workflow_id]
        change(workflow)
        workflow["versionId"] = _new_version()
        workflow["checksum"] = _new_version()
        self._remember(workflow_id)
        self._activate(workflow_id, workflow["versionId"], user_id)
        return workflow["versionId"]

    def save_settings(self, workflow_id: str, change: Callable[[dict[str, Any]], None]) -> None:
        """A member changes the workflow's settings in n8n's editor and saves, publishing nothing.
        n8n runs the live version with the new settings at once."""
        self.save_draft(workflow_id, lambda workflow: change(workflow["settings"]))

    def _names_keys(self, workflow: dict[str, Any]) -> dict[str, Any]:
        """n8n 2.42.6 writes a key's own name over the one a block was sent with, when it holds a
        key with that id and type (workflow-helpers.js, replaceInvalidCredentials)."""
        for node in workflow.get("nodes") or []:
            for kind, named in (node.get("credentials") or {}).items():
                held = self.credentials.get(str(named.get("id")))
                if held is not None and held["type"] == kind and not node.get("disabled"):
                    node["credentials"][kind] = {"id": held["id"], "name": held["name"]}
        return workflow

    def save_draft(self, workflow_id: str, change: Callable[[dict[str, Any]], None]) -> None:
        """n8n's editor saves the draft, publishing nothing, as it does on its own while someone
        has the workflow open."""
        workflow = self.workflows[workflow_id]
        change(workflow)
        workflow["versionId"] = _new_version()
        workflow["checksum"] = _new_version()
        self._remember(workflow_id)

    def make_in(
        self, project_id: str, document: dict[str, Any], published_by: str | None = None
    ) -> str:
        """A member saves a new workflow in their own space in n8n's editor, and publishes it
        when `published_by` names them."""
        self.made += 1
        workflow_id = f"wf{self.made}"
        self.workflows[workflow_id] = {
            **json.loads(json.dumps(document)),
            "id": workflow_id,
            "versionId": _new_version(),
            "checksum": _new_version(),
            "activeVersionId": None,
            "active": False,
            "projectId": project_id,
            "shared": [{"projectId": project_id, "role": "workflow:owner"}],
        }
        self._remember(workflow_id)
        if published_by is not None:
            self._activate(workflow_id, self.workflows[workflow_id]["versionId"], published_by)
        return workflow_id

    def accept(self, user_id: str) -> None:
        """The member sets their password through the invite link."""
        self.users[user_id]["isPending"] = False

    def change_email(self, user_id: str, email: str) -> None:
        """The member changes the email in their n8n profile."""
        self.users[user_id]["email"] = email

    def personal_project(self, user_id: str) -> str:
        return next(p["id"] for p in self.projects if p.get("creatorId") == user_id)

    def home_of(self, workflow_id: str) -> str | None:
        shared = self.workflows[workflow_id].get("shared") or []
        owners = [e["projectId"] for e in shared if e.get("role") == "workflow:owner"]
        return owners[0] if owners else None

    def _remember(self, workflow_id: str) -> None:
        workflow = self.workflows[workflow_id]
        # n8n's history keeps a version's blocks and edges, never its settings, which the
        # workflow holds once for every version (the live run of 26749b88 showed it).
        kept = {key: workflow[key] for key in ("name", "nodes", "connections")}
        versions = self.history.setdefault(workflow_id, {})
        versions[workflow["versionId"]] = json.loads(json.dumps(kept))

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        self.sent.append(f"{request.url} {request.content.decode(errors='replace')}")
        body: Any = json.loads(request.content) if request.content else None
        if path == "/rest/login":
            return self._login(body)
        if path == "/types/credentials.json":
            if "n8n-auth=owner" not in request.headers.get("cookie", ""):
                return httpx.Response(401, json={"message": "Unauthorized"})
            described = [
                {k: v for k, v in t.items() if not k.startswith("_")} for t in self.credential_types
            ]
            return httpx.Response(200, json=described)
        if path.startswith("/rest/"):
            if self.session_ends:
                self.session_ends = False
                return httpx.Response(401, json={"message": "Unauthorized"})
            if "n8n-auth=owner" not in request.headers.get("cookie", ""):
                return httpx.Response(401, json={"message": "Unauthorized"})
            answer = self._rest(request.method, path.removeprefix("/rest"), body)
            if request.method == "POST" and path.endswith("/run") and self.lose_draft_answers:
                self.lose_draft_answers -= 1
                raise httpx.ReadTimeout("n8n's answer never came", request=request)
            return answer
        if request.headers.get("X-N8N-API-KEY") not in self.keys:
            return httpx.Response(401, json={"message": "'X-N8N-API-KEY' header required"})
        return self._public(request, path.removeprefix("/api/v1"), body)

    def _login(self, body: dict[str, Any]) -> httpx.Response:
        if (body["emailOrLdapLoginId"], body["password"]) != (OWNER_EMAIL, OWNER_PASSWORD):
            return httpx.Response(401, json={"message": "Wrong username or password."})
        self.logins += 1
        answer = {"data": {"id": OWNER_ID, "email": OWNER_EMAIL}}
        return httpx.Response(200, json=answer, headers={"set-cookie": "n8n-auth=owner; Path=/"})

    def _rest(self, method: str, path: str, body: Any) -> httpx.Response:
        match method, path.strip("/").split("/"):
            case "GET", ["api-keys", "scopes"]:
                return httpx.Response(200, json={"data": ["workflow:read", "execution:read"]})
            case "GET", ["api-keys"]:
                items = self.listed_keys
                return httpx.Response(200, json={"data": {"items": items, "count": len(items)}})
            case "POST", ["api-keys"]:
                self.key_requests.append(body)
                held = {k["label"] for k in self.listed_keys if k["owner"]["email"] == OWNER_EMAIL}
                if self.name_clashes or body["label"] in held:
                    self.name_clashes = max(self.name_clashes - 1, 0)
                    return httpx.Response(500, json=NAME_TAKEN)
                self.minted += 1
                key = f"key-{self.minted}"
                self.keys.append(key)
                self.scopes[key] = set(body.get("scopes", []))
                made = self.key_clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")
                listed = {
                    "id": f"apikey{self.minted}",
                    "label": body["label"],
                    "createdAt": made,
                    "owner": {"id": OWNER_ID, "email": OWNER_EMAIL},
                }
                self.listed_keys.append(listed)
                self.key_ids[listed["id"]] = key
                return httpx.Response(200, json={"data": {**listed, "rawApiKey": key}})
            case "DELETE", ["api-keys", key_id]:
                if key_id not in {k["id"] for k in self.listed_keys}:
                    return httpx.Response(404, json={"code": 404, "message": "API key not found"})
                self.deleted_keys += 1
                self.listed_keys = [k for k in self.listed_keys if k["id"] != key_id]
                if self.key_ids.get(key_id) in self.keys:
                    self.keys.remove(self.key_ids[key_id])
                return httpx.Response(200, json={"data": True})
            case "GET", ["workflows", workflow_id]:
                workflow = self.workflows[workflow_id]
                answer = {"versionId": workflow["versionId"], "checksum": workflow["checksum"]}
                if self.after_checksum_read is not None:
                    self.after_checksum_read(workflow_id)
                return httpx.Response(200, json={"data": answer})
            case "POST", ["workflows", workflow_id, "activate"]:
                workflow = self.workflows[workflow_id]
                expected = body.get("expectedChecksum", workflow["checksum"])
                if expected != workflow["checksum"]:
                    return httpx.Response(409, json={"code": 409, "message": "Your most recent"})
                self._activate(workflow_id, body["versionId"])
                return httpx.Response(200, json={"data": {"versionId": body["versionId"]}})
            case "GET", ["workflows", workflow_id, "publication-status"]:
                said = self.publishing.pop(0) if self.publishing else "published"
                live = self.workflows[workflow_id]["activeVersionId"]
                trigger = "activated" if said == "published" else "pending"
                status = "published" if said.startswith("published") else said
                answer = {
                    "status": status,
                    "liveVersionId": live,
                    "pendingVersionId": None,
                    "triggers": [{"nodeId": "n1", "status": trigger, "errorMessage": None}],
                }
                return httpx.Response(200, json={"data": answer})
            case "GET", ["workflow-history", "workflow", workflow_id, "publish-timeline"]:
                return httpx.Response(200, json={"data": self.timeline.get(workflow_id, [])})
            case "GET", ["projects"]:
                return httpx.Response(200, json={"data": self.projects})
            case "GET", ["projects", "personal"]:
                own = {"id": OWNER_PROJECT, "type": "personal", "creatorId": OWNER_ID}
                return httpx.Response(200, json={"data": {**own, "name": OWNER_EMAIL}})
            case "POST", ["workflows", workflow_id, "run"] if workflow_id in self.workflows:
                self.draft_runs.append((workflow_id, body))
                item = body["triggerToStartFrom"]["data"]["data"]["main"][0][0]["json"]
                execution = self._execution_started(item=item)
                return httpx.Response(200, json={"data": {"executionId": execution}})
            case _:
                return httpx.Response(404, json={"message": f"no /rest{path} in the fake"})

    def _activate(self, workflow_id: str, version_id: str, user_id: str = OWNER_ID) -> None:
        kept = self.history.get(workflow_id, {}).get(version_id)
        if kept is not None:
            # n8n's editor names a version as it publishes it. The fake names every published
            # version, so no read of one may take that label for the workflow's name.
            kept["name"] = f"Version {version_id[:8]}"
        self.workflows[workflow_id]["activeVersionId"] = version_id
        self.workflows[workflow_id]["active"] = True
        self.timeline.setdefault(workflow_id, []).append(
            {"versionId": version_id, "event": "activated", "user": {"id": user_id}}
        )

    def _execution_started(
        self, item: dict[str, Any] | None = None, retry_of: str | None = None
    ) -> str:
        self.next_execution += 1
        execution = str(self.next_execution)
        if self.on_run is not None:
            self.on_run(execution, item, retry_of)
        return execution

    def _public(self, request: httpx.Request, path: str, body: Any) -> httpx.Response:
        parts = path.strip("/").split("/")
        match request.method, parts:
            case "POST", ["workflows"]:
                self.made += 1
                workflow_id = f"wf{self.made}"
                self.workflows[workflow_id] = {
                    **self.keeps(self._names_keys(json.loads(json.dumps(body)))),
                    "id": workflow_id,
                    "versionId": _new_version(),
                    "checksum": _new_version(),
                    "activeVersionId": None,
                    "active": False,
                }
                self._remember(workflow_id)
                return httpx.Response(200, json=self.workflows[workflow_id])
            case "GET", ["workflows"]:
                if self.list_answers and (answer := self.list_answers.pop(0)) != 200:
                    return httpx.Response(answer, json={"message": "n8n could not list them"})
                key = request.headers.get("X-N8N-API-KEY", "")
                if "workflow:list" not in self.scopes.get(key, {"workflow:list"}):
                    return httpx.Response(403, json={"message": "Forbidden"})
                return self._listing(request.url.params)
            case "GET", ["workflows", workflow_id] if workflow_id in self.workflows:
                return httpx.Response(200, json=self.workflows[workflow_id])
            case "DELETE", ["workflows", workflow_id] if workflow_id in self.workflows:
                if self.workflows[workflow_id]["active"]:
                    message = "Cannot delete a published workflow. Unpublish it before deleting."
                    return httpx.Response(409, json={"message": message})
                self.history.pop(workflow_id, None)
                return httpx.Response(200, json=self.workflows.pop(workflow_id))
            case "POST", ["workflows", workflow_id, "archive"] if workflow_id in self.workflows:
                self.workflows[workflow_id].update(activeVersionId=None, active=False)
                self.archived.add(workflow_id)
                return httpx.Response(200, json=self.workflows[workflow_id])
            case "GET", ["workflows", workflow_id, "versions", version_id]:
                kept = self.history.get(workflow_id, {}).get(version_id)
                if kept is None:
                    return httpx.Response(404, json={"message": "Version not found"})
                return httpx.Response(200, json={**kept, "versionId": version_id})
            case "PUT", ["workflows", workflow_id] if workflow_id in self.workflows:
                if "versionId" in body:
                    return httpx.Response(400, json={"message": "versionId is read-only"})
                workflow = self.workflows[workflow_id]
                before = {key: workflow.get(key) for key in ("nodes", "connections")}
                workflow.update(self.keeps(self._names_keys(json.loads(json.dumps(body)))))
                if any(workflow.get(key) != was for key, was in before.items()):
                    # n8n 2.42.6 makes a new version only when the blocks or their wires
                    # changed, and keeps the version id otherwise (workflow.service.js).
                    workflow["versionId"] = _new_version()
                workflow["checksum"] = _new_version()
                self._remember(workflow_id)
                if request.url.params.get("publishIfActive") != "false" and workflow["active"]:
                    self._activate(workflow_id, workflow["versionId"])
                answer = httpx.Response(200, json=workflow)
                if self.after_put is not None:
                    self.after_put(workflow_id)
                return answer
            case "POST", ["workflows", workflow_id, "publish"]:
                version = body.get("versionId", self.workflows[workflow_id]["versionId"])
                if version not in self.history.get(workflow_id, {}):
                    return httpx.Response(404, json={"message": "Version not found"})
                self._activate(workflow_id, version)
                return httpx.Response(200, json=self.workflows[workflow_id])
            case "POST", ["workflows", workflow_id, "unpublish"]:
                if self.unpublish_answers and (answer := self.unpublish_answers.pop(0)) != 200:
                    return httpx.Response(answer, json={"message": "Bad Gateway"})
                workflow = self.workflows[workflow_id]
                self.timeline.setdefault(workflow_id, []).append(
                    {
                        "versionId": workflow["activeVersionId"],
                        "event": "deactivated",
                        "user": {"id": OWNER_ID},
                    }
                )
                workflow.update(activeVersionId=None, active=False)
                return httpx.Response(200, json=workflow)
            case "POST", ["executions", execution_id, "stop"]:
                key = request.headers.get("X-N8N-API-KEY", "")
                if "execution:stop" not in self.scopes.get(key, {"execution:stop"}):
                    return httpx.Response(403, json={"message": "Forbidden"})
                self.stops.append(execution_id)
                if self.stop_answers and (answer := self.stop_answers.pop(0)) != 200:
                    return httpx.Response(answer, json={"message": "Bad Gateway"})
                found = self.executions.get(execution_id)
                if found is None:
                    return httpx.Response(404, json={"message": "Failed to find execution to stop"})
                if found["status"] not in ("new", "unknown", "running", "waiting"):
                    message = "Only running or waiting executions can be stopped"
                    return httpx.Response(409, json={"message": message})
                found["status"] = "canceled"
                return httpx.Response(200, json={"mode": found.get("mode"), "status": "canceled"})
            case "DELETE", ["executions", execution_id]:
                key = request.headers.get("X-N8N-API-KEY", "")
                if "execution:delete" not in self.scopes.get(key, {"execution:delete"}):
                    return httpx.Response(403, json={"message": "Forbidden"})
                self.deletes.append(execution_id)
                if execution_id in self.refuse_deletes:
                    return httpx.Response(500, json={"message": "Internal Server Error"})
                if self.delete_answers and (answer := self.delete_answers.pop(0)) != 200:
                    return httpx.Response(answer, json={"message": "Bad Gateway"})
                found = self.executions.get(execution_id)
                if found is None:
                    return httpx.Response(404, json={"message": "Not Found"})
                if found["status"] == "running":
                    message = "Cannot delete a running execution"
                    return httpx.Response(400, json={"message": message})
                del self.executions[execution_id]
                deleted = {k: v for k, v in found.items() if k != "data"}
                return httpx.Response(200, json={**deleted, "id": int(execution_id)})
            case "POST", ["executions", execution_id, "retry"]:
                key = request.headers.get("X-N8N-API-KEY", "")
                if "execution:retry" not in self.scopes.get(key, {"execution:retry"}):
                    return httpx.Response(403, json={"message": "Forbidden"})
                self.retries.append(execution_id)
                if self.retry_answer == "succeeded":
                    message = "The execution succeeded, so it cannot be retried."
                    return httpx.Response(409, json={"message": message})
                if self.retry_answer == "slow refusal":
                    raise httpx.ReadTimeout("n8n has not answered yet")
                retry = self._execution_started(retry_of=execution_id)
                original = self.executions.get(execution_id, {}).get("workflowId")
                workflow = original or next(iter(self.workflows), "wf1")
                self.execution(retry, "running", workflow_id=workflow, mode="retry")
                self.executions[retry]["retryOf"] = execution_id
                if self.retry_answer == "slow":
                    raise httpx.ReadTimeout("n8n is still running the retry")
                answer = {"id": retry, "mode": "retry", "retryOf": execution_id}
                return httpx.Response(200, json={**answer, "status": "waiting"})
            case "PUT", ["workflows", workflow_id, "transfer"]:
                answer = self.transfer_answers.pop(0) if self.transfer_answers else 204
                if answer != 204:
                    return httpx.Response(answer, json={"message": "n8n did not move it"})
                workflow = self.workflows[workflow_id]
                project = body["destinationProjectId"]
                workflow["projectId"] = project
                workflow["shared"] = [{"projectId": project, "role": "workflow:owner"}]
                workflow["settings"] = self.transfer_keeps(dict(workflow["settings"]))
                if self.transfers_lost:
                    self.transfers_lost -= 1
                    return httpx.Response(502, json={"message": "the answer was lost"})
                return httpx.Response(204)
            case "POST", ["users"]:
                return httpx.Response(
                    201,
                    json=[
                        self._invite(entry["email"])
                        for entry in body
                        if self._invitable(entry["email"])
                    ],
                )
            case "GET", ["users", user_id]:
                # n8n takes an email in place of the id, as its public API says.
                by_email = [i for i, u in self.users.items() if u["email"] == user_id]
                user_id = by_email[0] if by_email else user_id
                user = self.users.get(user_id)
                if user is None:
                    return httpx.Response(404, json={"message": "Could not find user"})
                return httpx.Response(200, json={"id": user_id, **user})
            case "DELETE", ["users", user_id]:
                if self.user_delete_answers and (answer := self.user_delete_answers.pop(0)) != 204:
                    return httpx.Response(answer, json={"message": "n8n did not delete it"})
                if self.users.pop(user_id, None) is None:
                    return httpx.Response(404, json={"message": "not found"})
                transfer = request.url.params.get("transferId")
                own = f"proj-{user_id}"
                for workflow in self.workflows.values():
                    if transfer is not None and workflow.get("projectId") == own:
                        workflow["projectId"] = transfer
                        workflow["shared"] = [{"projectId": transfer, "role": "workflow:owner"}]
                for credential in list(self.credentials.values()):
                    if credential["projectId"] == own:
                        if transfer is None:
                            del self.credentials[credential["id"]]
                        else:
                            credential["projectId"] = transfer
                self.projects = [p for p in self.projects if p["id"] != own]
                for events in self.timeline.values():
                    for event in events:
                        if event["user"] is not None and event["user"]["id"] == user_id:
                            event["user"] = None
                self.deleted_users.append((user_id, transfer))
                return httpx.Response(204)
            case "GET", ["credentials"]:
                key = request.headers.get("X-N8N-API-KEY", "")
                if "credential:list" not in self.scopes.get(key, {"credential:list"}):
                    return httpx.Response(403, json={"message": "Forbidden"})
                listed = [self._credential_out(c) for c in self.credentials.values()]
                start = int(request.url.params.get("cursor", "0"))
                size = self.list_page or len(listed) or 1
                after = start + size
                return httpx.Response(
                    200,
                    json={
                        "data": listed[start:after],
                        "nextCursor": str(after) if after < len(listed) else None,
                    },
                )
            case "POST", ["credentials"]:
                key = body.get("id") or f"cred{len(self.credentials) + 1}"
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,16}", key):
                    # n8n 2.42.6's public API: "An unused credential ID of 1-16 letters, digits,
                    # underscores, or hyphens" (its openapi.yml, seen live in E17's follow-up).
                    message = "request/body/id String must contain at most 16 character(s)"
                    return httpx.Response(400, json={"message": message})
                if key in self.credentials:
                    return httpx.Response(409, json={"message": "That id is in use"})
                at = self._now()
                self.credentials[key] = {
                    "id": key,
                    "name": body["name"],
                    "type": body["type"],
                    "data": dict(body["data"]),
                    "createdAt": at,
                    "updatedAt": at,
                    "projectId": body.get("projectId", OWNER_PROJECT),
                }
                return httpx.Response(200, json=self._credential_out(self.credentials[key]))
            case "GET", ["credentials", key] if key in self.credentials:
                return httpx.Response(200, json=self._credential_out(self.credentials[key]))
            case "PATCH", ["credentials", key] if key in self.credentials:
                asked_with = request.headers.get("X-N8N-API-KEY", "")
                if "credential:update" not in self.scopes.get(asked_with, {"credential:update"}):
                    return httpx.Response(403, json={"message": "Forbidden"})
                known = {t["name"]: t["_sendable"] for t in self.credential_types}
                sendable = known.get(self.credentials[key]["type"])
                if sendable is not None and (more := set(body["data"]) - set(sendable)):
                    # Seen on n8n 2.42.6 on 17 Dec 2026: the data is held to the key's own type.
                    message = f'data is not allowed to have the additional property "{min(more)}"'
                    return httpx.Response(400, json={"message": message})
                if body.get("isPartialData"):
                    raise AssertionError("n8n keeps the old token after a partial change")
                self.credentials[key]["data"] = dict(body["data"])
                self.credentials[key]["updatedAt"] = self._now()
                return httpx.Response(200, json=self._credential_out(self.credentials[key]))
            case "DELETE", ["credentials", key] if key in self.credentials:
                return httpx.Response(200, json=self._credential_out(self.credentials.pop(key)))
            case "PUT", ["credentials", key, "transfer"] if key in self.credentials:
                self.credentials[key]["projectId"] = body["destinationProjectId"]
                self.credentials[key]["updatedAt"] = self._now()
                return httpx.Response(204)
            case "POST", ["credentials", key, "test"] if key in self.credentials:
                answer = self.credential_tests.get(key)
                if answer is None and self.test_answer is not None:
                    found = self.test_answer(self.credentials[key]["data"])
                    if isinstance(found, int):
                        return httpx.Response(found, json={"message": "Internal server error"})
                    answer = found
                untested = {t["name"] for t in self.credential_types if not t["_tested"]}
                if answer is None and self.credentials[key]["type"] in untested:
                    answer = "Error", "No testing function found for this credential."
                status, message = answer or ("OK", "Connection successful!")
                return httpx.Response(200, json={"status": status, "message": message})
            case "GET", ["credentials", "schema", kind]:
                known = {t["name"]: t for t in self.credential_types}
                sendable = (
                    known[kind]["_sendable"]
                    if kind in known
                    else ["allowedDomains", "allowedHttpRequestDomains"]
                )
                return httpx.Response(200, json={"properties": {f: {} for f in sendable}})
            case "GET", ["executions", execution_id] if execution_id in self.executions:
                if request.url.params.get("includeData") == "true":
                    self.data_reads.append(execution_id)
                return httpx.Response(200, json=self.executions[execution_id])
            case "GET", ["executions"]:
                if self.execution_list_answers and (
                    (answer := self.execution_list_answers.pop(0)) != 200
                ):
                    return httpx.Response(answer, json={"message": "n8n could not list them"})
                wanted = request.url.params.get("workflowId")
                status = request.url.params.get("status")
                found = [
                    e
                    for e in self.executions.values()
                    if e["workflowId"] == wanted and status in (None, e["status"])
                ]
                return httpx.Response(200, json={"data": found})
            case _:
                return httpx.Response(404, json={"message": f"no {path} in the fake"})

    def _listing(self, params: httpx.QueryParams) -> httpx.Response:
        """A project's workflows, archived ones marked, each with the version n8n runs, a page at
        a time as `list_page` says."""
        held = [
            {
                **workflow,
                "isArchived": workflow_id in self.archived,
                "activeVersion": None
                if workflow["activeVersionId"] is None
                else {
                    "versionId": workflow["activeVersionId"],
                    **self.history[workflow_id][workflow["activeVersionId"]],
                },
            }
            for workflow_id, workflow in self.workflows.items()
            if self.home_of(workflow_id) == params.get("projectId")
        ]
        start = int(params.get("cursor", "0"))
        size = self.list_page or len(held) or 1
        page = held[start : start + size]
        after = start + size
        return httpx.Response(
            200, json={"data": page, "nextCursor": str(after) if after < len(held) else None}
        )

    def _invitable(self, email: str) -> bool:
        """n8n answers nothing for an email that already has an account in use."""
        return not any(u["email"] == email and not u["isPending"] for u in self.users.values())

    def _invite(self, email: str) -> dict[str, Any]:
        user_id = next((i for i, u in self.users.items() if u["email"] == email), None)
        if user_id is None:
            user_id = f"n8n-user-{len(self.users) + len(self.deleted_users) + 1}"
            self.users[user_id] = {"email": email, "isPending": True}
            self.projects.append(
                {"id": f"proj-{user_id}", "type": "personal", "name": email, "creatorId": user_id}
            )
        link = self.invite_link or f"http://n8n/signup?token=secret-{user_id}-{len(self.calls)}"
        user = {"id": user_id, "email": email, "inviteAcceptUrl": link, "emailSent": False}
        return {"user": user, "error": ""}

    def execution(
        self,
        execution_id: str,
        status: str,
        *,
        workflow_id: str = "wf1",
        mode: str = "webhook",
        nonce: str | None = None,
        version_id: str | None = "v1",
        retry_of: str | None = None,
        failed: tuple[str, str] | None = None,
        last_node: str | None = None,
        wait_till: str | None = None,
        started_at: str | None = None,
    ) -> None:
        run_data = (
            {}
            if nonce is None
            else {
                "Start from the Portal": [
                    {"data": {"main": [[{"json": {"nonce": nonce, "kind": "run_now"}}]]}}
                ]
            }
        )
        self.executions[execution_id] = {
            "id": execution_id,
            "workflowId": workflow_id,
            "status": status,
            "mode": mode,
            "retryOf": retry_of,
            "workflowVersionId": version_id,
            "waitTill": wait_till,
            "startedAt": started_at,
            "data": {"resultData": {"runData": run_data}},
        }
        result = self.executions[execution_id]["data"]["resultData"]
        if last_node is not None:
            result["lastNodeExecuted"] = last_node
        if failed is not None:
            node, message = failed
            result["error"] = {"message": message, "node": {"name": node, "type": "CUSTOM.wabRead"}}


def _credential_types() -> list[dict[str, Any]]:
    described = Path(__file__).with_name("n8n_credential_types.json").read_text(encoding="utf-8")
    return json.loads(described)
