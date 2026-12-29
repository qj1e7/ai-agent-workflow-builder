"""Every code path that writes in the platform's n8n, and why it may (ADR 0058, point 4).
docs/evidence/2026-12-03-live-change-paths/README.md holds the same table in words.

The scan reads platform-api's code and finds each mention of a write method, by its name, called
or not, whatever object it is read from (mentions.py): one that changes a workflow in the
platform's n8n, which version of it is live, where it sits, the keys there, or who has an account
there, or that starts a run there. Only an object on NOT_N8N, which reaches no n8n, and a value on
VALUES are left out. The helpers in in_n8n.py that wrap the writes count too, and any other
wrapper must be a method with the name of a write. Every method of the n8n clients is named as a
write, a read or left out. A new mention fails this test until it is classified here,
so a change to a live workflow never reaches the platform's n8n without a decision. The n8n
clients, and every raw HTTP client, are held to where they are built, so no other way into n8n can
be added unseen.

Stopping and removing (go_off, remove, archive) change no document and are left out: Pause and
Turn off stay instant (decision 5). The client itself, and the modules that reach only the
sandbox n8n through the simulation gateway, are left out too."""

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final, Literal

import pytest

from tests.http_client_support import http_uses, platform_sources
from tests.mentions import ROOT, Mention, Parsed, hidden_wrappers, mentions, modules

WRITES: Final = frozenset(
    {
        "change",
        "write",
        "put_back",
        "publish",
        "go_live",
        "transfer",
        "move",
        "save_draft",
        "save_workflow",
        "keep_keys",
        "keep_settings",
        "create",
        "triggers_live",
        "delete_user",
        "run_draft",
        "retry",
        "run_by_hand",
        "create_credential",
        "create_header_credential",
        "replace_lent_token",
        "invite",
    }
)
READS: Final = frozenset(
    {
        "as_held",
        "as_run",
        "carrying",
        "close",
        "credential",
        "credential_fields",
        "credential_types",
        "credentials",
        "credentials_named",
        "data",
        "draft",
        "ended",
        "ended_well",
        "error_workflow_id",
        "execution",
        "execution_as_held",
        "executions",
        "failure",
        "history",
        "holds",
        "home_project",
        "in_place",
        "kept",
        "landed",
        "look",
        "n8n_version",
        "node_types",
        "own_workflow_ids",
        "personal_project",
        "personal_spaces",
        "platform_project",
        "platform_user",
        "platform_workflows",
        "project",
        "projects",
        "publication_status",
        "publish_timeline",
        "published",
        "ran",
        "read_back",
        "read_kept_from",
        "reads",
        "recorded_error_workflow_id",
        "settings",
        "started_by",
        "test_credential",
        "timeline",
        "user",
        "version",
        "wait_healthy",
        "wait_published",
        "workflow",
        "workflows_in",
        "workflows_named",
    }
)
"""What the n8n clients do that changes nothing in n8n."""
LEFT_OUT: Final[dict[str, frozenset[str]]] = {
    "stops or removes, and changes no document": frozenset(
        {
            "archive",
            "delete",
            "delete_archived",
            "delete_credential",
            "delete_execution",
            "delete_workflow",
            "go_off",
            "remove",
            "remove_for_good",
            "stop",
            "unpublish",
        }
    ),
    "the platform's own sign-in to n8n": frozenset(
        {"ensure_owner", "fresh_api_key", "remove_api_keys"}
    ),
}
"""What else the n8n clients change that PATHS doesn't list, with why."""
NOT_N8N: Final[dict[tuple[str, str], str]] = {
    ("builder/moves.py", "self"): "its own method, whose calls to n8n are scanned where it makes "
    "them",
    ("builder/drafts_http.py", "builder"): "the builder, whose calls to n8n are scanned inside it",
    ("builder/drafted_workflows_http.py", "drafted"): "the drafted workflows, whose calls to n8n "
    "are scanned inside them",
    ("builder/planner_http.py", "discovery"): "the Planner review service creates an inactive "
    "draft through the builder, whose calls to n8n are scanned inside it",
    ("builder/service.py", "moves"): "the moves to n8n, whose calls to n8n are scanned inside them",
    ("orchestration/http.py", "orchestrator"): "the orchestrator, whose calls to n8n are scanned "
    "inside it",
    ("orchestration/service.py", "_starts"): "N8nStarts, whose calls to n8n are scanned inside it",
    ("builder/changes.py", "_copies"): "a change's copy, in the sandbox n8n through the gateway",
    ("builder/drafted_workflows.py", "_copies"): "a drafted workflow's copy, in the sandbox n8n "
    "through the gateway",
    ("builder/service.py", "_cards"): "the card library in PostgreSQL",
    ("builder/team_requests_http.py", "kept"): "the team requests in PostgreSQL",
    ("practice_jira/http.py", "practice"): "the practice Jira",
    ("orchestration/service.py", "state"): "a run's state, a value",
    ("orchestration/n8n_call_service.py", "_catalog"): "the node catalogue, which looks a write up",
    ("builder/fix_parts.py", "model"): "the model that writes a fix's scenarios",
    ("orchestration/simulation_driver.py", "_model"): "the model that writes a simulation's "
    "scenarios",
    ("orchestration/sandbox_editor.py", "writer"): "a socket of the sandbox editor's forwarder, "
    "to the sandbox n8n only",
    ("orchestration/sandbox_editor.py", "up_writer"): "a socket of the sandbox editor's "
    "forwarder, to the sandbox n8n only",
    ("n8n_catalogue.py", "stdout"): "the console",
    ("builder/team_defaults_http.py", "defaults"): "the team's defaults in PostgreSQL (DG14)",
    ("orchestration/sign_in_http.py", "attempts"): "the sign-in attempts, whose lent token is "
    "written by n8n_credentials.py, scanned",
}
"""Objects that reach no n8n, by module and the last name of the receiver, with why."""
VALUES: Final[dict[tuple[str, str], str]] = {
    # What a version changed.
    ("builder/deploy_decision.py", "facts"): "change",
    ("contracts/decision_card_stories.py", "facts"): "change",
    ("builder/drafted_workflows.py", "shown"): "change",
    ("builder/drafted_workflows.py", "version"): "change",
    ("builder/fixes.py", "ready"): "change",
    ("builder/service.py", "versions[0]"): "change",
    ("builder/versions.py", "_version_of(row)"): "change",
    ("builder/versions.py", "newest"): "change",
    ("builder/versions.py", "target"): "change",
    ("builder/versions.py", "version"): "change",
    # The change to a setting, a risk label, a person or a practice ticket, or what a person's
    # sign-in may change.
    ("orchestration/approval_control.py", "confirmation"): "change",
    ("orchestration/confirmations.py", "confirmation"): "change",
    ("orchestration/confirmations.py", "self"): "change",
    ("orchestration/model_settings.py", "waiting"): "change",
    ("orchestration/node_risks.py", "self"): "change",
    ("orchestration/people_http.py", "line"): "change",
    ("orchestration/systems_http.py", "person"): "change",
    ("practice_jira/http.py", "body"): "change",
    # Which write a step makes.
    ("builder/drafted_workflows.py", "s"): "write",
    ("builder/n8n_draft.py", "step"): "write",
    ("builder/planner_deploys.py", "s"): "write",
    ("builder/service.py", "step"): "write",
    ("contracts/drafted_stories.py", "step"): "write",
    ("contracts/lifecycle_stories.py", "step"): "write",
    ("orchestration/n8n_call_service.py", "admitted"): "write",
    # Whether a stopped run can be retried, or which start is a retry.
    ("builder/home.py", "stop"): "retry",
    ("orchestration/http.py", "detail"): "retry",
    ("orchestration/person_runs.py", "run"): "retry",
    ("orchestration/person_runs.py", "self"): "retry",
    ("orchestration/run_gist.py", "detail"): "retry",
    ("orchestration/service.py", "detail"): "retry",
    ("orchestration/service.py", "start"): "retry",
    ("orchestration/stop_cards.py", "page"): "retry",
    # The version a draft puts back, and the move a version's record names.
    ("builder/drafts.py", "draft"): "put_back",
    ("builder/service.py", "recorded"): "move",
}
"""Records with a field that has the name of a write, by module and the last name of the receiver,
and the field. It is read and never called: a call on one of them still counts."""
HELPERS: Final = frozenset({"write_in_n8n", "put_back"})
NOT_THE_PLATFORMS: Final = frozenset(
    {
        "orchestration/n8n.py",
        "orchestration/sandbox.py",
        "orchestration/simulation_gateway.py",
        "orchestration/simulations.py",
        "orchestration/mock_setup.py",
    }
)
"""The n8n client, and the gateway's side, which reaches only the sandbox n8n (ADR 0054)."""

type Why = Literal["exempt", "deploy", "runs", "helper"]
"""exempt: changes nothing an Approver must see (point 4). deploy: a step of Deploy to live (ADR
0061), which runs only under a deploy record, after an Approver's yes or with approval off at the
press: the move, and for a change or a fix the move beside the version in use with its test run
and the turn on that puts it in use, whose record then reaches on (DG6). runs: starts a run of a
version n8n holds and changes no workflow; each write in the run still waits for its own yes.
helper: classified by its callers."""

type Records = Literal["deploy", "carried", "matches", "stops", "none"]
"""What makes the version it puts in the platform's n8n deployed ("Hold one meaning of deployed
version", DEPLOY-GATE-PLAN, and its paths table). deploy: its deploy's own record. carried: a
carried record, which `carry` writes in the function `by` names, only for the change its path
may make (DG7). matches: no record, because it writes a version whose run digest already matches
a record that counts, and a run of any other stops at its first call. none: it puts no version
of a workflow there: a key, a run, the platform's own workflows, or a tried version, which runs
only as its deploy's test run. stops: no record names what it writes, so its runs stop at their
first call until it is deployed again. A restore after n8n lost its database writes the version
with the error workflow's new id, so its run digest is no record's (an open point of DG7)."""


@dataclass(frozen=True)
class Entry:
    why: Why
    records: Records
    by: str | None = None
    """For carried, the function that calls `carry`: the path's own, or its caller."""


def entry(why: Why, records: Records, by: str | None = None) -> Entry:
    return Entry(why, records, by)


PATHS: Final[dict[tuple[str, str, str], Entry]] = {
    ("bootstrap.py", "_upsert", "place.client.save_workflow"): entry("exempt", "none"),
    ("bootstrap.py", "load_into_n8n", "client.run_by_hand"): entry("exempt", "none"),
    ("builder/deploys.py", "Deploys._move", "self._target(deploy).move"): entry("deploy", "deploy"),
    ("builder/drafted_workflows.py", "DraftedWorkflows.move", "n8n.save_draft"): entry(
        "deploy", "deploy"
    ),
    # W16h A1: a newer revision of a draft whose earlier deploy left it a draft in n8n, written
    # over that workflow's draft. Only DraftedWorkflows.move calls it, as the deploy's move step.
    ("builder/drafted_workflows.py", "DraftedWorkflows._move_again", "n8n.change"): entry(
        "deploy", "deploy"
    ),
    ("builder/planner_deploys.py", "PlannerDeploys.move", "n8n.save_draft"): entry(
        "deploy", "deploy"
    ),
    ("builder/in_n8n.py", "write_in_n8n", "n8n.change"): entry("helper", "none"),
    ("builder/in_n8n.py", "write_in_n8n", "put_back"): entry("helper", "none"),
    ("builder/in_n8n.py", "put_back", "n8n.go_live"): entry("helper", "none"),
    ("builder/moves.py", "Moves.move", "self._n8n.save_draft"): entry(
        "exempt", "carried", "Moves.move"
    ),
    ("builder/moves.py", "Moves.move", "self._n8n.go_live"): entry(
        "exempt", "carried", "Moves.move"
    ),
    ("builder/moves.py", "Moves.restore", "self._n8n.save_draft"): entry("exempt", "stops"),
    ("builder/moves.py", "Moves.restore", "self._n8n.go_live"): entry("exempt", "stops"),
    ("builder/service.py", "Builder._put_in_use", "self._n8n.put_back"): entry("exempt", "matches"),
    ("builder/service.py", "Builder._put_in_use", "put_back"): entry("exempt", "matches"),
    ("builder/service.py", "Builder._bring_back", "self._n8n.save_draft"): entry(
        "exempt", "matches"
    ),
    ("builder/service.py", "Builder._schedule_in_n8n", "write_in_n8n"): entry(
        "exempt", "carried", "Builder._publish"
    ),
    ("builder/service.py", "Builder._follow_in_n8n", "self._n8n.go_live"): entry(
        "exempt", "matches"
    ),
    ("builder/service.py", "Builder._write_approved", "self._n8n.put_back"): entry(
        "exempt", "matches"
    ),
    ("builder/service.py", "Builder.try_beside", "self._n8n.put_back"): entry("deploy", "none"),
    # After a change's or a fix's deploy ended without going live, the version in use goes back
    # over n8n's draft, with nothing live changed (ADR 0061, amended 6 Dec 2026, m6). Its run
    # digest, as n8n holds it after the save, is kept in builder.drafts_put_back, and the record
    # that counts is the version in use's: a draft whose digest is no record's counts for nothing.
    ("builder/service.py", "Builder.put_in_use_back", "self._n8n.put_back"): entry(
        "exempt", "matches"
    ),
    ("builder/service.py", "Builder.put_tried_live", "self._n8n.put_back"): entry(
        "deploy", "deploy"
    ),
    ("builder/watchlist.py", "Watchlist._schedule_in_n8n", "write_in_n8n"): entry(
        "exempt", "carried", "Watchlist._schedule_in_n8n"
    ),
    ("builder/watchlist.py", "Watchlist.move_to_n8n", "on.drafts.save_draft"): entry(
        "exempt", "carried", "Watchlist.move_to_n8n"
    ),
    ("builder/watchlist.py", "Watchlist.move_to_n8n", "on.drafts.go_live"): entry(
        "exempt", "carried", "Watchlist.move_to_n8n"
    ),
    ("legacy_n8n_drain.py", "LegacyN8nDrain._home", "self._api.transfer"): entry("exempt", "none"),
    ("legacy_n8n_drain.py", "LegacyN8nDrain._back_on", "self._api.write"): entry("exempt", "none"),
    ("legacy_n8n_drain.py", "LegacyN8nDrain._back_on", "self._n8n.go_live"): entry(
        "exempt", "matches"
    ),
    ("legacy_n8n_drain.py", "LegacyN8nDrain._end", "self._api.delete_user"): entry(
        "exempt", "none"
    ),
    # Every key is made through the key lock, by the callers below.
    (
        "orchestration/n8n_credentials.py",
        "_Held.create_credential",
        "self._api.create_credential",
    ): (entry("exempt", "none")),
    ("orchestration/n8n_credentials.py", "PlatformKeys._make", "held.create_credential"): (
        entry("exempt", "none")
    ),
    # The one change of a key in place, of a key that holds only a lent token (ADR 0071). It moves
    # no version, address or account.
    (
        "orchestration/n8n_credentials.py",
        "_Held.replace_lent_token",
        "self._api.replace_lent_token",
    ): (entry("exempt", "none")),
    ("orchestration/n8n_credentials.py", "PlatformKeys._lend", "held.replace_lent_token"): (
        entry("exempt", "none")
    ),
    ("orchestration/n8n_credentials.py", "PlatformKeys._lend", "held.create_credential"): (
        entry("exempt", "none")
    ),
    # A System key, and no version (DG9). An Operator's key is tried under an id of its own, then
    # made with the system's fixed id. A changed address or account pauses the workflows that use
    # it (builder/sweep.py) and stops their runs at the first call.
    ("orchestration/n8n_credentials.py", "PlatformKeys._try", "held.create_credential"): (
        entry("exempt", "none")
    ),
    ("orchestration/n8n_credentials.py", "PlatformKeys._put", "held.create_credential"): (
        entry("exempt", "none")
    ),
    ("orchestration/n8n_credentials.py", "PlatformKeys.plant", "held.create_credential"): (
        entry("exempt", "none")
    ),
    ("orchestration/n8n_starts.py", "N8nStarts._run_draft", "self._api.run_draft"): entry(
        "runs", "none"
    ),
    ("orchestration/n8n_starts.py", "N8nStarts.retry", "self._api.retry"): entry("runs", "none"),
}

N8N_CLIENTS: Final = frozenset({"N8nApi", "N8nClient", "N8nWorkflows"})
BUILDS_N8N_CLIENTS: Final = frozenset(
    {"wiring.py", "bootstrap.py", "orchestration/simulation_gateway.py"}
)
HTTP_CLIENTS: Final[dict[str, str]] = {
    "oidc.py": "the identity provider",
    "orchestration/n8n.py": "n8n, inside the n8n clients, which only BUILDS_N8N_CLIENTS build",
    "orchestration/confluence_rest.py": "Confluence",
    "orchestration/simulated_calls.py": "mock GitHub, in the sandbox stack",
    "orchestration/agents.py": "the agent runtime",
    "orchestration/simulation_driver.py": "the simulation gateway",
    "monitoring/langfuse_calls.py": "Langfuse, at the address in the settings",
    "monitoring/langfuse_traces.py": "Langfuse, at the address in the settings",
    "monitoring/traces.py": "Langfuse",
}
"""Each module outside BUILDS_N8N_CLIENTS that builds a raw HTTP client, and what it reaches. None
reaches n8n: N8nStarts, N8nWebhooks and N8nWaker take theirs from wiring.py. Teams posts build no
client: FlowPoster sends through the vetted transport wiring.py gives it (ADR 0063)."""


def writes_in(code: list[Parsed]) -> list[Mention]:
    return [
        m
        for parsed in code
        for m in mentions(parsed, WRITES | HELPERS, HELPERS)
        if (m.module, m.receiver) not in NOT_N8N
        and (m.called or VALUES.get((m.module, m.receiver or "")) != m.name)
    ]


def platform_writes(code: list[Parsed]) -> set[tuple[str, str, str]]:
    return {m.place for m in writes_in(code) if m.module not in NOT_THE_PLATFORMS}


def test_every_write_to_the_platform_s_n8n_is_classified():
    found = platform_writes(list(modules()))
    assert found - PATHS.keys() == set(), "a new write to the platform's n8n: classify it here"
    assert PATHS.keys() - found == set(), "a classified write is gone: take it out of the table"


def test_a_function_that_wraps_a_write_has_the_name_of_one():
    code = list(modules())
    assert hidden_wrappers(code, writes_in(code), WRITES | HELPERS, HELPERS) == set(), (
        "nothing scans its callers: give a method the name of the write it wraps, and add a plain "
        "function to HELPERS"
    )


def unnamed_in(client: ast.Module) -> set[str]:
    named = WRITES | READS | frozenset().union(*LEFT_OUT.values())
    methods = [f for c in client.body if isinstance(c, ast.ClassDef) for f in c.body]
    functions = [f for f in client.body if isinstance(f, ast.AsyncFunctionDef)]
    return {
        f.name
        for f in [*methods, *functions]
        if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and not f.name.startswith("_")
    } - named


def test_every_method_of_the_n8n_clients_is_named_as_a_write_or_a_read():
    assert unnamed_in(dict(modules())["orchestration/n8n.py"]) == set(), (
        "a new method on an n8n client: put it on WRITES if it changes n8n, or on READS"
    )


def test_each_object_and_value_left_out_is_still_there():
    used = {
        m
        for parsed in modules()
        if parsed[0] not in NOT_THE_PLATFORMS
        for m in mentions(parsed, WRITES | HELPERS, HELPERS)
    }
    gone = "nothing has it any more: take it off the list"
    assert NOT_N8N.keys() - {(m.module, m.receiver) for m in used} == set(), gone
    read = {((m.module, m.receiver), m.name) for m in used if not m.called}
    assert VALUES.items() - read == set(), gone


def test_a_change_or_a_fix_reaches_the_builder_only_through_its_deploy_s_steps():
    """A change's and a fix's way into the platform's n8n is their deploy (DG6): the builder's
    try_beside is the move, which writes the new version beside the live one and starts its test
    run, and put_tried_live is the turn on. Each is reached only through BuilderTries, which only
    BesideDeploys calls, from its move and its turn on, and only Deploys._step takes those steps,
    after an Approver's yes or with approval off at the press. Every use of those names counts,
    whatever it is called on, called or not."""
    assert _uses({"try_beside", "put_tried_live", "put_live"}) == {
        ("wiring.py", "BuilderTries.try_beside", "self._builder.try_beside"),
        ("wiring.py", "BuilderTries.put_live", "self._builder.put_tried_live"),
        ("builder/beside_deploys.py", "BesideDeploys.move", "self._tries.try_beside"),
        ("builder/beside_deploys.py", "BesideDeploys.turn_on", "self._tries.put_live"),
    }
    built = {"BuilderTries", "BesideDeploys"}
    assert {
        (m.module, m.name, m.called) for parsed in modules() for m in mentions(parsed, built, built)
    } == {("wiring.py", "BuilderTries", True), ("wiring.py", "BesideDeploys", True)}
    assert {use for use in _uses({"turn_on"}) if use[0].startswith("builder/")} == {
        ("builder/deploys.py", "Deploys._turn_on", "self._turns_on(deploy).turn_on"),
    }
    assert {use for use in _uses({"_move", "_turn_on"}) if use[0] == "builder/deploys.py"} == {
        ("builder/deploys.py", "Deploys._step", "self._move"),
        ("builder/deploys.py", "Deploys._step", "self._turn_on"),
    }


def test_only_deploy_to_live_s_steps_put_a_new_version_in_n8n():
    """A drafted workflow's move and a Planner layout's are the deploy's move step, and a
    change's or a fix's are its move beside the version in use and its turn on (DG6). The deploy
    takes them only once the press was approved or approval was off (builder/deploys.py,
    Deploys._step). Setting a Planner layout up writes nothing in the platform's n8n (DG5)."""
    assert {key for key, row in PATHS.items() if row.why == "deploy"} == {
        ("builder/deploys.py", "Deploys._move", "self._target(deploy).move"),
        ("builder/drafted_workflows.py", "DraftedWorkflows.move", "n8n.save_draft"),
        ("builder/drafted_workflows.py", "DraftedWorkflows._move_again", "n8n.change"),
        ("builder/planner_deploys.py", "PlannerDeploys.move", "n8n.save_draft"),
        ("builder/service.py", "Builder.try_beside", "self._n8n.put_back"),
        ("builder/service.py", "Builder.put_tried_live", "self._n8n.put_back"),
    }
    assert not [key for key in PATHS if key[1].startswith("Builder.create_agent_use_case")]
    assert {use for use in _uses({"_move"}) if use[0] == "builder/deploys.py"} == {
        ("builder/deploys.py", "Deploys._step", "self._move"),
    }
    assert _uses({"_move_again"}) == {
        ("builder/drafted_workflows.py", "DraftedWorkflows.move", "self._move_again"),
    }


def test_each_carry_path_records_through_carry():
    """DG7. A path that makes a new version from a deployed one writes its carried record through
    `carry`, in the function the row names, which is the path's own function or the one that
    calls it. No other function carries."""
    calls = _calls_by_function()
    carriers = {(module, row.by) for (module, _, _), row in PATHS.items() if row.by is not None}
    for (module, function, _), row in PATHS.items():
        if row.records != "carried":
            assert row.by is None, f"{function} names a carrier, so it records carried"
            continue
        assert row.by is not None, f"{function} records carried: name the function that carries"
        carried_in = calls[module, row.by]
        assert "carry" in carried_in, f"{row.by} must call carry"
        assert row.by == function or function.split(".")[-1] in carried_in, (
            f"{row.by} must be {function} or call it"
        )
    carrying = {
        key for key, called in calls.items() if "carry" in called and key[0] != "builder/deploys.py"
    }
    assert carrying == carriers, "a function carries that no row of PATHS names"


def _calls_by_function() -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for module, tree in modules():

        def visit(node: ast.AST, inside: tuple[str, ...], module: str = module) -> None:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inside = (*inside, node.name)
            if isinstance(node, ast.Call) and (name := _called_name(node)) is not None:
                found.setdefault((module, ".".join(inside)), set()).add(name)
            for child in ast.iter_child_nodes(node):
                visit(child, inside)

        visit(tree, ())
    return found


def _uses(names: set[str]) -> set[tuple[str, str, str]]:
    return {(m.module, m.inside, m.text) for parsed in modules() for m in mentions(parsed, names)}


def builds_n8n_clients(code: list[Parsed]) -> set[str]:
    return {m.module for parsed in code for m in mentions(parsed, N8N_CLIENTS, N8N_CLIENTS)}


def test_the_n8n_clients_are_built_only_where_the_platform_is_wired():
    code = list(modules())
    assert builds_n8n_clients(code) <= BUILDS_N8N_CLIENTS, (
        "an n8n client built elsewhere: build it in wiring.py"
    )
    assert _with_a_client(platform_sources()) - BUILDS_N8N_CLIENTS == HTTP_CLIENTS.keys(), (
        "a raw HTTP client built elsewhere: say what it reaches in HTTP_CLIENTS, and never n8n"
    )


def _with_a_client(sources: Mapping[str, str]) -> set[str]:
    """The modules that build an HTTP client or pass its class on. One that only makes a class from
    it builds nothing yet: the new class counts wherever it is used."""
    return {
        use.module for use in http_uses(sources) if use.through != "no client" and not use.defines
    }


QUIET = "from platform_api.request_cause import OutsideClient\nclass Quiet(OutsideClient): ...\n"


@pytest.mark.parametrize(
    "sources",
    [
        {"new.py": "import httpx\nhttpx.AsyncClient()"},
        {"new.py": "import httpx\nhttpx.Client()"},
        {"new.py": "from elsewhere import Client\nClient()"},
        {"new.py": "from platform_api.request_cause import OutsideClient\nOutsideClient()"},
        {"new.py": "from platform_api import request_cause\nrequest_cause.OutsideClient()"},
        {"new.py": "import httpx as hx\nhx.AsyncClient()"},
        {"new.py": "from httpx import AsyncClient as Http\nHttp()"},
        {"new.py": "from platform_api.request_cause import OutsideClient as Http\nHttp()"},
        {"new.py": "from platform_api.wiring import Http\nHttp()", "wiring.py": "Http = Client"},
        {"new.py": QUIET + "Quiet()"},
        {"new.py": "from platform_api import wiring\nwiring.Quiet()", "wiring.py": QUIET},
        {"new.py": "import httpx\nkeep(httpx.AsyncClient)"},
        {"new.py": "def route(http: Annotated[object, Depends(OutsideClient)]): ..."},
    ],
)
def test_a_client_is_seen_in_any_form(sources: dict[str, str]):
    assert "new.py" in _with_a_client(sources)


def _called_name(node: ast.Call) -> str | None:
    called = node.func
    if isinstance(called, ast.Name):
        return called.id
    return called.attr if isinstance(called, ast.Attribute) else None


def test_the_drift_check_never_keeps_a_change_made_in_n8n_as_a_version():
    """ADR 0058, decision 5: the versions sweep turns a workflow changed outside the platform
    off and marks it, and never adopts the change. No code makes a version published in n8n, or
    one whose settings changed there, and the sweep writes no version."""
    adopted = {"published_in_n8n", "settings_changed_in_n8n"}
    made = {
        (module, ast.unparse(node))
        for module, node in _nodes(ast.Call)
        if isinstance(node.func, ast.Name)
        and node.func.id == "Made"
        and any(isinstance(a, ast.Constant) and a.value in adopted for a in node.args)
    }
    assert made == set(), "a change made in n8n is never kept as a version"
    sweep = (ROOT / "builder/sweep.py").read_text()
    called = {
        ast.unparse(node.func) for node in ast.walk(ast.parse(sweep)) if isinstance(node, ast.Call)
    }
    assert called.isdisjoint({"add_version", "publish"})
    assert "INSERT INTO builder.use_case_versions" not in sweep
    assert {call for call in called if call.startswith("self._n8n.")} == {
        "self._n8n.look",
        "self._n8n.as_run",
        "self._n8n.go_off",
        "self._n8n.error_workflow_id",
        "self._n8n.recorded_error_workflow_id",
        "self._n8n.platform_project",
        "self._n8n.workflows_in",
    }, "the sweep only reads n8n and turns workflows off"


def test_one_method_of_the_n8n_client_changes_a_key_in_place():
    """The scan above finds a write by its method's name and reads past the client, so a second way
    to change a key in place would pass it. Only a key that holds a lent token may have one (ADR
    0071), so the client has the one method, whatever another is called."""
    source = (ROOT / "orchestration/n8n.py").read_text()
    assert _in_place(source) == {"N8nApi.replace_lent_token"}


@pytest.mark.parametrize(
    "line",
    [
        'await self._public("PATCH", f"/credentials/{key}", body)',
        'await self._http.patch(f"/api/v1/credentials/{key}", json=body)',
        'await self._rest("patch", path, body)',
        'await self._public("PUT", f"/credentials/{key}", body)',
        'await self._public(method, f"/credentials/{key}", body)',
        'await self._public(json=body, path=f"/credentials/{key}", method="PUT")',
        'm = "PATCH"; await self._public(m, path, body)',
        'await self._send(self._http, "PATCH", path, body)',
        'await self._send(self._http, m, f"/credentials/{key}", body)',
        'path = f"/credentials/{key}"; await self._public("PUT", path, body)',
        "await self._public(HTTPMethod.PATCH, path, body)",
        "send = self._http.patch; await send(path, json=body)",
    ],
)
def test_another_way_to_change_a_key_in_place_is_found_under_any_name(line: str):
    source = f"class N8nApi:\n    async def tidy(self, key, body):\n        {line}\n"
    assert _in_place(source) == {"N8nApi.tidy"}


def _in_place(source: str) -> set[str]:
    """Each function that names PATCH at all, or names a credential's address and either PUT or a
    method that isn't written out. A variable for the method or the address hides neither."""
    found: set[str] = set()

    def look(node: ast.AST, within: tuple[str, ...]) -> None:
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            within = (*within, node.name)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _changes_a_key(node):
            found.add(".".join(within))
        if "patch" in _methods_named([node]):
            found.add(".".join(within))
        for child in ast.iter_child_nodes(node):
            look(child, within)

    look(ast.parse(source), ())
    return found


def _changes_a_key(function: ast.AST) -> bool:
    nodes = list(ast.walk(function))
    texts = [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    if not any("/credentials" in text for text in texts):
        return False
    sent = [n for n in nodes if isinstance(n, ast.Call) and _called_name(n) in SENDERS]
    return "put" in _methods_named(nodes) or any(not _methods_named(ast.walk(n)) for n in sent)


SENDERS: Final = frozenset({"_public", "_rest", "_send", "request"})


def _methods_named(nodes: Iterable[ast.AST]) -> set[str]:
    """The HTTP methods written there, as text ("PATCH") or as a name (`http.patch`)."""
    words = {
        str(node.value if isinstance(node, ast.Constant) else node.attr).lower()
        for node in nodes
        if isinstance(node, ast.Constant | ast.Attribute)
    }
    return words & {"get", "post", "delete", "put", "patch"}


def _nodes[T: ast.AST](kind: type[T]) -> list[tuple[str, T]]:
    return [
        (module, n) for module, tree in modules() for n in ast.walk(tree) if isinstance(n, kind)
    ]
