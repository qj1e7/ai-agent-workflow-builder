"""The practice copy for DG-S3, in one process and in memory, with three parts:

- the platform: deploy requests behind trunk's real gate (approvals.decide), the People list and
  the ticket store, at /platform/...,
- the Power Automate flow and Teams: each Approver's own chat, where "Post adaptive card and
  wait for a response" holds the card until it is pressed, at /flow/... and /chats/..., and the
  Workflows webhook that posts to the channel, at /webhook,
- the callback the flow calls, at /internal/v1/teams/decisions (and /callback).

Run: uv run --project platform-api python stub.py PORT [--people FILE] [--tenant ID]
The flow key comes from TEAMS_DECISION_FLOW_KEY, else the practice value.
"""

import argparse
import json
import logging
import os
import secrets
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, cast

import httpx
import uvicorn
from callback import (
    FLOW_KEY_HEADER,
    Checked,
    GateAnswer,
    MemoryTickets,
    Standing,
    check,
    issue_ticket,
)
from cards import EXAMPLE_NAME, SUBMIT_ID, example_card, trunk_set_up_card
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from platform_api.orchestration import approvals
from platform_api.orchestration.approvals import (
    AnyApprover,
    ApprovalPolicy,
    ApprovalStep,
    Decision,
    Ended,
    Open,
    Recorded,
    Verdict,
    approval_status,
)
from platform_api.orchestration.people import Person
from platform_api.shared import ApprovalId, Digest, Principal, UserId

PRACTICE_FLOW_KEY: Final = "practice-flow-key"
PRACTICE_TENANT: Final = "t-practice"
PORTAL: Final = "https://portal.example"
EXPIRES_AFTER: Final = timedelta(days=2)
ONE_APPROVER: Final = ApprovalPolicy((ApprovalStep("Any Approver", AnyApprover()),))
WEBHOOK_SUBMIT_ERROR: Final = "Something went wrong, please try again"
"""What Teams shows for a card action the posting flow does not wait for (Microsoft Teams
connector, known issues), and a Workflows webhook trigger "does not support actionable
messages"."""
PRACTICE_PEOPLE: Final = (
    {"id": "alice", "display": "Alice", "operator": True, "approver": True, "oid": "a-oid"},
    {"id": "bob", "display": "Bob", "operator": False, "approver": True, "oid": "b-oid"},
    {"id": "carol", "display": "Carol", "operator": True, "approver": False, "oid": "c-oid"},
    {"id": "dan", "display": "Dan", "operator": False, "approver": True, "oid": None},
)
RENDERER: Final = "https://cdn.jsdelivr.net/npm/adaptivecards@3.0.4/dist/adaptivecards.min.js"

log = logging.getLogger("stub")


@dataclass(frozen=True)
class DeployRequest:
    """A deploy to live waiting for an Approver. It has what approvals.Gated reads."""

    id: ApprovalId
    digest: Digest
    policy: ApprovalPolicy
    parties: frozenset[UserId]
    expires_at: datetime | None
    ended: Ended | None
    name: str
    sender: UserId


@dataclass
class ChatCard:
    """One card the flow posted to one person's chat, and what happened when it was pressed."""

    card: dict[str, Any]
    ticket: str
    sent: dict[str, Any] | None = None
    answer: dict[str, Any] | None = None


@dataclass
class World:
    people: dict[UserId, Person]
    requests: dict[ApprovalId, DeployRequest] = field(default_factory=dict)
    decisions: list[Decision] = field(default_factory=list)
    tickets: MemoryTickets = field(default_factory=MemoryTickets)
    chats: dict[str, list[ChatCard]] = field(default_factory=dict)
    channel: list[dict[str, Any]] = field(default_factory=list)
    log: list[str] = field(default_factory=list)


def _people(rows: list[dict[str, Any]], now: datetime) -> dict[UserId, Person]:
    return {
        UserId(row["id"]): Person(
            id=UserId(row["id"]),
            email=row.get("email") or f"{row['id']}@example.test",
            display=row["display"],
            is_operator=row["operator"],
            is_approver=row["approver"],
            added_by=UserId(rows[0]["id"]),
            added_at=now,
            entra_oid=row["oid"],
            bound_at=now if row["oid"] else None,
        )
        for row in rows
    }


class WorldPeople:
    def __init__(self, world: World) -> None:
        self._world = world

    async def by_oid(self, oid: str) -> Person | None:
        people = self._world.people.values()
        return next((p for p in people if p.on_list and p.entra_oid == oid), None)

    async def unbound_by_email(self, email: str) -> Person | None:
        return next(
            (
                p
                for p in self._world.people.values()
                if p.on_list and p.entra_oid is None and p.email.lower() == email.lower()
            ),
            None,
        )


def make_app(port: int, people: list[dict[str, Any]], tenant: str, flow_key: str) -> FastAPI:
    base = f"http://127.0.0.1:{port}"
    started = datetime.now(UTC)
    # Who owns each chat, as Teams knows them. Dan has an Entra account the People list hasn't
    # bound yet, so the platform doesn't know his object id.
    directory = {
        p.email.lower(): {
            "objectId": p.entra_oid or f"teams-{p.id}",
            "tenantId": tenant,
            "email": p.email,
            "userPrincipalName": p.email,
            "displayName": p.display,
        }
        for p in _people(people, started).values()
    }
    world = World(_people(people, started))
    client = httpx.AsyncClient(base_url=base, timeout=10.0)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await client.aclose()

    app = FastAPI(lifespan=lifespan)

    def stand_now(approval_id: ApprovalId) -> Standing | None:
        request = world.requests.get(approval_id)
        if request is None:
            return None
        names = {p.id: p.display for p in world.people.values()}
        return Standing(approval_status(request, world.decisions), request.expires_at, names)

    async def stand(approval_id: ApprovalId) -> Standing | None:
        return stand_now(approval_id)

    async def decide(
        approval_id: ApprovalId, principal: Principal, digest: Digest, now: datetime
    ) -> GateAnswer:
        request = world.requests.get(approval_id)
        if request is None:
            return None
        status = approval_status(request, world.decisions)
        step = next(
            (
                d.step_index
                for d in world.decisions
                if d.approval_id == approval_id
                and d.by == principal.user_id
                and d.verdict is Verdict.APPROVE
            ),
            status.next_step if isinstance(status, Open) else 0,
        )
        outcome = approvals.decide(
            request, world.decisions, principal, step, Verdict.APPROVE, digest, now
        )
        if isinstance(outcome, Recorded):
            world.decisions.append(outcome.decision)
        return outcome

    def flow_start(person: Person, request: DeployRequest) -> dict[str, Any]:
        ticket, row = issue_ticket(request.id, person, request.digest, datetime.now(UTC))
        world.tickets.add(row)
        sender = world.people[request.sender].display
        card = example_card(request.name, sender, f"{PORTAL}/deploys/{request.id}", True)
        return {"recipient": person.email, "card": card, "ticket": ticket}

    def create(body: dict[str, Any]) -> DeployRequest:
        request = DeployRequest(
            id=ApprovalId(f"dep_{secrets.token_hex(4)}"),
            digest=Digest(f"sha256:{secrets.token_hex(16)}"),
            policy=ONE_APPROVER,
            parties=frozenset(UserId(p) for p in body.get("parties", ["alice", "carol"])),
            expires_at=datetime.now(UTC) + EXPIRES_AFTER,
            ended=None,
            name=body.get("name", EXAMPLE_NAME),
            sender=UserId(body.get("sender") or body.get("parties", ["alice"])[0]),
        )
        world.requests[request.id] = request
        return request

    def end(approval_id: str, ended: Ended, expired: bool = False) -> JSONResponse:
        request = world.requests[ApprovalId(approval_id)]
        past = datetime.now(UTC) - timedelta(seconds=1)
        world.requests[request.id] = replace(
            request, ended=ended, expires_at=past if expired else request.expires_at
        )
        return JSONResponse(view(request.id))

    def view(approval_id: ApprovalId) -> dict[str, Any]:
        request = world.requests[approval_id]
        status = approval_status(request, world.decisions)
        return {
            "id": request.id,
            "name": request.name,
            "status": type(status).__name__,
            "ended": request.ended.value if request.ended else None,
            "expires_at": request.expires_at.isoformat() if request.expires_at else None,
            "decisions": [
                {
                    "by": d.by,
                    "step": d.step_index,
                    "verdict": d.verdict.value,
                    "at": d.at.isoformat(),
                }
                for d in world.decisions
                if d.approval_id == approval_id
            ],
        }

    @app.get("/platform/health")
    async def health() -> dict[str, str]:
        return {"tenant": tenant}

    @app.post("/platform/requests")
    async def new_request(request: Request) -> dict[str, Any]:
        """A deploy request: one card to each eligible Approver's own chat, through the flow,
        and the same facts with Open only to the channel, through the Workflows webhook."""
        deploy = create(await _json(request))
        eligible = [
            p
            for p in world.people.values()
            if p.on_list and approvals.why_not(deploy, world.decisions, p.principal) is None
        ]
        for person in eligible:
            (await client.post("/flow/start", json=flow_start(person, deploy))).raise_for_status()
        sender = world.people[deploy.sender].display
        card = example_card(deploy.name, sender, f"{PORTAL}/deploys/{deploy.id}", False)
        (await client.post("/webhook", json=_webhook_message(card))).raise_for_status()
        return {"id": deploy.id, "digest": deploy.digest, "sent_to": [p.id for p in eligible]}

    @app.post("/platform/start-body")
    async def start_body(request: Request) -> JSONResponse:
        """For a try in the team's tenant: a deploy request whose card goes to one person, and
        the FlowStart body to post to the real flow's trigger. Nothing is posted here."""
        body = await _json(request)
        to = str(body.get("to", "")).lower()
        person = next((p for p in world.people.values() if p.email.lower() == to), None)
        if person is None or not person.on_list:
            return JSONResponse({"error": f"{to} is not on the People list"}, 400)
        return JSONResponse(flow_start(person, create(body)))

    @app.post("/platform/requests/{approval_id}/expire")
    async def expire(approval_id: str) -> JSONResponse:
        return end(approval_id, Ended.EXPIRED, expired=True)

    @app.post("/platform/requests/{approval_id}/withdraw")
    async def withdraw(approval_id: str) -> JSONResponse:
        return end(approval_id, Ended.WITHDRAWN)

    @app.post("/platform/requests/{approval_id}/replace")
    async def replace_request(approval_id: str) -> JSONResponse:
        return end(approval_id, Ended.CANCELLED)

    @app.get("/platform/requests/{approval_id}")
    async def get_request(approval_id: str) -> dict[str, Any]:
        return view(ApprovalId(approval_id))

    @app.post("/platform/tickets")
    async def ticket_for_anyone(request: Request) -> dict[str, Any]:
        """A card sent to anyone named, as a bug might, to show the callback still refuses."""
        body = await _json(request)
        deploy = world.requests[ApprovalId(body["request"])]
        person = world.people[UserId(body["person"])]
        (await client.post("/flow/start", json=flow_start(person, deploy))).raise_for_status()
        return {"sent_to": person.email}

    @app.get("/platform/tickets")
    async def stored_tickets(approval: str) -> list[dict[str, Any]]:
        """What the platform keeps for a request's tickets: the hash, never the ticket."""
        return [
            {
                "tid_hash": row.tid_hash,
                "approval_id": row.approval_id,
                "person_id": row.person_id,
                "email": row.email,
                "oid": row.oid,
                "digest": row.digest,
                "issued_at": row.issued_at.isoformat(),
                "used_at": row.used_at.isoformat() if row.used_at else None,
                "verdict": row.verdict.value if row.verdict else None,
            }
            for row in world.tickets.rows.values()
            if row.approval_id == approval
        ]

    @app.post("/platform/people/{person_id}/remove")
    async def remove(person_id: str) -> dict[str, str]:
        person = world.people[UserId(person_id)]
        world.people[person.id] = replace(person, removed_at=datetime.now(UTC))
        return {"removed": person.id}

    @app.post("/platform/reset")
    async def reset() -> dict[str, str]:
        nonlocal world
        world = World(_people(people, started))
        return {"reset": "done"}

    @app.post("/flow/start")
    async def start(request: Request) -> JSONResponse:
        """The flow's trigger. It posts the card to the recipient's chat with the Flow bot and
        waits for a response. The callback address is the flow's own setting, never the body's."""
        body = await _json(request)
        chat = world.chats.setdefault(str(body["recipient"]).lower(), [])
        chat.append(ChatCard(card=body["card"], ticket=body["ticket"]))
        return JSONResponse({"posted": True}, 202)

    @app.post("/flow/press")
    async def press(request: Request) -> JSONResponse:
        """The chat's owner presses Approve and deploy on a card in their own chat. The wait
        ends with the responder Teams knows, and the flow calls back with the ticket as it was."""
        body = await _json(request)
        email = str(body["chat"]).lower()
        chat = world.chats.get(email, [])
        if not chat or email not in directory:
            return JSONResponse({"error": "No card in this chat."}, 404)
        card = chat[int(body.get("card", -1))]
        if card.sent is not None:
            return JSONResponse({"error": "Teams: this card was already submitted once."}, 409)
        card.sent = {
            "ticket": card.ticket,
            "submitActionId": SUBMIT_ID,
            "responder": directory[email],
            "responseTime": datetime.now(UTC).isoformat(),
        }
        answered = await client.post(
            "/internal/v1/teams/decisions", json=card.sent, headers={FLOW_KEY_HEADER: flow_key}
        )
        card.answer = {"status": answered.status_code, **answered.json()}
        return JSONResponse({**card.answer, "sent": card.sent})

    @app.get("/chats/{email}")
    async def chat_of(email: str) -> list[dict[str, Any]]:
        return [
            {"card": c.card, "ticket": c.ticket, "sent": c.sent, "answer": c.answer}
            for c in world.chats.get(email.lower(), [])
        ]

    @app.post("/webhook")
    async def webhook(request: Request) -> JSONResponse:
        """The Workflows webhook: it posts the message's card to the channel, as it is."""
        world.channel.append(await _json(request))
        return JSONResponse({}, 202)

    @app.post("/webhook/press")
    async def webhook_press(request: Request) -> dict[str, Any]:
        """Someone presses a Submit on a card the webhook posted. No flow waits for it, so Teams
        shows its error and nothing reaches the platform."""
        body = await _json(request)
        return {"action": body.get("action"), "teams_shows": WEBHOOK_SUBMIT_ERROR, "called": []}

    @app.get("/log")
    async def callback_log() -> list[str]:
        return world.log

    async def decisions(request: Request) -> JSONResponse:
        arrived = datetime.now(UTC)
        body = await _json(request)
        checked = await check(
            request.headers.get(FLOW_KEY_HEADER),
            body,
            expected_flow_key=flow_key,
            tenant_id=tenant,
            people=WorldPeople(world),
            tickets=world.tickets,
            decide=decide,
            stand=stand,
            now=arrived,
        )
        _log(world, checked, arrived, body)
        return JSONResponse(checked.as_json(), checked.status)

    app.add_api_route("/internal/v1/teams/decisions", decisions, methods=["POST"])
    app.add_api_route("/callback", decisions, methods=["POST"])

    @app.get("/render", response_class=HTMLResponse)
    async def render(chat: str) -> str:
        if chat == "trunk":
            return _page("Trunk’s set-up card, in the channel", trunk_set_up_card(), None, None)
        if chat == "channel":
            [attachment] = world.channel[-1]["attachments"]
            press = {"url": "/webhook/press", "body": {"action": SUBMIT_ID}}
            return _page(
                "Release checks channel, Workflows webhook", attachment["content"], press, None
            )
        card = world.chats[chat.lower()][-1]
        owner = directory[chat.lower()]["displayName"]
        press = {"url": "/flow/press", "body": {"chat": chat}}
        answer = card.answer["answer"] if card.answer else None
        return _page(f"{owner}’s chat with Workflows (Flow bot)", card.card, press, answer)

    return app


def _log(world: World, checked: Checked, arrived: datetime, body: dict[str, Any]) -> None:
    said = body.get("responseTime")
    pressed = None
    if isinstance(said, str):
        try:
            pressed = datetime.fromisoformat(said)
        except ValueError:
            pressed = None
    round_trip = f"{(arrived - pressed).total_seconds() * 1000:.0f}" if pressed else "-"
    line = (
        f"{arrived.isoformat()} verdict={checked.verdict.value} status={checked.status} "
        f"who={checked.who or '-'} tid={checked.tid or '-'} responseTime={said or '-'} "
        f"press_to_arrival_ms={round_trip}"
    )
    world.log.append(line)
    log.info("%s", line)


def _webhook_message(card: dict[str, Any]) -> dict[str, Any]:
    """What trunk's TeamsWorkflowsWebhook posts (teams.webhook_message), for any card."""
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": card,
            }
        ],
    }


async def _json(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        return {}
    return cast(dict[str, Any], body) if isinstance(body, dict) else {}


def _page(
    title: str, card: dict[str, Any], press: dict[str, Any] | None, answer: str | None
) -> str:
    payload = json.dumps({"card": card, "press": press, "answer": answer}).replace("<", "\\u003c")
    return (
        PAGE.replace("{title}", title).replace("{payload}", payload).replace("{renderer}", RENDERER)
    )


PAGE: Final = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>
  body { margin: 0; padding: 16px; background: #f5f5f5; color: #242424;
         font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }
  .where { font-size: 12px; color: #616161; margin: 0 0 6px; }
  .card { background: #fff; border: 1px solid #e0e0e0; border-radius: 4px;
          padding: 12px 16px; max-width: 480px; }
  .ac-pushButton { font: 600 14px "Segoe UI", system-ui, sans-serif; padding: 5px 12px;
                   border: 1px solid #d1d1d1; border-radius: 4px; background: #fff;
                   color: #242424; cursor: pointer; }
  .answer { max-width: 480px; font-size: 14px; margin: 10px 0 0; }
</style>
<script src="{renderer}"></script></head>
<body>
<p class="where">{title}</p>
<div class="card" id="card"></div>
<p class="answer" id="answer"></p>
<script>
const payload = {payload};
const answer = document.getElementById("answer");
answer.textContent = payload.answer || "";
const card = new AdaptiveCards.AdaptiveCard();
card.hostConfig = new AdaptiveCards.HostConfig({
  fontFamily: "Segoe UI, system-ui, sans-serif",
  actions: { actionsOrientation: "horizontal", buttonSpacing: 8, spacing: "default" },
});
card.onExecuteAction = async (action) => {
  if (action instanceof AdaptiveCards.SubmitAction && payload.press) {
    const r = await fetch(payload.press.url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload.press.body),
    });
    const said = await r.json();
    answer.textContent = said.answer || said.teams_shows || said.error;
  } else if (action instanceof AdaptiveCards.OpenUrlAction) {
    answer.textContent = "Opens " + action.url;
  }
};
card.parse(payload.card);
document.getElementById("card").appendChild(card.render());
</script>
</body></html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    parser.add_argument("--people", type=Path, help="a JSON list of People rows")
    parser.add_argument("--tenant", default=PRACTICE_TENANT)
    args = parser.parse_args()
    people = json.loads(args.people.read_text()) if args.people else list(PRACTICE_PEOPLE)
    flow_key = os.environ.get("TEAMS_DECISION_FLOW_KEY") or PRACTICE_FLOW_KEY
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = make_app(args.port, people, args.tenant, flow_key)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
