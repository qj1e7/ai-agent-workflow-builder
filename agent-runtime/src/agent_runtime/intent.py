import re
from dataclasses import dataclass, replace

from agent_runtime.abilities import change_verbs_in
from agent_runtime.composed import DAY_NAMES, TIME
from agent_runtime.contract import Answered, AnswerRequest, FreeReplyAnswer, TaskField
from agent_runtime.parts import all_asked, parts_of
from agent_runtime.planner import visible_words, whole_word_of
from agent_runtime.reading import BY_HAND, REPEATS, TWENTY_FOUR_HOUR, TaskRead
from agent_runtime.task_state import task_state_on

_DAY = rf"(?:(?:this(?: coming)?|coming|next) (?:{DAY_NAMES})|{DAY_NAMES}|today|tomorrow)"
_REPEAT = (
    rf"(?:(?:every|each) (?:{DAY_NAMES}|weekday|day)|(?:{DAY_NAMES})s|"
    rf"(?:weekly|(?:every|each) week)(?: on (?:{DAY_NAMES}))?|daily)"
)
_SIZE = (
    r"for (?:[1-9]\d?|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) "
    r"(?:people|persons|attendees)"
)
_WHEN = rf"(?P<when>{_REPEAT}|{_DAY})"
_TIME = rf"(?P<time>{TIME.pattern})"
# Recognise a malformed clock in a correction, so we can ask again without replacing the date.
_CORRECTED_TIME = rf"(?P<time>{TIME.pattern}|(?:at )?\d{{1,2}}:\d{{2}})"
_VALID_TIME = re.compile(
    rf"(?:at )?(?:{TWENTY_FOUR_HOUR}|noon|midday|(?:0?[1-9]|1[0-2])(?:[:.][0-5]\d)? *(?:am|pm))"
    r"|at (?:[01]?\d|2[0-3])",
    re.I,
)
_WORKFLOW = (
    r"(?:build|make|create|set up|draft|i want) (?:a |an )?"
    r"(?:manual |recurring )?workflow (?:to|that)"
)
_ASK = r"(?:(?:can|could) (?:you|it)|is it possible to|do you support)"
# Keep a room or desk number with the noun. A free-form name here could eat a
# time, a restriction, or a second instruction that needs the full reader.
_IDENTIFIER = r"(?a:[a-z][0-9]{0,4}|[0-9]{1,4}[a-z]?)"
_BOOK = re.compile(
    rf"(?:(?:{_ASK}|(?:would|will) you) )?(?:please )?"
    rf"(?:(?P<workflow>{_WORKFLOW}) |(?P<repeat>{_REPEAT})(?: (?P<at>{TIME.pattern}))?,? )?"
    r"(?:(?:(?:i(?:'d|’d| would) like to|i want to|help me) )?"
    r"(?P<action>book|reserve|find|get|secure)s?(?: (?:me|us))?|i need|any chance of|"
    r"(?P<looking>i(?:'m|’m| am) looking for)|booking) "
    r"(?P<subject>(?:a |the |an |one )?(?:available |free )?"
    rf"(?:(?:meeting |conference )?room|(?:hot )?desk)(?:s| {_IDENTIFIER})?)"
    rf"(?: for (?:me|us))?(?: (?P<size>{_SIZE}))?"
    rf"(?: (?:for |on )?{_WHEN})?(?: (?:for )?{_TIME})?(?: (?P<capacity>{_SIZE}))?"
    r"(?:[.?] (?:can|could) you (?:help me )?(?P<second>book|reserve|get|find) "
    r"(?:one|it)(?: for me)?)?",
    re.I,
)
_PREFACE = r"(?:(?:actually|no|instead),? )?"
_CHANGE = re.compile(
    rf"{_PREFACE}(?:(?:make (?:it|that)|"
    rf"(?:i want to |{_ASK} )?(?:do|repeat) (?:this|it|that)) )?"
    rf"(?:on |for )?{_WHEN}(?: {_CORRECTED_TIME})?"
    rf"(?: instead|,? (?:not|instead of|rather than) (?P<old>{DAY_NAMES}))?",
    re.I,
)
_QUESTION = re.compile(rf"{_PREFACE}{_ASK} ", re.I)
_MANUAL = re.compile(
    rf"{_PREFACE}(?:please )?(?:build|make|draft|create|set up) (?:a )?manual "
    r"(?:booking |reservation )?workflow(?: for (?:it|that|this))?",
    re.I,
)


@dataclass(frozen=True)
class _Reservation:
    action: str
    subject: str
    size: str
    when: str
    time: str
    workflow: bool

    @property
    def repeats(self) -> bool:
        return bool(re.fullmatch(_REPEAT, self.when, re.I))

    def words(self) -> str:
        action, when = self.action, self.when
        if self.workflow:
            verb = "book" if action == "I need" else action.lower()
            action = f"Build a manual workflow to {verb}"
            when = f"for {when}" if when else ""
        fields = action, self.subject, self.size, when, self.time
        return " ".join(field for field in fields if field)

    def guidance(self, *, correction: bool = False) -> str:
        item = "desk" if "desk" in self.subject.casefold() else "room"
        when = re.sub(DAY_NAMES, lambda m: m.group().title(), self.when.lower())
        if correction:
            if self.time:
                at = self.time if self.time.lower().startswith("at ") else f"at {self.time}"
                when = f"{when} {at}"
            subject = f"{self.subject} {self.size}".strip()
            return f"For {when}, look for {subject} in your booking system. Nothing was booked."
        next_step = f"For {when}, check" if when else "Check"
        action = "find an available" if self.action == "Find" else "reserve a"
        return (
            f"I can’t {action} {item} from this chat. "
            f"{next_step} your usual booking system or ask whoever manages "
            f"{'meeting rooms' if item == 'room' else 'desk bookings'}."
        )


def _reservation(words: str) -> _Reservation | None:
    match = _BOOK.fullmatch(visible_words(words).rstrip("!?."))
    if not match:
        return None
    if (match["repeat"] and match["when"]) or (match["at"] and match["time"]):
        return None
    if match["size"] and match["capacity"]:
        return None
    action = match["second"] or match["action"] or ("Find" if match["looking"] else "I need")
    return _Reservation(
        action.capitalize(),
        match["subject"],
        match["size"] or match["capacity"] or "",
        match["when"] or match["repeat"] or "",
        match["time"] or match["at"] or "",
        bool(match["workflow"]),
    )


_AUTOMATION = re.compile(
    r"\b(?:workflows?|automation|automate|automatically|trigger|schedule|repeat|recurring|"
    r"if|when|whenever|hourly|weekly|monthly|quarterly|yearly|each|every|on demand|manually)\b",
    re.I,
)
_JUST_ONCE = re.compile(r"\b(?:just (?:this )?once|just this time|only once|right now)\b", re.I)


def needs_booking_system(words: str) -> bool:
    booking = _reservation(words)
    return bool(booking and (booking.workflow or booking.repeats))


def immediate_request(read: TaskRead, text: str) -> bool:
    if booking := _reservation(text):
        return not booking.workflow and not booking.repeats
    if (
        read.asks_about == "change"
        or read.search
        or read.ticket
        or read.place
        or read.workflow_words
        or _AUTOMATION.search(text)
        or REPEATS.search(text)
        or BY_HAND.search(text)
    ):
        return False
    if _JUST_ONCE.search(text):
        return True
    quoted = whole_word_of(text, read.immediate_action)
    if not quoted or " " not in quoted:
        return False
    verbs = change_verbs_in(text)
    return len(verbs) == 1 and verbs == change_verbs_in(quoted)


def _single_before(request: AnswerRequest) -> _Reservation | None:
    """Recover only the person's whole, single reservation. Never use the previous reply text."""
    before = request.previous
    if not (task_state_on() and before and before.kind in ("reply", "cant")):
        return None
    if before.offered or before.software:
        return None
    first = _reservation(before.request)
    if not first or first.workflow or first.repeats:
        return None
    return first


def about_single_booking(request: AnswerRequest) -> bool:
    return _single_before(request) is not None


def _ask_again(request: AnswerRequest, question: str) -> Answered:
    return Answered(
        answer=FreeReplyAnswer(form="answer", text=question),
        request=request.previous.request if request.previous else None,
        parts=all_asked(request.task),
    )


def _correction(request: AnswerRequest) -> _Reservation | Answered | None:
    words = visible_words(request.task).rstrip("!?.")
    change = _CHANGE.fullmatch(words)
    if not change and not _MANUAL.fullmatch(words):
        return None
    first = _single_before(request)
    if not first:
        return None
    at = (change["time"] if change else None) or first.time
    if at and not _VALID_TIME.fullmatch(at):
        return _ask_again(
            request,
            "That time isn’t valid. I’ve kept the original request. "
            "Which day and time did you mean? For example, “Monday at 9:15 am”.",
        )
    if change is None:
        return replace(first, workflow=True)
    when = change["when"]
    if old := change["old"]:
        # A contrast can correct a one-off date, never turn it into a new workflow.
        if (
            not re.fullmatch(DAY_NAMES, when, re.I)
            or _QUESTION.match(words)
            or request.task.rstrip().endswith("?")
        ):
            return None
        if first.when.casefold() != old.casefold():
            current = (
                f"You mentioned {first.when}." if first.when else "I don’t have a booking date."
            )
            return _ask_again(request, f"{current} Which day should I use?")
    if when.lower() in ("weekly", "each week", "every week") and (
        day := re.search(DAY_NAMES, first.when, re.I)
    ):
        when += f" on {day.group().title()}"
    return replace(first, when=when, time=at)


def direct_response(request: AnswerRequest) -> Answered | None:
    """Handle a whole, recognised request only when it would not edit another task."""
    if request.facts and (request.facts.current_plan or request.facts.open_draft):
        return None
    booking = _reservation(request.task)
    composed = None
    changed: list[TaskField] = []
    if booking is None:
        correction = _correction(request)
        if isinstance(correction, Answered):
            return correction
        booking = correction
        if booking is None:
            return None
        composed = booking.words()
        changed = ["by_hand" if booking.workflow else "schedule"]

    workflow = booking.workflow or booking.repeats
    if booking.repeats and not booking.workflow and _QUESTION.match(visible_words(request.task)):
        if changed and request.previous:
            composed = request.previous.request
            changed = []
        workflow = False
        action = "find" if booking.action == "Find" else "reserve"
        details = " ".join(
            filter(None, (booking.subject, booking.size, booking.when, booking.time))
        )
        missing_time = "" if booking.time else " and a time for each reservation"
        text = (
            f"I can’t {action} {details} from this chat. "
            f"A workflow would need access to your booking system{missing_time}."
        )
    elif workflow:
        text = (
            "I can’t make reservations from this chat. "
            "A booking workflow needs access to your booking system."
            if request.changes_workflows
            else "An Operator can help you plan a booking workflow. I can’t reserve it here."
        )
    else:
        text = booking.guidance(correction=bool(changed))
    # A correction acknowledges the new details. It isn't another feature request.
    reply = FreeReplyAnswer(form="answer" if changed and not workflow else "cant", text=text)
    return Answered(
        answer=reply,
        asks_for_a_task=workflow and request.changes_workflows,
        request=composed,
        changed=changed,
        parts=parts_of(None, composed or request.task, reply, request.facts),
    )
