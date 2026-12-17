"""The download of who approved what, for an auditor (ADR 0070, building order 5).

Only an Admin may take it. No screen shows everyone's decisions to anyone else, and a person reads
only their own past ones (decisions_http.py), so this whole history goes to the role that already
owns the approval control, the People list and their emails."""

import asyncio
from datetime import date
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from platform_api.auth import SIGNED_IN, CurrentPrincipal
from platform_api.orchestration.decision_csv import csv_of, file_name
from platform_api.orchestration.decision_records import MOST_ROWS, DecisionRecords
from platform_api.shared import may_change_settings
from platform_api.wire import error_response

router = APIRouter()

ONLY_ADMINS: Final = "Only an Admin can download who approved what."
NOT_A_RANGE: Final = "Pick a From date that is on or before the To date."
FIRST_DAY, LAST_DAY = date(2000, 1, 1), date(2999, 12, 31)


def current_decision_records(request: Request) -> DecisionRecords:
    records: DecisionRecords = request.app.state.decision_records
    return records


@router.get(
    "/api/v1/settings/approval/records",
    tags=["settings"],
    description="Who approved what, as a CSV file for an auditor (ADR 0070): each deploy, each Ask "
    "an Approver step in a run and each setting a second Admin confirms, with the ones nobody "
    "answered and the ones that asked nobody. Both days are included, in the team's time zone. "
    f"The file holds at most {MOST_ROWS:,} rows, and its last line says when it stopped there. "
    "Only an Admin downloads it, and the settings history names who did.",
    response_class=Response,
    responses={
        **SIGNED_IN,
        200: {
            "description": "The file",
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
        },
        403: error_response(
            "Only an Admin can download it, the person is not on the People list, or Act as was "
            "refused"
        ),
        422: error_response("The two days are not a range"),
    },
)
async def download_decision_records(
    principal: CurrentPrincipal,
    records: Annotated[DecisionRecords, Depends(current_decision_records)],
    first: Annotated[date, Query(alias="from", description="The first day, as 2026-09-17.")],
    last: Annotated[date, Query(alias="to", description="The last day, as 2026-12-17.")],
) -> Response:
    if not may_change_settings(principal.roles):
        raise HTTPException(status_code=403, detail=ONLY_ADMINS)
    if not FIRST_DAY <= first <= last <= LAST_DAY:
        raise HTTPException(status_code=422, detail=NOT_A_RANGE)
    found = await records.download(principal, first, last)
    return Response(
        await asyncio.to_thread(csv_of, found),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{file_name(found)}"',
            "Cache-Control": "no-store",
        },
    )
