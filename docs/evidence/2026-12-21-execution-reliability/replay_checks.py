"""Phase 2 regression checks. See the audit handoff for the pytest command.

Uses the in-process practice Jira only, even if a Jira sandbox is configured.
Duplicate tickets or approval posts, missing warnings and mutating lookups fail the checks.
"""

import asyncio
import json
import os
from collections import Counter
from datetime import timedelta

import httpx
import pytest
from tests.conftest import anyio_backend, db, postgres, superuser_url  # noqa: F401
from tests.support import BOB
from tests.test_jira_contract import (
    PORTAL,
    PRACTICE_BASE,
    PRACTICE_EMAIL,
    SIGNING_KEY,
    claim_passed,
    practice_app,
)
from tests.test_n8n_engine import DEV_ALICE, TYPE_OF, app_for, e  # noqa: F401
from tests.test_orchestrator import open_harness, work_leg_to_approval
from tests.test_teams_announce import through
from tests.test_teams_posts import cards_at, posts_on
from tests.test_teams_setup import A, Flow, flow
from tests.test_write_gateway import ACTING, PRP, RUN, SPEC, authorized, seed_run, three

from platform_api.orchestration.http import get_approval
from platform_api.orchestration.jira import (
    CLAIM_LEASE,
    PRACTICE_SITE,
    JiraUnavailable,
    JiraWriteConnector,
)
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.n8n_calls import after_write, write_answer
from platform_api.orchestration.write_actions import WriteGateway, write_key
from platform_api.practice_jira.store import PracticeJira, practice_token

if os.environ.get("PLATFORM_TEST_DATABASE_URL"):
    raise pytest.UsageError("Unset PLATFORM_TEST_DATABASE_URL to use throwaway PostgreSQL.")


@pytest.mark.anyio
@pytest.mark.parametrize("flavor", ["cloud", "datacenter"])
@pytest.mark.parametrize("delay", [False, True], ids=["visible", "late"])
async def test_lost_answer_in_partial_batch(db, monkeypatch, flavor, delay):  # noqa: F811
    proposal = three(RUN, PRP)
    await seed_run(db, proposal)
    token = practice_token(SIGNING_KEY)
    practice = PracticeJira(db, token, PORTAL)
    transport = httpx.ASGITransport(app=practice_app(practice))
    async with httpx.AsyncClient(transport=transport) as client:
        auth = JiraAuth.of(flavor, token, PRACTICE_EMAIL)
        jira = JiraRestAdapter(PRACTICE_BASE, flavor, auth, client)
        create, search = jira.create_issue, jira.find_by_label
        lost = False
        missed = False

        async def lose_one_response(issue):
            nonlocal lost
            ticket = await create(issue)
            if issue.title == "B" and not lost:
                lost = True
                raise JiraUnavailable("TEST - please ignore. Lost reply after Jira committed B.")
            return ticket

        async def delay_one_result(project, label):
            nonlocal missed
            found = await search(project, label)
            if delay and not missed:
                assert found is not None and found.title == "B"
                missed = True
                return None
            return found

        monkeypatch.setattr(jira, "create_issue", lose_one_response)
        monkeypatch.setattr(jira, "find_by_label", delay_one_result)
        connector = JiraWriteConnector(jira, db, PRACTICE_SITE)
        gateway = WriteGateway(db, [connector])
        write = authorized(connector, proposal)
        first = await gateway.execute(write)
        assert first.failure and first.failure.retryable and first.made == 1
        assert sorted(t.title for t in await practice.tickets()) == ["A", "B"]

        print("first answer", [row.status for row in write_answer(first).results])
        print("first stop", after_write(ACTING, first).state.failure.message)
        early = await gateway.execute(write)
        assert early.failure and early.failure.retryable
        assert len(await practice.tickets()) == 2

        if flavor == "cloud" and delay:
            await asyncio.sleep(CLAIM_LEASE.total_seconds() + 1)
        else:
            await claim_passed(db, write_key(SPEC.use_case_id, proposal, 1))

        final = await gateway.execute(write)
        tickets = sorted((t.key, t.title) for t in await practice.tickets())
        print(flavor, delay, "recorded", final.made, "failed", bool(final.failure), tickets)
        assert missed == delay
        assert Counter(title for _, title in tickets)["B"] == 1
        assert final.failure is None and final.made == 3
        assert sorted(title for _, title in tickets) == ["A", "B", "C"]


@pytest.mark.anyio
@pytest.mark.parametrize("losses", [0, 1, 6])
async def test_approval_flow_response_loss(postgres, monkeypatch, losses):  # noqa: F811
    """Only one card may reach the flow even when every reply is lost."""
    handle = Flow.handle
    remaining = losses

    async def lose_reply(self, request):
        nonlocal remaining
        response = await handle(self, request)
        if cards_at(self, flow(A)) and remaining > 0:
            remaining -= 1
            raise httpx.ReadTimeout("TEST - please ignore. Lost approval flow reply.")
        return response

    monkeypatch.setattr(Flow, "handle", lose_reply)
    async with open_harness(postgres) as h:
        posts = await posts_on(h.db)
        await posts.connect("approvals", flow(A))
        through(h, posts.approvals)
        run, _, approval = await work_leg_to_approval(h)
        for _ in range(14):
            h.advance(timedelta(seconds=10))
            await h.orchestrator.tick()
        cards = cards_at(posts.flow, flow(A))
        view = await get_approval(approval, BOB, h.orchestrator)
        state = view.steps[0].post
        print("losses", losses, "accepted", len(cards), "state", state, (await h.kinds(run))[-1])
        assert len(cards) == 1
        assert state == ("unconfirmed" if losses else "sent")


@pytest.mark.anyio
async def test_stopped_run_advice(e, postgres, monkeypatch, tmp_path):  # noqa: F811
    token = practice_token(SIGNING_KEY)
    practice = PracticeJira(e.h.db, token, PORTAL)
    transport = httpx.ASGITransport(app=practice_app(practice))
    async with httpx.AsyncClient(transport=transport) as client:
        auth = JiraAuth.of("cloud", token, PRACTICE_EMAIL)
        jira = JiraRestAdapter(PRACTICE_BASE, "cloud", auth, client)
        create = jira.create_issue

        async def lose_response(issue):
            await create(issue)
            raise JiraUnavailable("Jira did not answer.")

        monkeypatch.setattr(jira, "create_issue", lose_response)
        connector = JiraWriteConnector(jira, e.h.db, PRACTICE_SITE)
        monkeypatch.setattr(e.flaky, "execute", connector.execute)
        monkeypatch.setattr(e.flaky, "check_existing", connector.check_existing, raising=False)
        run = await e.start()
        await e.tick()
        execution = e.trigger.executions[-1]
        await e.acting(execution)
        answer = await e.write(execution)
        e.stopped_at(execution, {"name": "Make the changes", "type": TYPE_OF["write"]})
        print("write reply", answer)
        tickets = [item.key for item in await practice.tickets()]
        print("committed tickets", tickets)
        assert len(tickets) == 1
        app = app_for(e.h.log, postgres)
        app.state.orchestrator = e.orchestrator
        data = {}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as reader:
            for suffix in ["troubleshoot", "", "events", "jira-status"]:
                path = f"runs/{run}" + (f"/{suffix}" if suffix else "")
                response = await reader.get("/api/v1/" + path, headers=DEV_ALICE)
                print(suffix, response.status_code)
                assert response.status_code == 200
                data[path] = response.json()
        answers = data[f"runs/{run}/troubleshoot"]["answers"]
        print(answers)
        assert data[f"runs/{run}/jira-status"] == {"reference": tickets[0]}
        assert [item.key for item in await practice.tickets()] == tickets
        assert data[f"runs/{run}"]["reason"] == "WriteUnconfirmed"
        assert answers["safe_to_retry"].startswith("Check first.")
        assert "0 of 1 made" not in data[f"runs/{run}"]["message"]
        (tmp_path / "case.json").write_text(json.dumps(data), encoding="utf-8")
        print("Run view and events saved under", tmp_path)
