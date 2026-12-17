"""Finds and deletes old traces of the platform's own environment in Langfuse (ADR 0050). Langfuse's
filters only save work: each part it sends is checked here, so a filter it ignores deletes nothing.

It asks for the `basic` fields, the smallest group with the environment, and keeps only the ids, the
environment and the start. No prompt or answer is asked for."""

import json
from collections.abc import AsyncGenerator, Collection
from datetime import datetime
from itertools import batched
from typing import Final

import httpx
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from platform_api.monitoring.langfuse_calls import READ_SECONDS, LangfuseNotRead, stamp
from platform_api.request_cause import OutsideClient

PAGE: Final = 1000
"""The most observations Langfuse returns in one page."""
BATCH: Final = 50
"""The most traces asked about, and deleted, at once."""


class Part(BaseModel):
    """One observation of a trace."""

    trace_id: str | None = Field(alias="traceId")
    environment: str | None = None
    started: AwareDatetime = Field(alias="startTime")


class _Meta(BaseModel):
    cursor: str | None = None


class _Page(BaseModel):
    data: list[Part]
    meta: _Meta


class LangfuseTraces:
    def __init__(
        self,
        base_url: str,
        public_key: str,
        secret_key: str,
        environment: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api = f"{base_url}/api/public"
        self._auth = httpx.BasicAuth(public_key, secret_key)
        self._environment = environment
        self._client = client or OutsideClient(timeout=READ_SECONDS)

    async def close(self) -> None:
        await self._client.aclose()

    async def any_before(self, end: datetime) -> bool:
        async for _ in self.before(end):
            return True
        return False

    async def before(self, end: datetime) -> AsyncGenerator[set[str]]:
        """The traces whose every part is of our environment and started before `end`, a batch at
        a time and each once."""
        seen: set[str] = set()
        async for page in self._pages(
            {"toStartTime": stamp(end), "environment": self._environment}
        ):
            named = {part.trace_id for part in page if part.trace_id and self._is_ours(part)}
            for batch in batched(sorted(named - seen), BATCH, strict=False):
                if ours := await self._wholly_ours_before(end, batch):
                    yield ours
            seen |= named

    async def _wholly_ours_before(self, end: datetime, trace_ids: Collection[str]) -> set[str]:
        found: set[str] = set()
        stay: set[str] = set()
        async for page in self._pages({"filter": _filter("traceId", "any of", trace_ids)}):
            for part in page:
                if part.trace_id and part.trace_id in trace_ids:
                    goes = self._is_ours(part) and part.started < end
                    (found if goes else stay).add(part.trace_id)
        return found - stay

    async def count_of_others_before(self, end: datetime) -> int:
        """How many traces have a part of another environment that started before `end`."""
        others = _filter("environment", "none of", [self._environment])
        found: set[str] = set()
        async for page in self._pages({"toStartTime": stamp(end), "filter": others}):
            found |= {
                part.trace_id
                for part in page
                if part.trace_id and not self._is_ours(part) and part.started < end
            }
        return len(found)

    def _is_ours(self, part: Part) -> bool:
        return part.environment == self._environment

    async def delete(self, trace_ids: Collection[str]) -> None:
        """Langfuse says yes at once and deletes them some minutes later. A trace that is already
        gone is no failure."""
        await self._send("DELETE", "/traces", json={"traceIds": sorted(trace_ids)})

    async def _pages(self, asked: dict[str, str]) -> AsyncGenerator[list[Part]]:
        cursor: str | None = None
        while True:
            params = {"fields": "basic", "limit": str(PAGE), **asked}
            if cursor is not None:
                params["cursor"] = cursor
            response = await self._send("GET", "/v2/observations", params=params)
            try:
                page = _Page.model_validate_json(response.content)
            except ValidationError:
                raise LangfuseNotRead("an answer not in the shape its docs promise") from None
            yield page.data
            # An empty page is the last one only when it has no cursor.
            cursor = page.meta.cursor
            if cursor is None:
                return

    async def _send(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        json: object = None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method, f"{self._api}{path}", params=params, json=json, auth=self._auth
            )
        except httpx.HTTPError as error:
            raise LangfuseNotRead(type(error).__name__) from None
        if response.status_code != 200:
            raise LangfuseNotRead(str(response.status_code))
        return response


def _filter(column: str, operator: str, value: Collection[str]) -> str:
    return json.dumps(
        [{"type": "stringOptions", "column": column, "operator": operator, "value": list(value)}]
    )
