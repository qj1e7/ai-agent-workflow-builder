"""The private draft response. Only stage names may leave the worker before it finishes."""

import logging
from collections.abc import AsyncIterator, Callable
from threading import Event
from typing import Final

from langgraph.config import get_stream_writer
from langgraph.func import entrypoint  # pyright: ignore[reportMissingTypeStubs]

from agent_runtime.contract import DraftStage, WireModel, WorkflowDraftResult
from agent_runtime.model_calls import CallsSeen

log = logging.getLogger(__name__)
DRAFT_STREAM: Final = "application/x-ndjson"
MAX_DRAFT_BYTES: Final = 2 * 1024 * 1024


class _Progress(WireModel):
    stage: DraftStage


class _Finished(WireModel):
    result: WorkflowDraftResult
    calls: str | None


async def draft_stream(
    run: Callable[[Callable[[DraftStage], None], Callable[[], bool]], WorkflowDraftResult],
    calls: CallsSeen,
) -> AsyncIterator[bytes]:
    stopped = Event()

    # Keep the request, its key and the private reply out of graph state and trace metadata.
    @entrypoint()
    def work(_start: str) -> None:
        write = get_stream_writer()
        sent: set[DraftStage] = set()

        def report(stage: DraftStage) -> None:
            if stage not in sent and not stopped.is_set():
                sent.add(stage)
                write(_Progress(stage=stage))

        result = run(report, lambda: not stopped.is_set())
        if not stopped.is_set():
            found = calls.found()
            write(_Finished(result=result, calls=str(found) if found else None))

    remaining = MAX_DRAFT_BYTES
    try:
        updates = work.astream("draft", stream_mode="custom")  # pyright: ignore[reportUnknownMemberType]
        async for frame in updates:
            if isinstance(frame, _Progress | _Finished):
                line = frame.model_dump_json().encode() + b"\n"
                remaining -= len(line)
                if remaining < 0:
                    log.warning("the draft response was too large")
                    return
                yield line
    except Exception as error:
        # Without the final frame the caller rejects the draft. Errors can quote its words.
        log.warning("the draft stream stopped: %s", type(error).__name__)
    finally:
        stopped.set()
