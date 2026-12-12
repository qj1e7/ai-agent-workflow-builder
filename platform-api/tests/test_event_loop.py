"""platform-api runs on an event loop psycopg's async mode can use on every system, Windows too,
where uvicorn and asyncio would pick the ProactorEventLoop, which psycopg refuses (I14)."""

import asyncio
import re
import sys
from pathlib import Path

import pytest

from platform_api import serve


def test_platform_api_serves_on_the_selector_loop_on_windows_too(monkeypatch: pytest.MonkeyPatch):
    class ProactorEventLoop(asyncio.AbstractEventLoop): ...

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(asyncio, "ProactorEventLoop", ProactorEventLoop, raising=False)

    assert serve.config().get_loop_factory() is asyncio.SelectorEventLoop


def test_every_test_takes_its_test_client_on_that_loop():
    tests = Path(__file__).parent
    elsewhere = [
        path.relative_to(tests).as_posix()
        for path in tests.rglob("*.py")
        if path.name != "support.py"
        and re.search(r"(fastapi|starlette)[.\w]* import .*\btestclient\b", path.read_text(), re.I)
    ]
    assert elsewhere == [], "take TestClient from tests.support"
