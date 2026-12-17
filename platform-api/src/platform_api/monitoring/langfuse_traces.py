"""Finds and deletes old traces in the platform's own Langfuse project (ADR 0050). It asks only for
the `core` fields, which hold ids and times, so no word of a trace comes back."""

import json
from collections.abc import AsyncGenerator, Collection
from datetime import datetime
from typing import Final

import httpx
from pydantic import BaseModel, Field, ValidationError

from platform_api.monitoring.langfuse_calls import READ_SECONDS, LangfuseNotRead, stamp
from platform_api.request_cause import OutsideClient

PAGE: Final = 1000
"""The most observations Langfuse returns in one page."""


class _Observation(BaseModel):
    trace_id: str | None = Field(alias="traceId")


class _Meta(BaseModel):
    cursor: str | None = None


class _Page(BaseModel):
    data: list[_Observation]
    meta: _Meta


class LangfuseTraces:
    def __init__(
        self,
        base_url: str,
        public_key: str,
        secret_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api = f"{base_url}/api/public"
        self._auth = httpx.BasicAuth(public_key, secret_key)
        self._client = client or OutsideClient(timeout=READ_SECONDS)

    async def close(self) -> None:
        await self._client.aclose()

    async def any_before(self, end: datetime) -> bool:
        async for page in self._pages({"toStartTime": stamp(end), "limit": 1}):
            if page:
                return True
        return False

    async def before(self, end: datetime) -> AsyncGenerator[set[str]]:
        """The traces with a part that started before `end`, a page at a time. A trace may come
        in more than one page."""
        async for page in self._pages({"toStartTime": stamp(end), "limit": PAGE}):
            yield page

    async def going_on_from(self, start: datetime, trace_ids: Collection[str]) -> set[str]:
        """Those of the traces with a part that started at `start` or later."""
        among = {
            "type": "stringOptions",
            "column": "traceId",
            "operator": "any of",
            "value": sorted(trace_ids),
        }
        asked = {"fromStartTime": stamp(start), "filter": json.dumps([among]), "limit": PAGE}
        found: set[str] = set()
        async for page in self._pages(asked):
            found |= page
        return found

    async def delete(self, trace_ids: Collection[str]) -> None:
        """Langfuse says yes at once and deletes them some minutes later. A trace that is already
        gone is no failure."""
        await self._send("DELETE", "/traces", json={"traceIds": sorted(trace_ids)})

    async def _pages(self, asked: dict[str, str | int]) -> AsyncGenerator[set[str]]:
        cursor: str | None = None
        while True:
            params = {"fields": "core", **asked, **({} if cursor is None else {"cursor": cursor})}
            response = await self._send("GET", "/v2/observations", params=params)
            try:
                page = _Page.model_validate_json(response.content)
            except ValidationError:
                raise LangfuseNotRead("an answer not in the shape its docs promise") from None
            yield {one.trace_id for one in page.data if one.trace_id}
            # An empty page is the last one only when it has no cursor.
            cursor = page.meta.cursor
            if cursor is None:
                return

    async def _send(
        self,
        method: str,
        path: str,
        params: dict[str, str | int] | None = None,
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
