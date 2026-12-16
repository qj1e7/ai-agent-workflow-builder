"""What changed since the failure story's workflow last worked (#516, step 3): each kind of change
at once, nothing recorded, something that couldn't be checked, and a workflow that never worked."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from platform_api.builder.deploys import SystemPlace
from platform_api.builder.what_changed import (
    Facts,
    RanVersion,
    WentLive,
    view_of,
    what_changed,
)
from platform_api.contracts.stories import FAILURE
from platform_api.orchestration import (
    ConnectionSaved,
    Emptied,
    InputsCompared,
    N8nSilent,
)
from platform_api.settings import TEAM_TIME_ZONE
from platform_api.wire import WireModel


def _workflow(*steps: str) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = [
        {
            "id": step,
            "name": step,
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [0, 0],
            "parameters": {},
        }
        for step in steps
    ]
    return {"name": "Release check", "nodes": nodes, "connections": {}, "settings": {}}


_JIRA = SystemPlace("Jira", "https://jira.example.test", "bot@example.test")
_WORKED = datetime(2026, 11, 3, 1, 0, tzinfo=UTC)
_THEN = RanVersion(4, _workflow("Read release"), (_JIRA,), _WORKED)
_SAME = Facts(
    since=_WORKED,
    until=datetime(2026, 11, 4, 1, 0, tzinfo=UTC),
    worked=_THEN,
    stopped=_THEN,
    went_live=(),
    saves=(),
    held={"Jira": _JIRA},
    settings_only=frozenset(),
    calls="GitHub",
    inputs=InputsCompared(),
)
_CHANGED = replace(
    _SAME,
    stopped=RanVersion(
        5,
        _workflow("Read release", "Newer than ours?"),
        (_JIRA,),
        datetime(2026, 11, 3, 8, 0, tzinfo=UTC),
    ),
    went_live=(WentLive(5, datetime(2026, 11, 3, 8, 10, tzinfo=UTC), "Carol", "deployed"),),
    saves=(
        ConnectionSaved(
            "Jira", ("key",), "Alice, acting as Carol", datetime(2026, 11, 3, 9, 30, tzinfo=UTC)
        ),
    ),
    inputs=InputsCompared((Emptied("Read release", 14),)),
)


def what_changed_fixtures() -> dict[str, WireModel]:
    facts = {
        "changed": _CHANGED,
        "nothing-recorded": _SAME,
        "unknown": replace(_SAME, inputs=InputsCompared(unknown=(N8nSilent(),))),
        "never-worked": None,
    }
    return {
        f"troubleshooting/what-changed.{name}.json": view_of(
            FAILURE.run_id, what_changed(each), TEAM_TIME_ZONE
        )
        for name, each in facts.items()
    }
