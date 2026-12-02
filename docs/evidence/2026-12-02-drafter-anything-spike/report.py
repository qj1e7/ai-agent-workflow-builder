"""Lays out, grades and reports each drafted workflow in a spike results file with the platform's
own code, as the draft card and the approval page show it. From platform-api:

    uv run --locked python ../docs/evidence/2026-12-02-drafter-anything-spike/report.py out/draft-a.json

It writes `<results>.reports.md` beside the results file."""

import json
import sys
from pathlib import Path

from platform_api.builder.drafted_settings import Source, settings_of
from platform_api.builder.drafted_workflows import report_settings
from platform_api.builder.explain import view_of
from platform_api.builder.layout import DraftedLayout, lay_out_drafted
from platform_api.builder.workflow_report import Drafted, Team, workflow_report
from platform_api.orchestration import KnownOptions, WorkflowPlan, add_yes, attach_keys
from platform_api.shared import TEAM_TIME_ZONE, UserId

ZONE = TEAM_TIME_ZONE.key
ERROR_WORKFLOW = "wfErrorReporter01"
USE_CASE_ID = "uc_spike"
CAROL = UserId("carol")
KNOWN = KnownOptions(
    frozenset(),
    {
        "github_releases": frozenset({"langchain-ai/langgraph"}),
        "confluence_page": frozenset({"Team Contacts", "Release notes"}),
    },
    {"jira.create_ticket": frozenset({"OPS", "SUP"})},
    {},
    {},
)


def report_of(plan: WorkflowPlan) -> dict[str, object]:
    laid = lay_out_drafted(
        DraftedLayout(USE_CASE_ID, f"https://portal.example/workflows/{USE_CASE_ID}", plan,
                      ERROR_WORKFLOW, ZONE),
        {s.id: s.value for s in plan.settings if s.value is not None},
    )
    document = attach_keys(add_yes(laid, USE_CASE_ID).document, KNOWN.keys)
    sources = {s.id: Source(str(s.value), "words", CAROL) for s in plan.settings if s.mark == "filled"}
    settings = settings_of(plan, sources)
    report = workflow_report(
        Drafted(document, {}, report_settings(settings, CAROL, {CAROL: "Carol"})),
        Team(ERROR_WORKFLOW, ZONE, KNOWN),
    )
    return view_of(report, USE_CASE_ID, plan.name).model_dump(mode="json")


def main(results: Path) -> None:
    file = json.loads(results.read_text())
    lines = [f"# Workflow reports for {results.name}", ""]
    for row in file["results"]:
        for outcome in row["outcomes"]:
            answer = json.loads(outcome["answer"])
            lines += [f"## {row['job']} / {outcome['case']}: {answer.get('status')}", ""]
            if answer.get("status") != "drafted":
                lines += ["```json", json.dumps(answer, indent=1)[:3000], "```", ""]
                continue
            plan = WorkflowPlan.model_validate(answer["plan"])
            lines += ["Blocks: " + ", ".join(f"{b.name} ({b.type})" for b in plan.blocks), ""]
            try:
                view = report_of(plan)
            except Exception as error:  # A spike records the failure and goes on.
                lines += [f"Report failed: {type(error).__name__}: {error}", ""]
                continue
            lines += ["```json", json.dumps(view, indent=1), "```", ""]
    out = results.with_suffix(".reports.md")
    out.write_text("\n".join(lines))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
