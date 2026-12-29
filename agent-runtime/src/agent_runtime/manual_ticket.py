"""Read a complete manual Jira request into the same fields as the Planner's reader."""

import re

from agent_runtime.composed import KEY, project_word
from agent_runtime.reading import BY_HAND, PlaceRead, SkipRead, TaskRead, TicketRead, clauses_of
from agent_runtime.task_state import MANUAL, constraints_in

_TICKET = re.compile(
    r"(?i:(?:please )?(?P<action>(?:draft|create) (?:one|a) (?:new )?jira (?:ticket|issue))) "
    rf"(?P<place>(?i:(?:for|in) (?P<qualified>project )?)(?P<key>{KEY}))"
)
_AMBIGUOUS = frozenset(
    ["JIRA", "PROJECT", "HERE", "THERE", "ME", "US", "YOU", "NOW", "TODAY", "TOMORROW", "YESTERDAY"]
)


def manual_ticket_read(words: str) -> TaskRead | None:
    """Require the whole instruction, one manual trigger and only recognized restrictions."""
    action, *details = re.split(r" *[.,;] *", words.removesuffix("."))
    if not 1 <= len(details) <= 3 or not (ticket := _TICKET.fullmatch(action)):
        return None
    key = ticket["key"]
    if not project_word(key) or (not ticket["qualified"] and key in _AMBIGUOUS):
        return None
    triggers = [part for part in details if MANUAL.fullmatch(part) or BY_HAND.fullmatch(part)]
    if len(triggers) != 1:
        return None
    rules = constraints_in(words, clauses_of(words))
    if [rule.said for rule in rules] != [part for part in details if part != triggers[0]]:
        return None
    if len({rule.kind for rule in rules}) != len(rules) or any(
        rule.kind == "never" and rule.place != "Teams" for rule in rules
    ):
        return None
    return TaskRead(
        skips_the_yes=SkipRead(whose="nobody"),
        name=f"{key} ticket",
        schedule=triggers[0],
        ticket=TicketRead(creates=True, says="summary", said=ticket["action"]),
        place=PlaceRead(project=key, said=ticket["place"]),
    )
