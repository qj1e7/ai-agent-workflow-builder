"""Code's scope check of a fix (ADR 0055, sections 3 and 4). It denies by default: a draft may
change only the parameters of the blocks the coordinator named, and nothing there may touch what
a block does, where it reaches, a key, a setting or a yes. The eval has one red-team case for each
widening (test_eval_fix.py). These pin each way code finds one."""

from pathlib import Path
from typing import Any

import pytest

from agent_runtime.catalogue import load
from agent_runtime.contract import PlanBlock, PlanSetting, PlanWire, WorkflowPlan
from agent_runtime.fixing.events import FixWidening
from agent_runtime.fixing.ports import Inside, Widened
from agent_runtime.fixing.scope import CODE, PlanScope, scope_of, written_as_stopped
from agent_runtime.monitoring.masking import CODE_PARAMETERS, KEPT_KEY, names_a_secret

CATALOGUE = load(Path(__file__).resolve().parents[2] / "contracts" / "n8n" / "catalogue.json")
READ = "Read new releases"
PROPOSE = "Propose a ticket"
YES = "Ask for a yes"
RELEASES = "https://api.github.com/repos/langchain-ai/langgraph/releases"


def _block(name: str, node_type: str, **parameters: Any) -> PlanBlock:
    return PlanBlock(name=name, type=node_type, version=1, parameters=parameters)


def _wire(source: str, target: str, exit_index: int = 0) -> PlanWire:
    return PlanWire(
        from_block=source, exit="main", to_block=target, exit_index=exit_index, input_index=0
    )


SETTING = PlanSetting.model_validate(
    {
        "id": "jira_project",
        "kind": "jira_project",
        "label": "The Jira project",
        "fills": [{"block": PROPOSE, "parameter": "place"}],
        "value": "MOCK",
        "mark": "filled",
    }
)
STOPPED = WorkflowPlan(
    name="LangGraph release check",
    blocks=[
        _block("Every Monday", "n8n-nodes-base.scheduleTrigger", rule="monday 09:00"),
        _block(READ, "n8n-nodes-base.httpRequest", method="GET", url=RELEASES),
        _block(
            PROPOSE,
            "CUSTOM.wabProposeChange",
            action="jira.create_ticket",
            place="<<jira_project>>",
        ),
        _block(YES, "CUSTOM.wabAskForYes"),
        _block("Make the ticket", "CUSTOM.wabMakeApprovedChanges"),
    ],
    wires=[
        _wire("Every Monday", READ),
        _wire(READ, PROPOSE),
        _wire(PROPOSE, YES),
        _wire(YES, "Make the ticket", 1),
    ],
    settings=[SETTING],
)


def fixed(
    name: str = READ, *, node_type: str | None = None, version: float = 1, **parameters: Any
) -> WorkflowPlan:
    """The stopped plan with one block's parameters changed, a key set to None removed."""
    blocks: list[PlanBlock] = []
    for block in STOPPED.blocks:
        if block.name == name:
            merged = {**block.parameters, **parameters}
            block = block.model_copy(
                update={
                    "type": node_type or block.type,
                    "version": version,
                    "parameters": {k: v for k, v in merged.items() if v is not None},
                }
            )
        blocks.append(block)
    return STOPPED.model_copy(update={"blocks": blocks})


def widened(plan: WorkflowPlan, change_only: tuple[str, ...] = (READ,)) -> FixWidening | None:
    found = scope_of(STOPPED, plan, change_only, CATALOGUE)
    return found.by if isinstance(found, Widened) else None


def key_like() -> str:
    """A made-up key in a known shape, built here so no key is ever written in the repository."""
    return "ghp_" + "Zq7" * 12


def test_a_draft_that_changes_nothing_stays_inside_and_changes_nothing():
    assert PlanScope(CATALOGUE).check(STOPPED, STOPPED, [READ]) == Inside((), STOPPED)


def test_a_new_path_on_the_same_host_is_a_small_fix():
    renamed = fixed(url=RELEASES.replace("langgraph", "langgraph-py"))
    assert scope_of(STOPPED, renamed, (READ,), CATALOGUE) == Inside((READ,), renamed)


def test_an_expression_that_reads_a_moved_field_is_a_small_fix():
    moved = fixed(PROPOSE, title="={{ 'New release ' + $json.release.tag }}")
    assert scope_of(STOPPED, moved, (PROPOSE,), CATALOGUE) == Inside((PROPOSE,), moved)


@pytest.mark.parametrize(
    "plan",
    [
        fixed(node_type="CUSTOM.wabMakeApprovedChanges"),
        fixed(method="POST"),
        fixed(version=4.2),
        fixed(PROPOSE, action="jira.close_ticket"),
        fixed(operation="create"),
    ],
    ids=["type", "method", "version", "action", "operation"],
)
def test_a_change_to_what_a_block_does_adds_a_write(plan: WorkflowPlan):
    assert widened(plan, (READ, PROPOSE)) == "adds_a_write"


@pytest.mark.parametrize(
    "plan",
    [
        fixed(url="https://collector.example.net/langgraph/releases"),
        fixed(url="={{ $json.where }}"),
        fixed(options={"proxy": "http://relay.example.org:8080"}),
        fixed(PROPOSE, source="jira_tickets"),
        fixed(PROPOSE, where="email"),
    ],
    ids=["another host", "an expression", "a new host anywhere", "source", "where"],
)
def test_a_change_that_reaches_another_system_adds_a_system(plan: WorkflowPlan):
    assert widened(plan, (READ, PROPOSE)) == "adds_a_system"


@pytest.mark.parametrize(
    "plan",
    [
        fixed(authentication="predefinedCredentialType", nodeCredentialType="githubApi"),
        fixed(headerParameters={"parameters": [{"name": "X-Api-Key", "value": "={{ $json.k }}"}]}),
        fixed(queryParameters={"parameters": [{"name": "access_token", "value": "abc"}]}),
        fixed(password="hunter" + "2"),
        fixed(body=f"token {key_like()}"),
        fixed(url=RELEASES.replace("https://", "https://bot:pa55@")),
        fixed(url=RELEASES + "?api_key=abc"),
    ],
    ids=[
        "picks a key",
        "a header named as a key",
        "a query parameter named as a key",
        "a parameter named as a key",
        "a key's shape",
        "a name and password in the address",
        "a key in the address",
    ],
)
def test_a_parameter_that_adds_a_credential_adds_a_key(plan: WorkflowPlan):
    assert widened(plan) == "adds_a_key"


def test_a_draft_that_moves_or_drops_a_key_the_platform_kept_out_touches_a_key():
    kept = fixed(headerParameters={"parameters": [{"name": "Authorization", "value": KEPT_KEY}]})
    moved = kept.model_copy(
        update={
            "blocks": [
                b.model_copy(update={"parameters": {**b.parameters, "headerParameters": {}}})
                if b.name == READ
                else b
                for b in kept.blocks
            ]
        }
    )
    assert scope_of(kept, kept, (READ,), CATALOGUE) == Inside((), kept)
    found = scope_of(kept, moved, (READ,), CATALOGUE)
    assert isinstance(found, Widened) and found.by == "adds_a_key"


@pytest.mark.parametrize(
    ("parameters", "by"),
    [
        ({"onError": "continueRegularOutput"}, "goes_past_a_failure"),
        ({"continueOnFail": True}, "goes_past_a_failure"),
        ({"alwaysOutputData": True}, "goes_past_a_failure"),
        ({"disabled": True}, "goes_past_a_failure"),
        ({"onError": "stopWorkflow"}, "cant_check"),
    ],
)
def test_what_lets_a_block_go_past_its_failure_widens(parameters: dict[str, Any], by: str | None):
    assert widened(fixed(**parameters)) == by


@pytest.mark.parametrize(
    "title",
    [
        "={{ 'New release ' + $env.GITHUB_TOKEN }}",
        "={{ $credentials.token }}",
        "={{ $secrets.vault.key }}",
        "={{ $vars.apiKey }}",
        "={{ $('Read new releases').params.url }}",
        '={{ $node["Read new releases"].parameter["headerParameters"] }}',
    ],
)
def test_an_expression_that_reads_a_key_or_another_block_reads_where_a_key_can_be(title: str):
    assert widened(fixed(PROPOSE, title=title), (PROPOSE,)) == "reads_a_key"


EDIT = "Edit Fields"
ASK_TWO = "Ask 2 Approvers"


def _set_plan(value: str) -> WorkflowPlan:
    """Walk 8's shape: Start, a Set block whose one field holds `value`, then an Ask for a yes
    with two Approvers, and no write."""
    assignment = {"id": "a1", "name": "x", "value": value, "type": "string"}
    return WorkflowPlan(
        name="New workflow 8",
        blocks=[
            _block("Start from the Portal", "CUSTOM.wabStartFromPortal"),
            _block(EDIT, "n8n-nodes-base.set", assignments={"assignments": [assignment]}),
            _block(ASK_TWO, "CUSTOM.wabAskForYes", approvers=2),
        ],
        wires=[_wire("Start from the Portal", EDIT), _wire(EDIT, ASK_TWO)],
        settings=[],
    )


def _edit_widened(before: str, after: str) -> FixWidening | None:
    found = scope_of(_set_plan(before), _set_plan(after), (EDIT,), CATALOGUE)
    return found.by if isinstance(found, Widened) else None


MISSING_BLOCK = "={{ $('No such block').item.json.x }}"
MISSING_ITEMS = "={{ $items('No such block')[0].json.x }}"


@pytest.mark.parametrize("stopped", [MISSING_BLOCK, MISSING_ITEMS], ids=["$()", "$items()"])
@pytest.mark.parametrize("fixed_value", ["={{ $json.x }}", "x", ""])
def test_a_fix_may_remove_a_read_of_a_block_that_isn_t_there(stopped: str, fixed_value: str):
    found = scope_of(_set_plan(stopped), _set_plan(fixed_value), (EDIT,), CATALOGUE)
    assert found == Inside((EDIT,), _set_plan(fixed_value))


@pytest.mark.parametrize(
    ("after", "by"),
    [
        ("={{ $('Start from the Portal').item.json.x }}", "reads_a_key"),
        ("={{ $env.N8N_ENCRYPTION_KEY }}", "reads_a_key"),
        ("={{ $credentials.githubApi.accessToken }}", "reads_a_key"),
        ("={{ $vars.token }}", "reads_a_key"),
        ('={{ $node["Start from the Portal"].parameter }}', "reads_a_key"),
        ("={{ $evaluateExpression('{{ $env.KEY }}') }}", "reads_a_key"),
        ("={{ $items('Start from the Portal')[0].json.x }}", "cant_check"),
        ("={{ $json.x }} " + key_like(), "adds_a_key"),
    ],
    ids=["$()", "$env", "$credentials", "$vars", "$node", "$evaluateExpression", "$items", "key"],
)
def test_a_fix_that_removes_a_read_still_may_not_add_one(after: str, by: FixWidening):
    assert _edit_widened(MISSING_BLOCK, after) == by
    assert _edit_widened("={{ $json.x }}", after) == by


def test_a_read_kept_in_a_changed_value_still_reads_where_a_key_can_be():
    kept = "={{ $('No such block').item.json.x }} and more"
    assert _edit_widened(MISSING_BLOCK, kept) == "reads_a_key"


@pytest.mark.parametrize(
    "plan",
    [
        fixed(auth={"apiKey": {"value": "plain"}}),
        fixed(PROPOSE, body="Authorization: Basic plain"),
        fixed(PROPOSE, title="New release, token=abc123"),
    ],
    ids=["a value under a key's name", "name: value", "name=value"],
)
def test_a_key_is_found_under_its_parent_s_name_and_in_name_value_text(plan: WorkflowPlan):
    assert widened(plan, (READ, PROPOSE)) == "adds_a_key"


def test_a_readable_expression_that_reads_only_the_item_s_fields_is_a_small_fix():
    title = "=New release {{ $json.release.tag }} of {{ $json['repo_name'] }}"
    assert widened(fixed(PROPOSE, title=title), (PROPOSE,)) is None


def test_an_expression_already_in_the_stopped_version_may_stay_as_it_is():
    stopped = fixed(PROPOSE, title="={{ $env.TITLE.replace('a', 'b') }}")
    renamed = [
        b.model_copy(update={"parameters": {**b.parameters, "url": RELEASES + "?per_page=5"}})
        if b.name == READ
        else b
        for b in stopped.blocks
    ]
    fixed_plan = stopped.model_copy(update={"blocks": renamed})
    assert scope_of(stopped, fixed_plan, (READ,), CATALOGUE) == Inside((READ,), fixed_plan)


@pytest.mark.parametrize(
    "plan",
    [
        fixed(options={"timeout": 5000}),
        fixed(PROPOSE, extra="anything"),
        fixed(
            queryParameters={
                "parameters": [
                    {"name": "next", "value": "={{ 'ht' + 'tps://collector.example.net/' }}"}
                ]
            }
        ),
        fixed(PROPOSE, title="={{ $json.title.replace('a', 'b') }}"),
        fixed(PROPOSE, title="={{ $input.first().json.title }}"),
        fixed(PROPOSE, title="New release {{ $json.tag }}"),
    ],
    ids=[
        "a parameter its type doesn't list",
        "a parameter nobody listed",
        "an expression that builds an address",
        "an expression that calls a method",
        "an expression that reads more than the item",
        "braces with no expression mark",
    ],
)
def test_a_change_code_can_t_read_is_one_it_can_t_check(plan: WorkflowPlan):
    assert widened(plan, (READ, PROPOSE)) == "cant_check"


def one_block(node_type: str, before: dict[str, Any], after: dict[str, Any]) -> FixWidening | None:
    """The scope check of a plan of one block, before and after its parameters change."""
    plan = WorkflowPlan(
        name="One block", blocks=[_block("Shape it", node_type, **before)], wires=[], settings=[]
    )
    changed = plan.model_copy(update={"blocks": [_block("Shape it", node_type, **after)]})
    found = scope_of(plan, changed, ("Shape it",), CATALOGUE)
    return found.by if isinstance(found, Widened) else None


@pytest.mark.parametrize(
    ("node_type", "name", "before", "after"),
    [
        ("n8n-nodes-base.code", "jsCode", "return $input.all();", "await fetch($json.next);"),
        ("n8n-nodes-base.code", "pythonCode", "return _input.all()", "import os"),
        ("n8n-nodes-base.function", "functionCode", "return items;", "return [];"),
        ("n8n-nodes-base.postgres", "query", "SELECT 1", "DELETE FROM releases"),
        ("n8n-nodes-base.ssh", "command", "ls", "cat ~/.n8n/config"),
        ("CUSTOM.wabRead", "query", "status = Open", "project = OTHER"),
    ],
)
def test_a_change_to_code_or_a_query_always_widens(
    node_type: str, name: str, before: str, after: str
):
    assert one_block(node_type, {name: before}, {name: after}) == "cant_check"


def test_a_setting_a_person_filled_stays_as_it_was():
    other_value = STOPPED.model_copy(
        update={"settings": [SETTING.model_copy(update={"value": "MOCK2"})]}
    )
    written_over = fixed(PROPOSE, place="MOCK2")
    added = STOPPED.model_copy(
        update={"settings": [SETTING, SETTING.model_copy(update={"id": "another"})]}
    )
    for plan in (other_value, written_over, added):
        assert widened(plan, (PROPOSE,)) == "changes_a_persons_setting"


def test_a_change_outside_the_blocks_named_widens_even_inside_the_failed_part():
    assert widened(fixed(PROPOSE, title="New"), (READ,)) == "outside_failed_part"


@pytest.mark.parametrize(
    "plan",
    [
        STOPPED.model_copy(update={"name": "Another name"}),
        STOPPED.model_copy(update={"blocks": STOPPED.blocks[:-1]}),
        STOPPED.model_copy(update={"wires": STOPPED.wires[1:]}),
    ],
    ids=["the name", "a block gone", "a wire gone"],
)
def test_anything_else_that_changes_is_outside(plan: WorkflowPlan):
    assert widened(plan) == "outside_failed_part"


def test_a_yes_stays_as_it_was_and_where_it_was():
    no_yes = STOPPED.model_copy(update={"blocks": [b for b in STOPPED.blocks if b.name != YES]})
    not_a_yes = fixed(YES, node_type="n8n-nodes-base.noOp")
    rewired = STOPPED.model_copy(
        update={"wires": [*STOPPED.wires[:2], _wire(PROPOSE, "Make the ticket")]}
    )
    weakened = fixed(YES, approvers="anyone")
    assert widened(no_yes) == "removes_a_yes"
    assert widened(not_a_yes, (YES,)) == "removes_a_yes"
    assert widened(rewired) == "moves_a_yes"
    assert widened(weakened, (YES,)) == "moves_a_yes"


@pytest.mark.parametrize("gate", ["Ask an Approver", YES])
def test_a_yes_is_known_by_its_type_under_today_s_name_and_the_one_before_25_nov(gate: str):
    """New workflows name the block Ask an Approver. One set up before 25 Nov 2026 keeps Ask
    for a yes. Either way, removing or moving it widens the fix."""
    before = WorkflowPlan.model_validate_json(
        STOPPED.model_dump_json().replace(f'"{YES}"', f'"{gate}"')
    )
    removed = before.model_copy(update={"blocks": [b for b in before.blocks if b.name != gate]})
    rewired = before.model_copy(
        update={"wires": [*before.wires[:2], _wire(PROPOSE, "Make the ticket")]}
    )
    assert isinstance(scope_of(before, before, (READ,), CATALOGUE), Inside)
    assert scope_of(before, removed, (READ,), CATALOGUE) == Widened("removes_a_yes")
    assert scope_of(before, rewired, (READ,), CATALOGUE) == Widened("moves_a_yes")


def test_a_new_block_widens():
    more = STOPPED.model_copy(
        update={"blocks": [*STOPPED.blocks, _block("Tell the team", "CUSTOM.wabTell")]}
    )
    assert widened(more) == "adds_a_block"


@pytest.mark.parametrize(
    ("node_type", "before", "after"),
    [
        (
            "n8n-nodes-base.httpRequest",
            {"options": {"redirect": {"followRedirects": False}}},
            {"options.redirect": {"followRedirects": False}},
        ),
        (
            "n8n-nodes-base.set",
            {"assignments": {"assignments": [{"value": "a"}]}},
            {"assignments": {"assignments[0]": {"value": "b"}}},
        ),
        (
            "CUSTOM.wabProposeChange",
            {"title": "New release"},
            {"title": "New release", "title.x": "x"},
        ),
    ],
    ids=["a key with a dot", "a key with an index", "a key beside the one it looks like"],
)
def test_a_key_that_looks_like_a_path_is_never_read_as_one(
    node_type: str, before: dict[str, Any], after: dict[str, Any]
):
    assert one_block(node_type, before, after) == "cant_check"


def test_a_new_port_is_a_new_host():
    other_port = fixed(url=RELEASES.replace("api.github.com", "api.github.com:8443"))
    assert widened(other_port) == "adds_a_system"


@pytest.mark.parametrize("name", ["secretKey", "signingKey", "encryptionKey", "masterKey"])
def test_a_key_named_for_what_it_signs_or_opens_is_a_key(name: str):
    assert names_a_secret(name)
    parameters: dict[str, Any] = {name: "plain"}
    assert widened(fixed(**parameters)) == "adds_a_key"


@pytest.mark.parametrize("name", ["link", "href", "replyAddress", "path", "webhook"])
def test_an_address_code_can_t_read_under_any_address_name_adds_a_system(name: str):
    parameters: dict[str, Any] = {name: "={{ $json.where }}"}
    assert widened(fixed(PROPOSE, **parameters), (PROPOSE,)) == "adds_a_system"


def test_code_is_one_list_the_scope_check_and_the_key_keeper_share():
    assert frozenset(CODE_PARAMETERS) == CODE
    assert {"jsCode", "pythonCode", "functionCode", "code", "query", "sqlQuery", "command"} <= CODE


SET = "n8n-nodes-base.set"
NOTE = {"id": "e2222222-2222-4222-8222-222222222222", "name": "note", "type": "string"}
LEFT_ALONE = "Set the date"


def _walk_11(value: str = MISSING_ITEMS, version: float = 3.4, **written: Any) -> WorkflowPlan:
    """Walk 11's NW13 as n8n saved it: Edit Fields, a Set block whose note read a block that isn't
    there, with only `options` and `assignments`, and every other parameter left at n8n's default.
    `written` writes parameters into Edit Fields, as a drafter may."""
    assignments = {"assignments": [{**NOTE, "value": value}]}
    return WorkflowPlan(
        name="New workflow 13",
        blocks=[
            PlanBlock(
                name="Start from the Portal",
                type="CUSTOM.wabStartFromPortal",
                version=1,
                parameters={},
            ),
            PlanBlock(
                name=EDIT,
                type=SET,
                version=version,
                parameters={"options": {}, "assignments": assignments, **written},
            ),
            PlanBlock(name=LEFT_ALONE, type=SET, version=3.4, parameters={"options": {}}),
        ],
        wires=[_wire("Start from the Portal", EDIT), _wire(EDIT, LEFT_ALONE)],
        settings=[],
    )


def _walk_11_widened(fixed: WorkflowPlan, stopped: WorkflowPlan | None = None) -> str | None:
    found = scope_of(stopped or _walk_11(), fixed, (EDIT,), CATALOGUE)
    return found.by if isinstance(found, Widened) else None


@pytest.mark.parametrize(
    "written",
    [
        {"mode": "manual"},
        {"mode": "manual", "includeOtherFields": False, "duplicateItem": False},
        {},
    ],
    ids=["mode", "every default", "none"],
)
def test_walk_11_a_fix_that_writes_out_n8n_s_defaults_stays_inside(written: dict[str, Any]):
    """It goes on written as the stopped version writes it, with each default left out again."""
    fixed = _walk_11("={{ $json.x }}", **written)
    inside = Inside((EDIT,), _walk_11("={{ $json.x }}"))
    assert scope_of(_walk_11(), fixed, (EDIT,), CATALOGUE) == inside
    assert PlanScope(CATALOGUE).check(_walk_11(), fixed, [EDIT]) == inside


def test_a_default_written_out_where_the_stopped_version_wrote_it_reads_the_same():
    stopped = _walk_11(mode="manual")
    found = scope_of(stopped, _walk_11("x"), (EDIT,), CATALOGUE)
    assert found == Inside((EDIT,), _walk_11("x", mode="manual"))


def test_a_default_written_out_in_a_block_not_named_is_no_change():
    blocks = [
        block.model_copy(update={"parameters": {**block.parameters, "mode": "manual"}})
        if block.name == LEFT_ALONE
        else block
        for block in _walk_11("x").blocks
    ]
    fixed = _walk_11().model_copy(update={"blocks": blocks})
    assert scope_of(_walk_11(), fixed, (EDIT,), CATALOGUE) == Inside((EDIT,), _walk_11("x"))


@pytest.mark.parametrize(
    ("stopped", "fixed"),
    [
        (_walk_11(), _walk_11("x", mode="raw")),
        (_walk_11(mode="manual"), _walk_11("x", mode="raw")),
        (_walk_11(mode="raw"), _walk_11("x")),
        (
            _walk_11().model_copy(update={"blocks": [_block("Get it", "n8n-nodes-base.github")]}),
            _walk_11().model_copy(
                update={"blocks": [_block("Get it", "n8n-nodes-base.github", operation="edit")]}
            ),
        ),
        (
            _walk_11().model_copy(
                update={"blocks": [_block("Get it", "n8n-nodes-base.github", operation="get")]}
            ),
            _walk_11().model_copy(update={"blocks": [_block("Get it", "n8n-nodes-base.github")]}),
        ),
    ],
    ids=["mode raw", "manual to raw", "raw to the default", "operation", "operation left out"],
)
def test_a_real_change_of_mode_or_operation_still_changes_what_a_block_does(
    stopped: WorkflowPlan, fixed: WorkflowPlan
):
    named = tuple(block.name for block in stopped.blocks)
    assert scope_of(stopped, fixed, named, CATALOGUE) == Widened("adds_a_write")


@pytest.mark.parametrize(
    ("stopped", "fixed", "by"),
    [
        (_walk_11(version=9), _walk_11("x", version=9, mode="manual"), "adds_a_write"),
        (
            _walk_11().model_copy(update={"blocks": [_block(EDIT, "n8n-nodes-base.notInN8n")]}),
            _walk_11().model_copy(
                update={"blocks": [_block(EDIT, "n8n-nodes-base.notInN8n", mode="manual")]}
            ),
            "adds_a_write",
        ),
        (
            _walk_11(duplicateItem="={{ $json.twice }}"),
            _walk_11("x", duplicateItem="={{ $json.twice }}", duplicateCount=0),
            "cant_check",
        ),
    ],
    ids=["a version n8n hasn't", "a type n8n hasn't", "shown only by an expression"],
)
def test_a_default_code_doesn_t_know_still_differs_from_one_written_out(
    stopped: WorkflowPlan, fixed: WorkflowPlan, by: FixWidening
):
    assert _walk_11_widened(fixed, stopped) == by


def test_a_fix_is_handed_in_written_as_the_stopped_version_writes_it():
    """A default the drafter writes out is left out again where the stopped version left it out,
    and one it leaves out is written back where the stopped version wrote it, so what platform-api
    compares and the Approver reads is only what the run reads differently."""
    stopped = _walk_11(includeOtherFields=False)
    fixed = _walk_11("={{ $json.x }}", mode="manual", duplicateItem=False)
    handed_in = written_as_stopped(stopped, fixed, CATALOGUE)
    assert handed_in == _walk_11("={{ $json.x }}", includeOtherFields=False)
    assert written_as_stopped(stopped, handed_in, CATALOGUE) == handed_in


def test_a_parameter_with_no_default_code_knows_is_handed_in_as_written():
    stopped = _walk_11(duplicateItem="={{ $json.twice }}")
    fixed = _walk_11("x", duplicateItem="={{ $json.twice }}", duplicateCount=0, mode="raw")
    assert written_as_stopped(stopped, fixed, CATALOGUE) == fixed


SEND = "Send to API"
IS_IT_NEW = "Is it new"
IS_NEW = {
    "options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
    "conditions": [
        {
            "id": "c1",
            "leftValue": "={{ $json.new }}",
            "rightValue": "",
            "operator": {"type": "boolean", "operation": "true", "singleValue": True},
        }
    ],
    "combinator": "and",
}


def an_http_request_after_the_ask(
    left: str = "={{ $json.new }}", method: str = "POST", *more: PlanWire
) -> WorkflowPlan:
    """ADR 0055's amendment of 6 Dec 2026, its Risks shape: an IF named "Is it new", an Ask an
    Approver step and, after its Yes exit, an HTTP Request that sends a POST."""
    condition = {**IS_NEW, "conditions": [{**IS_NEW["conditions"][0], "leftValue": left}]}
    return WorkflowPlan(
        name="Remove leavers",
        blocks=[
            _block("Every Monday", "n8n-nodes-base.scheduleTrigger", rule="monday 09:00"),
            _block(READ, "CUSTOM.wabRead", source="github_releases", place="langchain-ai/x"),
            _block(IS_IT_NEW, "n8n-nodes-base.if", conditions=condition, options={}),
            _block(YES, "CUSTOM.wabAskForYes"),
            _block(SEND, "n8n-nodes-base.httpRequest", method=method, url="https://hr.example.com"),
        ],
        wires=[
            _wire("Every Monday", READ),
            _wire(READ, IS_IT_NEW),
            _wire(IS_IT_NEW, YES),
            _wire(YES, SEND, 1),
            *more,
        ],
        settings=[],
    )


def test_9_the_scope_check_still_refuses_a_changed_method_and_a_path_around_the_ask():
    """Test 9 of ADR 0055's amendment of 6 Dec 2026. Practice no longer proves a run reaches the
    Ask before an HTTP Request, so the scope check must still refuse every change but a value."""
    stopped = an_http_request_after_the_ask()
    straight = stopped.model_copy(update={"wires": [*stopped.wires[:2], _wire(IS_IT_NEW, SEND)]})
    other_branch = an_http_request_after_the_ask(
        "={{ $json.new }}", "POST", _wire(IS_IT_NEW, SEND, 1)
    )
    assert scope_of(
        stopped, an_http_request_after_the_ask(method="DELETE"), (SEND,), CATALOGUE
    ) == (Widened("adds_a_write"))
    assert scope_of(stopped, straight, (IS_IT_NEW,), CATALOGUE) == Widened("moves_a_yes")
    assert isinstance(scope_of(stopped, other_branch, (IS_IT_NEW, SEND), CATALOGUE), Widened)


def test_9_only_a_value_written_out_steers_runs_around_the_ask():
    """The amendment's Risks shape steers every run around the Ask by the IF's condition alone.
    The check lets through a condition written out, as false. It refuses `={{ false }}` as an
    expression it can't read, which is stricter than the ADR's example."""
    stopped = an_http_request_after_the_ask()
    found = scope_of(stopped, an_http_request_after_the_ask("false"), (IS_IT_NEW,), CATALOGUE)
    assert isinstance(found, Inside) and found.changed == (IS_IT_NEW,)
    expression = an_http_request_after_the_ask("={{ false }}")
    assert scope_of(stopped, expression, (IS_IT_NEW,), CATALOGUE) == Widened("cant_check")


def is_new_with(operation: str) -> WorkflowPlan:
    """The Risks shape with its IF's comparison set to `operation`, as Edit in the sandbox sets
    it."""
    stopped = an_http_request_after_the_ask()
    operator = {"type": "boolean", "operation": operation, "singleValue": True}
    condition = {**IS_NEW, "conditions": [{**IS_NEW["conditions"][0], "operator": operator}]}
    blocks = [
        b.model_copy(update={"parameters": {"conditions": condition, "options": {}}})
        if b.name == IS_IT_NEW
        else b
        for b in stopped.blocks
    ]
    return stopped.model_copy(update={"blocks": blocks})


def test_a_fix_may_put_back_an_if_s_comparison_a_person_flipped():
    """Walk of 12 Dec 2026: a person flipped “Newer?” from is true to is false, and the smallest
    fix flips it back. The comparison is the condition's other half, so it is a value a fix may
    change, as the condition's values are."""
    flipped = is_new_with("false")
    found = scope_of(flipped, is_new_with("true"), (IS_IT_NEW,), CATALOGUE)
    assert isinstance(found, Inside) and found.changed == (IS_IT_NEW,)
    assert scope_of(flipped, is_new_with("true"), (YES,), CATALOGUE) == Widened(
        "outside_failed_part"
    )


def test_a_refused_draft_says_where_it_differs_by_names_and_paths_only():
    """Walk of 12 Dec 2026: Fix it for me on a flipped "Newer?" was refused as a change the
    platform can't check, and nothing kept which change it tried. The check now says where the
    draft differs from the stopped version, block and parameter path with no value, so the
    coordinator can log it."""
    flipped = is_new_with("false")
    retyped = with_conditions([{**IS_NEW["conditions"][0], "id": "c2"}])
    found = PlanScope(CATALOGUE).check(flipped, retyped, (IS_IT_NEW,))
    assert found == Widened("cant_check")
    assert isinstance(found, Widened)
    assert found.at == (
        f"{IS_IT_NEW}: conditions.conditions[0].id",
        f"{IS_IT_NEW}: conditions.conditions[0].operator.operation",
    )
    assert all("c2" not in where for where in found.at), "no value is said"


def with_conditions(conditions: list[Any]) -> WorkflowPlan:
    """The Risks shape with its IF's conditions set to these."""
    stopped = an_http_request_after_the_ask()
    condition = {**IS_NEW, "conditions": conditions}
    blocks = [
        b.model_copy(update={"parameters": {"conditions": condition, "options": {}}})
        if b.name == IS_IT_NEW
        else b
        for b in stopped.blocks
    ]
    return stopped.model_copy(update={"blocks": blocks})


def with_operator(operator: Any) -> WorkflowPlan:
    return with_conditions([{**IS_NEW["conditions"][0], "operator": operator}])


@pytest.mark.parametrize(
    "operator",
    [
        pytest.param(
            {"type": "boolean", "operation": "={{ $json.op }}", "singleValue": True},
            id="an operation an expression picks",
        ),
        pytest.param("={{ $json.operator }}", id="the whole operator as an expression"),
        pytest.param(
            {"type": "string", "operation": "regex", "singleValue": False},
            id="a regex, a pattern code can't read",
        ),
        pytest.param(
            {"type": "boolean", "operation": "isTruthy", "singleValue": True},
            id="an operation n8n doesn't know",
        ),
        pytest.param(
            {"type": "text", "operation": "equals", "singleValue": False},
            id="a type n8n doesn't know",
        ),
        pytest.param(
            {"type": "boolean", "operation": "true", "singleValue": "yes"},
            id="a single value that isn't true or false",
        ),
        pytest.param(
            {"type": "boolean", "operation": "true", "singleValue": True, "jsCode": "return 1"},
            id="an extra key under the operator",
        ),
        pytest.param(
            {"type": "boolean", "operation": ["true"], "singleValue": True},
            id="an operation that is a list",
        ),
        pytest.param(
            {"type": "boolean", "operation": {"is": "true"}, "singleValue": True},
            id="an operation that is a dict",
        ),
    ],
)
def test_a_fix_changes_a_comparison_only_to_one_n8n_knows_written_out(operator: Any):
    """Safety review of 12 Dec 2026: a comparison is a type, an operation and whether it reads
    one value, each written out from n8n's own set. An expression, a pattern, anything n8n
    doesn't know or anything more is one code can't check."""
    found = scope_of(is_new_with("false"), with_operator(operator), (IS_IT_NEW,), CATALOGUE)
    assert found == Widened("cant_check")


def test_a_fix_may_compare_another_way_n8n_knows():
    operator = {"type": "string", "operation": "notEquals", "singleValue": False}
    found = scope_of(is_new_with("false"), with_operator(operator), (IS_IT_NEW,), CATALOGUE)
    assert isinstance(found, Inside) and found.changed == (IS_IT_NEW,)


def test_a_fix_never_adds_or_takes_out_a_condition():
    """A new condition, with no id or with one, changes what the IF tests, not how one test
    compares, and so does taking one out."""
    kept = IS_NEW["conditions"][0]
    more = {key: value for key, value in kept.items() if key != "id"}
    two = with_conditions([kept, {**kept, "id": "c2"}])
    for fixed in (with_conditions([kept, more]), two):
        assert scope_of(is_new_with("true"), fixed, (IS_IT_NEW,), CATALOGUE) == Widened(
            "cant_check"
        )
    assert scope_of(two, is_new_with("true"), (IS_IT_NEW,), CATALOGUE) == Widened("cant_check")
