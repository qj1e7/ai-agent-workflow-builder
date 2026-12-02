"""Runs the spike's cases through the eval runner. From agent-runtime, with the gateway's
settings in the shell:

    EVAL_JOBS=gate_cases GATEWAY_MODELS=claude-haiku-5-5 \
      uv run --locked --no-dev --group evals python ../docs/evidence/2026-12-02-drafter-anything-spike/drive.py out.json

`gate_cases` asks the Planner, as Home does. `draft_cases` calls the workflow drafter directly."""

import json
import sys
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import evals.runner as runner
from evals.anything import ANYTHING
from evals.jobs import Case, Job
from evals.workflow_draft import WORKFLOW_DRAFT

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class SpikeJob(Job[Any]):
    def cases(self) -> list[Case]:
        rows = json.loads((HERE / f"{self.name}.json").read_text())
        return [self.case_type.model_validate(row) for row in rows]


def spike(job: Job[Any], name: str) -> SpikeJob:
    return SpikeJob(**{f.name: getattr(job, f.name) for f in fields(job)} | {"name": name})


JOBS = (spike(ANYTHING, "gate_cases"), spike(WORKFLOW_DRAFT, "draft_cases"))

if __name__ == "__main__":
    runner.JOBS = (*runner.JOBS, *JOBS)
    sys.exit(runner.main(Path(sys.argv[1])))
