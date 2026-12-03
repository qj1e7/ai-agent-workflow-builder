"""The deploy card an Approver gets in their own Teams chat, the copy everyone else gets in the
channel, and trunk's set-up card for the regression lane (DG-S3).

The card follows the sketch (chat-first prototype, deployMsg). Text we did not write goes through
trunk's inert and one_line, as on every card trunk posts.
"""

from collections.abc import Sequence
from typing import Any, Final

from platform_api.orchestration.dispatch import SetUpNotice
from platform_api.orchestration.teams import (
    CARD_VERSION,
    LINE_LIMIT,
    OPEN_IN,
    RichTextBlock,
    TextBlock,
    TextRun,
    Weight,
    inert,
    set_up_card,
)
from platform_api.orchestration.write_actions import listed, one_line
from platform_api.shared import ApprovalId

SUBMIT_ID: Final = "approve_and_deploy"
APPROVE_AND_DEPLOY: Final = "Approve and deploy"
FALLBACK: Final = "A deploy to live is waiting for an Approver in AI Workflow Builder."

EXAMPLE_NAME: Final = "Close stale GitLab issues"
EXAMPLE_SENDER: Final = "Alice"
EXAMPLE_READS: Final = ("GitLab",)
EXAMPLE_CHANGES: Final = ("GitLab", "Jira", "Slack")
EXAMPLE_RISKS: Final = (
    "Changes GitLab with no Ask an Approver step before it.",
    "Posts words a run read to Slack.",
)


def _plain(text: str, weight: Weight | None = None) -> TextRun:
    return TextRun(text=one_line(inert(text), LINE_LIMIT), weight=weight)


def deploy_card(
    name: str,
    sender: str,
    reads: Sequence[str],
    changes: Sequence[str],
    risks: Sequence[str],
    open_url: str,
    may_decide: bool,
) -> dict[str, Any]:
    body: list[RichTextBlock | TextBlock] = [
        RichTextBlock(
            inlines=[
                TextRun(text="Deploy to live: ", weight="bolder"),
                _plain(name, "bolder"),
                TextRun(text=", from "),
                _plain(sender),
                TextRun(text="’s draft."),
            ]
        ),
        RichTextBlock(
            inlines=[
                _plain(
                    f"Reads {listed(reads) or 'nothing'}. Changes {listed(changes) or 'nothing'}."
                )
            ]
        ),
    ]
    if risks:
        body.append(TextBlock(text="Looks risky", weight="bolder"))
        body.extend(RichTextBlock(inlines=[_plain(f"• {note}")]) for note in risks)
    submit = [{"type": "Action.Submit", "id": SUBMIT_ID, "title": APPROVE_AND_DEPLOY}]
    return {
        "type": "AdaptiveCard",
        "version": CARD_VERSION,
        "fallbackText": FALLBACK,
        "body": [part.model_dump(mode="json") for part in body],
        "actions": [
            *(submit if may_decide else []),
            {"type": "Action.OpenUrl", "title": OPEN_IN, "url": open_url},
        ],
    }


def example_card(name: str, sender: str, open_url: str, may_decide: bool) -> dict[str, Any]:
    return deploy_card(
        name, sender, EXAMPLE_READS, EXAMPLE_CHANGES, EXAMPLE_RISKS, open_url, may_decide
    )


def trunk_set_up_card() -> dict[str, Any]:
    """The card trunk posts today for a set-up approval, built by trunk's own code."""
    return set_up_card(
        SetUpNotice(
            approval_id=ApprovalId("apr_trunk"),
            name=EXAMPLE_NAME,
            in_short="Closes GitLab issues quiet for 90 days and tells the team in Slack.",
            sent_by=EXAMPLE_SENDER,
            link="/setup-approvals/apr_trunk",
            open_url="https://portal.example/setup-approvals/apr_trunk",
            not_deciding=("Alice", "Carol"),
        )
    ).as_json()
