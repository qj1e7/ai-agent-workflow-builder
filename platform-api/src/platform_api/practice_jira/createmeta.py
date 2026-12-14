"""The practice Jira's create metadata (ADR 0067), answered from Jira's own answers.

createmeta_samples/<flavor>/ holds them in the layout scripts/record_jira_createmeta.py writes. They
are the same files as contracts/fixtures/jira-createmeta/<flavor>/: platform-api's image has no
contracts/ folder, so it carries its own copy, and a test fails when the two differ.
docs/evidence/jira-createmeta/README.md says where each sample came from.

Each file is one answer: its status is in its name, such as unknown-project.404.json, and its body
is Jira's, scrubbed. A page is built in the envelope the sample has, so a recorded sample with
another paging shape changes the practice Jira's answers with no change here.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal, cast

type Flavor = Literal["cloud", "datacenter"]

SAMPLES = Path(__file__).with_name("createmeta_samples")
LIST_KEYS = ("issueTypes", "fields", "values", "results")
DEFAULT_FIELDS = "task"
"""The fields an issue type answers when the samples hold none of its own: Task's."""


@dataclass(frozen=True)
class Answer:
    status: int
    body: Mapping[str, Any]


def items(body: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A page's items, from the first list it holds."""
    for key in LIST_KEYS:
        value = body.get(key)
        if isinstance(value, list):
            return list(cast(list[dict[str, Any]], value))
    return []


def slug(name: str) -> str:
    """An issue type's name as the recorder names its fields file, such as sub-task."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


@dataclass(frozen=True)
class Sample:
    issue_types: Answer
    fields: Mapping[str, Answer]
    """Each issue type's fields, by the slug in its file name."""
    unknown_project: Answer
    browse_only_issue_types: Answer
    browse_only_fields: Answer
    server_info: Mapping[str, Any] | None

    def fields_of(self, issue_type: Mapping[str, Any]) -> Answer:
        name = slug(str(issue_type.get("name", "")))
        for stem in (name, f"{name}-{issue_type.get('id')}", DEFAULT_FIELDS):
            if stem in self.fields:
                return self.fields[stem]
        return next(iter(self.fields.values()))


def _answer(path: Path) -> Answer:
    return Answer(int(path.name.split(".")[-2]), json.loads(path.read_text()))


def _one(folder: Path, stem: str) -> Answer:
    (path,) = folder.glob(f"{stem}.*.json")
    return _answer(path)


@cache
def sample(flavor: Flavor) -> Sample:
    folder = SAMPLES / flavor
    fields = {
        path.name.removeprefix("fields-").split(".")[0]: _answer(path)
        for path in sorted(folder.glob("fields-*.200.json"))
    }
    info = list(folder.glob("serverinfo.200.json"))
    return Sample(
        issue_types=_one(folder, "issuetypes"),
        fields=fields,
        unknown_project=_one(folder, "unknown-project"),
        browse_only_issue_types=_one(folder, "browse-only-issuetypes"),
        browse_only_fields=_one(folder, "browse-only-fields"),
        server_info=json.loads(info[0].read_text()) if info else None,
    )


def page(
    envelope: Mapping[str, Any], listed: Sequence[Mapping[str, Any]], start: int, size: int
) -> dict[str, Any]:
    """One page of `listed`, in the envelope of the sample it comes from."""
    chunk = list(listed[start : start + size])
    last = start + len(chunk) >= len(listed)
    values: dict[str, object] = {
        "startAt": start,
        "start": start,
        "maxResults": size,
        "total": len(listed),
        "size": len(chunk),
        "isLast": last,
        "last": last,
    }
    answer: dict[str, Any] = {}
    for key in envelope:
        if key in LIST_KEYS:
            answer[key] = chunk
        elif key in values:
            answer[key] = values[key]
    return answer
