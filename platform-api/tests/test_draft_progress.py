import asyncio
import json

import pytest

from platform_api.builder import drafted_workflows_http
from platform_api.orchestration import (
    DrafterFacts,
    DraftReporter,
    WorkflowDraftResult,
    WorkflowPlan,
)
from tests.test_drafted_workflows import WORDS, Lab, drafted, lab, release_check

__all__ = ["lab"]
pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("same_process", [True, False])
async def test_only_reached_stages_and_completion_cross_the_stream(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, same_process: bool
):
    waiting = asyncio.Event()
    finish = asyncio.Event()
    observed = asyncio.Event()
    attempts = 0

    async def paused(
        words: str,
        facts: DrafterFacts,
        current: WorkflowPlan | None,
        *,
        report: DraftReporter | None = None,
    ) -> WorkflowDraftResult:
        nonlocal attempts
        attempts += 1
        if report:
            await report("reading_request")
            await report("searching_catalogue")
            await report("searching_catalogue")
        waiting.set()
        await finish.wait()
        return drafted(release_check())

    monkeypatch.setattr(lab.drafter, "draft", paused)
    start = await lab.call("alice", "POST", "/api/v1/drafted-workflows", {"words": WORDS})
    assert start.status_code == 202, start.text
    draft_id = start.json()["drafted_id"]
    path = f"/api/v1/drafted-workflows/{draft_id}"
    try:
        await asyncio.wait_for(waiting.wait(), 8)
        card = (await lab.call("alice", "GET", path)).json()
        assert card["progress"] == {"revision": 1, "sequence": 3, "stage": "searching_catalogue"}
        wrong = await lab.call("alice", "GET", path + "/progress?revision=2")
        assert wrong.status_code == 200 and "event: complete" in wrong.text
        assert "searching_catalogue" not in wrong.text
        # A local worker can finish before the browser receives the first snapshot.
        # Completion must reach the browser even if the fallback read is much later.
        monkeypatch.setattr(
            drafted_workflows_http, "PROGRESS_POLL_SECONDS", 60 if same_process else 0.02
        )
        if not same_process:
            # Another worker shares the database but has no access to these listeners.
            monkeypatch.setattr(lab.drafted, "_wake_readers", lambda *_: None)
        waiting_for_this = lab.drafted.next_progress(draft_id, 1)
        assert waiting_for_this is lab.drafted.next_progress(draft_id, 1)
        waiting_for_next = lab.drafted.next_progress(draft_id, 2)
        progress = lab.drafted.progress

        async def observe(drafted_id: str, number: int):
            step = await progress(drafted_id, number)
            observed.set()
            return step

        monkeypatch.setattr(lab.drafted, "progress", observe)
        response = asyncio.create_task(lab.call("alice", "GET", path + "/progress?revision=1"))
        await asyncio.wait_for(observed.wait(), 8)
    finally:
        finish.set()
    stream = await asyncio.wait_for(response, 10)
    assert waiting_for_this.is_set() == same_process and not waiting_for_next.is_set()
    assert not lab.drafted.next_progress(draft_id, 1).is_set()
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.headers["cache-control"] == "no-store"
    assert stream.text.count("event: stage") >= 1
    assert stream.text.count("event: complete") == 1
    assert WORDS not in stream.text and "drafted_id" not in stream.text
    data = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert data[0] == card["progress"] and data[-1] == {"revision": 1}
    final = (await lab.call("alice", "GET", path)).json()
    assert final["state"] == "draft" and final.get("progress") is None
    recovered = await lab.call("alice", "GET", path + "/progress?revision=1")
    assert "event: complete" in recovered.text and "event: stage" not in recovered.text
    assert attempts == 1 and not lab.n8n.saved


async def test_progress_requires_a_signed_in_person_and_known_draft(lab: Lab):
    url = "/api/v1/drafted-workflows/missing/progress?revision=1"
    assert (await lab.client.get(url)).status_code == 401
    assert (await lab.call("alice", "GET", url)).status_code == 404
    assert (await lab.call("alice", "GET", url[:-1] + "0")).status_code == 422
