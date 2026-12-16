import json
from pathlib import Path
from typing import Any, cast

from platform_api.builder.cards import VERSION_CHECKER, VERSION_CHECKER_ID
from platform_api.builder.explain import to_smooth
from platform_api.builder.workflow_report import SetUp, Team, workflow_report
from platform_api.orchestration import TYPE_OF, CodeWording, KnownOptions, made_key
from platform_api.shared import TEAM_TIME_ZONE
from platform_api.wire import WireModel

GOLDEN = Path(__file__).parents[3] / "tests" / "golden" / "n8n"
ERROR_WORKFLOW = "wfErrorReporter01"
ZONE = TEAM_TIME_ZONE.key
PAT = "jiraSoftwareServerPatApi"
SLACK_KEY = "wab-slack-send"
JIRA_KEY = "wab-jira-read"
CARDS = {VERSION_CHECKER_ID: VERSION_CHECKER}
KNOWN = KnownOptions(
    frozenset({VERSION_CHECKER_ID}),
    {"jira.create_ticket": frozenset({"MOCK", "WEB"})},
    {VERSION_CHECKER_ID: {"GitHub repository": None, "Jira project": frozenset({"MOCK", "WEB"})}},
    {SLACK_KEY: made_key("slack", "slackApi", True), JIRA_KEY: made_key("jira", PAT, True)},
)
TODAY = Team(ERROR_WORKFLOW, ZONE, KNOWN, tell_flow=True)


def explain_fixtures() -> dict[str, WireModel]:
    """What code asks the AI model to smooth for each golden n8n workflow, and for one whose Ask
    an Approver step has a number of records, which the runtime's smoothing is tested against. The
    set-up approval smooths a report the same way."""
    asked: dict[str, WireModel] = {}
    for path in sorted(GOLDEN.glob("*.json")):
        document: object = json.loads(path.read_text())
        if not isinstance(document, dict):
            continue
        golden = cast(dict[str, Any], document)
        asked[f"builder/explain-wording.{path.stem}.json"] = _smoothing(golden)
        steps = [n for n in golden["nodes"] if n["type"] == TYPE_OF["ask"]]
        if steps:
            for step in steps:
                step["parameters"]["askAbove"] = 20
            asked[f"builder/explain-wording.{path.stem}-above-20.json"] = _smoothing(golden)
    return asked


def _smoothing(document: dict[str, Any]) -> CodeWording:
    smoothing = to_smooth(workflow_report(SetUp("planner", document, CARDS), TODAY))
    assert isinstance(smoothing, CodeWording)
    return smoothing
