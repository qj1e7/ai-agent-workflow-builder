"""A block's type, such as n8n-nodes-base.code, is n8n's own name for it, not words a person reads
(walk 9, m8). A sentence that reaches a person names the block by its own name or by
`plain_type`. This reads every f-string in the package and refuses one that puts a raw type into
its text."""

import ast
from pathlib import Path

import platform_api
from platform_api.orchestration.n8n_blocks import plain_type

PACKAGE = Path(platform_api.__file__).parent
TYPE_NAMES = ("node_type", "block_type", "block.type")
NOT_FOR_PEOPLE = {
    "n8n_guard.py": "a probe's label in a log",
    "orchestration/reach.py": "a set member the code compares, never shown",
    "orchestration/workflows.py": "a rule finding the retired shared engine kept for its tests",
    "builder/layout.py": "a ValueError for a developer",
}


def raw_types(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        f"{path.relative_to(PACKAGE).as_posix()}:{node.lineno}"
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for part in node.values
        if isinstance(part, ast.FormattedValue) and ast.unparse(part.value) in TYPE_NAMES
    ]


def test_no_sentence_puts_a_raw_block_type_in_front_of_a_person() -> None:
    modules = [
        p
        for p in PACKAGE.rglob("*.py")
        if "migrations" not in p.parts and p.relative_to(PACKAGE).as_posix() not in NOT_FOR_PEOPLE
    ]
    assert len(modules) > 100
    assert [line for path in sorted(modules) for line in raw_types(path)] == []


def test_a_type_reads_in_plain_words() -> None:
    assert plain_type("n8n-nodes-base.code") == "Code"
    assert plain_type("n8n-nodes-base.httpRequest") == "HTTP Request", "n8n's own name for it"
    assert plain_type("n8n-nodes-base.scheduleTrigger") == "Schedule Trigger"
    assert plain_type("@n8n/n8n-nodes-langchain.toolWorkflow") == "Call n8n Workflow Tool"
    assert "." not in plain_type("n8n-nodes-base.executeCommand")


def test_a_type_the_catalogue_does_not_know_keeps_the_camel_case_split() -> None:
    assert plain_type("n8n-nodes-base.someNewBlock") == "Some new block"
    assert plain_type("n8n-nodes-base.someNewBlockTrigger") == "Some new block"
