"""A question about the drafted workflow open for a change in the chat, as "Who would approve
this?" or "Does that create a ticket now?" (C04).

Code in the Portal tells a question from a change, so a question never reaches the changes route
and never makes a revision or replaces a deploy approval that waits. The platform reads the
drafted workflow as anyone may, and the Planner's read-only question lane answers from it. What
the facts say about approval comes from the approval control and the draft as the platform holds
them now, in code's own words, so the answer never rests on a model's idea of the policy."""

from typing import Final

from platform_api.builder.drafted_views import DraftedState, DraftedWorkflowView
from platform_api.orchestration import DraftFact

STATE_WORDS: Final[dict[DraftedState, str]] = {
    "drafting": "Still drafting",
    "not_drafted": "Not drafted",
    "draft": "Draft",
    "waiting": "Waiting for approval",
    "deploying": "Being deployed to live",
    "deployed": "Live",
    "declined": "Declined",
    "discarded": "Discarded",
}
ADMIN_CHOOSES: Final = "An Admin sets this in Settings under Approval."
LIMIT: Final = 600


def draft_fact(view: DraftedWorkflowView) -> DraftFact:
    """The drafted workflow as the question lane may read it."""

    def single(kind: str, limit: int) -> str | None:
        matches = [s for s in view.settings if s.kind == kind]
        if len(matches) != 1 or matches[0].mark != "filled":
            return None
        value = matches[0].value
        return value if value and len(value) <= limit else None

    pending = next((s.question for s in view.settings if s.id == view.question), None)

    return DraftFact(
        name=view.name,
        state=STATE_WORDS[view.state],
        revision=view.revision,
        live=view.state == "deployed",
        schedule=single("run_time", 200),
        project=single("jira_project", 100),
        next_question=pending if pending and len(pending) <= 200 else None,
        what_it_does=what_it_does(view),
        checked_effects=checked_effects(view),
        approval=approval_words(view),
    )


def what_it_does(view: DraftedWorkflowView) -> str | None:
    """Its card's In short, which code builds from its blocks. None before its first plan."""
    if view.report is None:
        return None
    said = " ".join("".join(segment.text for segment in view.report.in_short).split())
    return said[:LIMIT] or None


def checked_effects(view: DraftedWorkflowView) -> str | None:
    """The checked summary of reads, messages and changes. A draft can post nothing
    and still create a ticket. Never leave the second half out or cut it short."""
    if view.report is None:
        return None
    rows = {row.label: "".join(s.text for s in row.said) for row in view.report.glance}
    if not rows.get("Does") or not rows.get("Changes"):
        return None
    said = " ".join((rows["Does"] + " " + rows["Changes"]).split())
    return said if 0 < len(said) <= LIMIT else None


def approval_words(view: DraftedWorkflowView) -> str:
    """Who approves its Deploy to live: a request already waiting, else what a press would ask
    under the approval control now."""
    asked = view.approval
    if asked is not None and asked.status == "waiting":
        so_far = f" {_names(asked.approved_by)} approved it so far." if asked.approved_by else ""
        return (
            f"A deploy approval request is waiting for {_approvers(asked.approvers)} who did "
            f"not make or change it{_in_turn(asked.approvers)}.{so_far} It goes live only once "
            "they approve it in the app."
        )
    needs = view.needs
    if view.approval_off or (needs is not None and needs.choice == "off"):
        return f"Approval is off, so Deploy to live puts it live with no Approver. {ADMIN_CHOOSES}"
    if needs is None:
        return (
            "There is no version to deploy yet. Under the approval control, Deploy to live asks "
            f"an Approver who did not make or change it. {ADMIN_CHOOSES}"
        )
    if needs.approvers == 0:
        return (
            "Under Ask by risk, this version only reads and reports, so Deploy to live puts it "
            f"live with no Approver. {ADMIN_CHOOSES}"
        )
    who = (
        "One Approver who did not make or change it"
        if needs.approvers == 1
        else f"{_approvers(needs.approvers)} who did not make or change it"
    )
    two = " That’s because it deletes something or changes access." if needs.approvers > 1 else ""
    short = " There aren’t enough eligible Approvers to send it yet." if needs.too_few else ""
    return (
        f"{who} must sign off in the app{_in_turn(needs.approvers)} "
        f"before it goes live.{two}{short} {ADMIN_CHOOSES}"
    )


def _approvers(count: int) -> str:
    return "1 Approver" if count == 1 else f"{count} different Approvers"


def _in_turn(count: int) -> str:
    return ", one after the other" if count > 1 else ""


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
