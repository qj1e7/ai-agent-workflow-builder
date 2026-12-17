"""The safety lists see a caller however it calls. Each made-up module here reaches a write, a
key or a client in a roundabout way, and the lists' own scans must find it."""

import ast
from textwrap import dedent

import pytest

from tests.invariants.test_no_real_keys_in_sandbox import CREDENTIAL_MAKERS, makes_a_credential
from tests.mentions import BY_TEXT, Parsed, hidden_wrappers, mentions, modules
from tests.test_live_change_paths import (
    HELPERS,
    WRITES,
    builds_http_clients,
    builds_n8n_clients,
    platform_writes,
    unnamed_in,
    writes_in,
)

FINDS_BY_TEXT = {
    (
        "builder/team_requests.py",
        "CreateTeamRequest._about_matches_the_kind",
    ): "a field of a request's own form, named by its kind",
    ("wire.py", "holds_text"): "the fields of a wire value, to look for text in them",
}
"""Each function that finds something by a name in text that the scan can't read, and what."""


def made_up(source: str) -> Parsed:
    return "made_up.py", ast.parse(dedent(source))


ROUNDABOUT = {
    "taken into another name": """
        async def hidden(keys):
            put = keys.create_credential
            await put("id")
        """,
    "kept on an object": """
        class Hidden:
            def __init__(self, keys):
                self._put = keys.create_credential
        """,
    "getattr with the name written out": """
        async def hidden(keys):
            await getattr(keys, "create_credential")("id")
        """,
    "functools.partial": """
        async def hidden(keys):
            await partial(keys.create_credential, "id")()
        """,
    "passed on as a bound method": """
        async def hidden(keys):
            await twice(keys.create_credential)
        """,
    "a second name in the class that has it": """
        class Hidden:
            async def create_credential(self, key): ...
            put = create_credential
        """,
}


@pytest.mark.parametrize("source", ROUNDABOUT.values(), ids=ROUNDABOUT.keys())
def test_a_roundabout_use_of_a_maker_is_on_both_lists(source: str):
    code = [made_up(source)]
    assert len(makes_a_credential(code)) == 1
    assert len(platform_writes(code)) == 1


def test_a_use_that_is_not_a_call_is_never_the_listed_call():
    """So a listed caller can't hand the maker on to another function."""
    called = made_up("async def listed(keys): await keys.create_credential('id')")
    handed_on = made_up("def listed(keys): return keys.create_credential")
    assert makes_a_credential([called]).isdisjoint(makes_a_credential([handed_on]))
    assert platform_writes([called]).isdisjoint(platform_writes([handed_on]))


@pytest.mark.parametrize(
    "source",
    [
        "from platform_api.builder.in_n8n import write_in_n8n as save",
        "from platform_api.builder.in_n8n import *",
        "save = write_in_n8n",
        "def hidden(n8n): return in_n8n.write_in_n8n(n8n)",
        "def hidden(n8n): return n8n.change",
        "def hidden(moves): return moves.move('id')",
        "def hidden(version): return version.change",
    ],
)
def test_a_roundabout_use_of_a_write_is_on_the_live_change_list(source: str):
    """The last two take a name that NOT_N8N or VALUES leaves out in another module."""
    assert len(platform_writes([made_up(source)])) == 1


WRAPPER = """
    class Held:
        async def {name}(self, key, data):
            return await self._api.create_credential(key, dict(data))

    async def hidden(held):
        await held.{name}("id", {{}})
    """


@pytest.mark.parametrize("name", ["create", "add", "_add"])
def test_a_wrapper_under_another_name_is_found(name: str):
    code = [made_up(WRAPPER.format(name=name))]
    makers = [m for parsed in code for m in mentions(parsed, CREDENTIAL_MAKERS)]
    assert hidden_wrappers(code, makers, CREDENTIAL_MAKERS, CREDENTIAL_MAKERS) == {
        f"made_up.py:Held.{name}"
    }


def test_a_wrapper_with_the_maker_s_name_has_its_callers_listed():
    code = [made_up(WRAPPER.format(name="create_credential"))]
    assert hidden_wrappers(code, writes_in(code), WRITES | HELPERS, HELPERS) == set()
    assert makes_a_credential(code) == {
        "made_up.py:Held.create_credential",
        "made_up.py:hidden",
    }


def test_a_plain_function_with_a_write_s_name_still_hides_its_callers():
    """Its callers use its bare name, which the scan looks for only when it is in HELPERS."""
    code = [
        made_up(
            """
            async def publish(n8n, workflow_id): await n8n.go_live(workflow_id)
            async def hidden(n8n): await publish(n8n, "id")
            """
        )
    ]
    assert hidden_wrappers(code, writes_in(code), WRITES | HELPERS, HELPERS) == {
        "made_up.py:publish"
    }


def test_a_new_method_on_an_n8n_client_is_found():
    client = made_up(
        """
        class N8nApi:
            async def workflow(self): ...
            async def overwrite(self): ...
        async def overwrite_all(api): ...
        """
    )
    assert unnamed_in(client[1]) == {"overwrite", "overwrite_all"}


@pytest.mark.parametrize(
    "source",
    [
        "Api = N8nApi",
        "from platform_api.orchestration.n8n import N8nApi as Api",
        "class Api(N8nApi): ...",
        "api = partial(N8nApi, 'http://n8n')",
        "api = getattr(n8n, 'N8nApi')()",
    ],
)
def test_a_roundabout_n8n_client_is_found(source: str):
    assert builds_n8n_clients([made_up(source)]) == {"made_up.py"}


@pytest.mark.parametrize(
    "source",
    [
        "import httpx as web",
        "from httpx import AsyncClient as Web",
        "from httpx import post",
        "Web = httpx.AsyncClient",
        "web = partial(httpx.AsyncClient, timeout=5)",
        "class Web(httpx.AsyncHTTPTransport): ...",
        "web = getattr(httpx, 'AsyncClient')()",
        "answer = httpx.post('http://n8n')",
    ],
)
def test_a_roundabout_http_client_is_found(source: str):
    assert builds_http_clients([made_up(source)]) == {"made_up.py"}


def test_a_type_annotation_uses_nothing():
    code = [made_up("import httpx\nasync def read(http: httpx.AsyncClient, n8n: N8nApi): ...")]
    assert builds_http_clients(code) == set()
    assert builds_n8n_clients(code) == set()


@pytest.mark.parametrize(
    "source",
    [
        "def hidden(keys, name): return getattr(keys, name)('id')",
        "def hidden(keys): return getattr(keys, 'create_' + 'credential')('id')",
        "def hidden(keys, get=getattr): return get(keys, 'create_credential')('id')",
        "def hidden(keys): return methodcaller('create_credential', 'id')(keys)",
        "def hidden(keys): return operator.attrgetter('create_credential')(keys)('id')",
        "def hidden(keys): return type(keys).__dict__['create_credential'](keys, 'id')",
        "from operator import methodcaller as call",
    ],
)
def test_a_name_the_scan_can_t_read_is_found(source: str):
    assert mentions(made_up(source), BY_TEXT, BY_TEXT)


def test_nothing_else_finds_a_function_by_a_name_in_text():
    found = {
        (m.module, m.inside) for parsed in modules() for m in mentions(parsed, BY_TEXT, BY_TEXT)
    }
    assert found == FINDS_BY_TEXT.keys(), "write the name out, so the safety lists can read it"
