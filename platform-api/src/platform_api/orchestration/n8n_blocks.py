"""Which of n8n's blocks the platform's n8n loads, and which of those can't run on this platform
(ADR 0051, section 2, as spike P9 and build step 12 settled it).

n8n loads every built-in block of the packages in `SHIPPED`, except those in `LEFT_OUT`, and no
community node. Our node pack's blocks load too. `HELD` names the blocks n8n loads that still can't
run here, each with why and what it waits for, and a tool n8n makes of a held block is held the
same way. The safety checker flags each of them, and the block catalogue marks each, so the
workflow drafter and the checker say the same. `SERVED` and `STARTS` are the pinned image's own
list of the types it serves and those it starts runs at.

Pure.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

OURS = "CUSTOM."
"""How n8n names the types of our node pack (P7 Q11)."""
SHIPPED = ("n8n-nodes-base", "@n8n/n8n-nodes-langchain")
"""The packages of blocks in n8n's image."""
LEFT_OUT = frozenset(
    {
        "n8n-nodes-base.executeCommand",
        "n8n-nodes-base.localFileTrigger",
        "n8n-nodes-base.function",
        "n8n-nodes-base.functionItem",
        "@n8n/n8n-nodes-langchain.code",
        "n8n-nodes-base.git",
        "n8n-nodes-base.gitTool",
    }
)
"""n8n never loads these (NODES_EXCLUDE), because each reaches n8n's own secrets, disk or host.
Execute Command runs shell commands in n8n's container, and Local File Trigger watches its disk.
Function, Function Item and LangChain Code run code inside n8n's own process (spike P9). n8n also
refuses them as deprecated, but a later pin may drop that, and the exclusion doesn't rest on it.
Git runs git on n8n's disk, and no probe with a real repository has shown that its hooks and
settings can't run code there. Its tool goes too. Bootstrap fails the start unless n8n leaves out
each one."""
TOOL_SUFFIXES = ("HitlTool", "Tool")
"""How n8n names an AI agent's tool it makes of a block."""


@dataclass(frozen=True)
class Hold:
    """Why a block n8n loads can't run on this platform, and what it waits for."""

    because: str
    waits_for: str

    def as_json(self) -> dict[str, str]:
        """The catalogue's entry, which the workflow drafter's model reads. Its apostrophes stay
        straight, as the drafter has always read them, so its prompts keep their bytes."""
        return {
            "because": self.because.replace("’", "'"),
            "waits_for": self.waits_for.replace("’", "'"),
        }


A_NEW_ADR = "a new ADR"
CALLS = Hold(
    "It runs another workflow, which its approval doesn’t cover.",
    "an amendment that makes a version’s approval cover the workflows it calls",
)
N8N_ITSELF = Hold("It changes n8n itself, and Settings refuses a key to n8n’s own API.", A_NEW_ADR)

HELD: Mapping[str, Hold] = {
    "n8n-nodes-base.executeWorkflow": CALLS,
    "n8n-nodes-base.executeWorkflowTrigger": CALLS,
    "@n8n/n8n-nodes-langchain.toolWorkflow": CALLS,
    "@n8n/n8n-nodes-langchain.retrieverWorkflow": CALLS,
    "n8n-nodes-base.n8n": N8N_ITSELF,
}
"""The blocks n8n loads that can't run on this platform, by the platform's own rules: none of them
reaches n8n's secrets, disk or host, which `LEFT_OUT` keeps out at load time. Code, AI Transform,
the Code Tool, Sort, Item Lists and Merge's SQL mode run (spike P9), because n8n runs the first
five in its external task runner, which holds none of n8n's secrets, and Merge's SQL in an isolate
that reaches no file or address. The disk blocks other than Git run, because n8n keeps them in
`~/.n8n-files`."""


TYPES_FILE = Path(__file__).with_name("n8n_types.json")
"""The types the pinned image serves, those n8n starts runs at and those that need a key, as
contracts/n8n/catalogue.json holds them (`n8n_catalogue.types_of`, which tests/test_n8n_catalogue.py
holds it to)."""
_TYPES = json.loads(TYPES_FILE.read_text())
SERVED: frozenset[str] = frozenset(_TYPES["served"])
"""Every type n8n loads here: its own blocks, the tools it makes of them, and ours."""
NAMES: Mapping[str, str] = _TYPES["names"]
"""n8n's own name for each type it serves, as the editor shows it, such as "HTTP Request"."""
STARTS: Mapping[str, str] = _TYPES["starts"]
"""The types n8n starts a run at, each with n8n's own name for it: each trigger, each block it
polls, and each with a webhook that isn't the one a waiting run resumes by. n8n registers every
one of them in a workflow that is on, by its type, wherever the block sits and whatever links into
it (the Fable review of DG10, B1)."""
NEEDS_KEY: frozenset[str] = frozenset(_TYPES["needs_key"])
"""n8n's own types that can't run without a key, however they are set."""


LISTENS: frozenset[str] = frozenset(
    {
        "@n8n/n8n-nodes-langchain.chatTrigger",
        "@n8n/n8n-nodes-langchain.manualChatTrigger",
        "@n8n/n8n-nodes-langchain.mcpTrigger",
        "CUSTOM.wabStartFromPortal",
        "n8n-nodes-base.chargebeeTrigger",
        "n8n-nodes-base.cron",
        "n8n-nodes-base.e2eTestPollingTrigger",
        "n8n-nodes-base.errorTrigger",
        "n8n-nodes-base.executeWorkflowTrigger",
        "n8n-nodes-base.formTrigger",
        "n8n-nodes-base.interval",
        "n8n-nodes-base.manualTrigger",
        "n8n-nodes-base.n8nTrigger",
        "n8n-nodes-base.rssFeedReadTrigger",
        "n8n-nodes-base.scheduleTrigger",
        "n8n-nodes-base.simulateTrigger",
        "n8n-nodes-base.sseTrigger",
        "n8n-nodes-base.webhook",
        "n8n-nodes-base.workflowTrigger",
    }
)
"""The triggers that change nothing outside n8n as a workflow goes on: they keep time, wait for a
call to n8n or for n8n's own events, or read a public feed. In n8n 2.42.6 each has no webhook it
registers in another system and no key but one that checks a call to n8n. Any other trigger may
register or change something in its system, as a Jira Trigger adds a webhook in Jira and a
RabbitMQ Trigger takes messages off a queue, so a deploy record names it as one of n8n's changes
(the Fable review of DG10, minor 3)."""


def starts_runs(node_type: str) -> bool:
    """Whether n8n may start a run at a block of this type. A type the image doesn't serve counts
    too, so a reader of a workflow fails closed."""
    return node_type in STARTS or node_type not in SERVED


def registers_in(node_type: str) -> str | None:
    """The system a trigger registers itself in as its workflow goes on, by n8n's name for the
    block without its Trigger and Beta marks, as Jira for the Jira Trigger. None for a type that
    starts no run or is on LISTENS. A type the image doesn't serve has no name, so "its system"
    (the team lead's call after the DG10 fix)."""
    if not starts_runs(node_type) or node_type in LISTENS:
        return None
    if (name := STARTS.get(node_type)) is None:
        return "its system"
    return " ".join(w for w in name.split() if w not in {"Trigger", "(Beta)"})


def package(node_type: str) -> str:
    return node_type.rpartition(".")[0]


def plain_type(node_type: str) -> str:
    """A block's type in plain words, such as "Code" or "HTTP Request", so a raw type like
    n8n-nodes-base.code never reaches a person (walk 9, m8). It is n8n's own name where the
    catalogue knows the type, else the type's last word split at its capitals."""
    if (name := NAMES.get(node_type)) is not None:
        return name
    short = node_type.rpartition(".")[2].removesuffix("Trigger") or node_type.rpartition(".")[2]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", short).lower()
    return words[:1].upper() + words[1:]


def loads(node_type: str) -> bool:
    """Whether the platform's n8n may load this type: one of ours, or a built-in block it doesn't
    leave out, read by its name alone. A name the image doesn't serve counts, so a reader that
    asks whether n8n would run a block errs toward yes. `SERVED` is the image's own list."""
    if node_type.startswith(OURS):
        return True
    return package(node_type) in SHIPPED and node_type not in LEFT_OUT


def held(node_type: str) -> Hold | None:
    """Why n8n loads this type but it can't run here, or None. A tool n8n makes of a held block
    is held the same way."""
    if (hold := HELD.get(node_type)) is not None:
        return hold
    for suffix in TOOL_SUFFIXES:
        if node_type.endswith(suffix):
            return HELD.get(node_type.removesuffix(suffix))
    return None
