"""ADR 0063, section 3, step 1, and test 3: a Teams flow's address is read once, as the client
that sends it reads it, and only Microsoft's two forms on a listed host pass. Every address here
is an example host, never a real flow."""

import pytest

from platform_api.orchestration.teams_flows import (
    NO_HOSTS,
    NOT_A_FLOW,
    FlowAddress,
    NoHostsListed,
    NotAFlow,
    mark_of,
    read_flow,
)

HOST = "0123abcd.01.environment.api.powerplatform.example"
OLD_HOST = "prod-01.example.logic.azure.com"
HOSTS = frozenset({HOST, OLD_HOST})
ID = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
DIRECT = f"https://{HOST}/powerautomate/automations/direct/workflows/{ID}/triggers/manual/paths/invoke?api-version=1&sv=1.0&sig=s3cr3t-sig"
OLD = f"https://{OLD_HOST}:443/workflows/{ID}/triggers/manual/paths/invoke?api-version=2016-06-01&sv=1.0&sig=s3cr3t-sig"


def test_both_microsoft_forms_on_a_listed_host_pass_and_name_the_flow():
    direct = read_flow(DIRECT, HOSTS)
    old = read_flow(OLD, HOSTS)

    assert isinstance(direct, FlowAddress) and isinstance(old, FlowAddress)
    assert (direct.host, direct.form, direct.flow_id) == (HOST, "direct", ID)
    assert (old.host, old.form, old.flow_id) == (OLD_HOST, "workflows", ID)
    assert direct.mark.end == old.mark.end == "6789"
    assert direct.mark.mark.startswith("flow:")
    assert direct.mark != old.mark, "a move between the two forms is a different flow"
    assert "s3cr3t" not in repr(direct), "the address never shows in a repr"


def test_a_new_signature_for_the_same_flow_keeps_its_mark():
    renewed = DIRECT.replace("s3cr3t-sig", "another-sig")
    first, again = read_flow(DIRECT, HOSTS), read_flow(renewed, HOSTS)
    assert isinstance(first, FlowAddress) and isinstance(again, FlowAddress)
    assert first.mark == again.mark
    assert first.url != again.url


def test_an_upper_case_host_is_judged_as_the_client_reads_it():
    read = read_flow(DIRECT.replace(HOST, HOST.upper()), HOSTS)
    assert isinstance(read, FlowAddress)
    assert read.host == HOST and HOST in read.url and HOST.upper() not in read.url


def test_with_no_host_listed_nothing_passes():
    assert read_flow(DIRECT, frozenset()) == NoHostsListed()
    assert NoHostsListed().words == NO_HOSTS


DOTS = f"https://{HOST}/workflows/aaaa/triggers/../../bbbb/triggers/manual/paths/invoke?sig=x"


@pytest.mark.parametrize(
    "address",
    [
        DIRECT.replace(HOST, "9999ffff.02.environment.api.powerplatform.example"),
        DIRECT.replace("https://", "http://"),
        DIRECT.replace(HOST, f"{HOST}.example.org"),
        DIRECT.replace(HOST, f"x{HOST}"),
        DIRECT.replace(HOST, f"{HOST}."),
        DIRECT.replace(HOST, f"carol@{HOST}"),
        DIRECT.replace(HOST, f"carol:pw@{HOST}"),
        DIRECT.replace(HOST, f"{HOST}:8443"),
        DIRECT.replace("/paths/invoke", "/paths/invoke/more"),
        DIRECT.replace("/powerautomate/automations/direct", "/powerautomate/x/direct"),
        DIRECT.replace(ID, "not-hex-zz"),
        DIRECT.replace("&sig=s3cr3t-sig", ""),
        DIRECT.replace("sig=s3cr3t-sig", "sig="),
        DIRECT + "#frag",
        DIRECT.replace("?", ";x?"),
        DIRECT.replace("/workflows/", "//workflows/"),
        DIRECT.replace("/workflows/", "/./workflows/"),
        "https://teams.microsoft.com/l/channel/19%3aabc%40thread.tacv2/Ops?groupId=1&tenantId=2",
        DOTS,
        DOTS.replace("..", "%2e%2e"),
        DOTS.replace("..", "%2E%2E"),
        f"https://evil.example\\@{HOST}/workflows/{ID}/triggers/manual/paths/invoke?sig=x",
        f"https://evil.example/@{HOST}/workflows/{ID}/triggers/manual/paths/invoke?sig=x",
        DIRECT.replace("sig=", "s%69g="),
        DIRECT.replace("?", " ?"),
        "",
        "not an address",
    ],
)
def test_an_address_of_any_other_shape_or_host_is_refused(address: str):
    assert read_flow(address, HOSTS) == NotAFlow()
    assert NotAFlow().words == NOT_A_FLOW


def test_the_dot_folding_address_is_never_read_as_the_flow_it_starts_with():
    """The Fable review, B3: httpx folds `..`, so the text names flow aaaa and the client posts
    to bbbb. It is refused whole, so it can never be a renewal of aaaa."""
    assert read_flow(DOTS, HOSTS) == NotAFlow()


def test_the_deploys_own_address_gets_a_mark_even_in_a_shape_the_save_refuses():
    """ADR 0063, section 7: the deploy's values keep working. One in a form gets the flow's mark,
    so a save of the same flow later is a renewal. Any other gets a mark of the whole address."""
    assert mark_of(OLD) == read_flow(OLD, HOSTS).mark  # type: ignore[union-attr]
    other = mark_of("https://prod.example.logic.azure.com/workflows/abc/triggers/manual/run?sig=z")
    assert other.mark.startswith("address:") and other.end is None
    with_percent = OLD.replace("sv=1.0", "sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0")
    assert mark_of(with_percent) == mark_of(OLD)


SP = "sp=%2Ftriggers%2Fmanual%2Frun"
"""Microsoft's own value in every real flow address (ADR 0063, amended on 6 Dec 2026)."""
REAL = f"https://{HOST}/powerautomate/automations/direct/workflows/{ID}/triggers/manual/paths/invoke?api-version=1&{SP}&sv=1.0&sig=s3cr3t-sig"


def test_microsofts_own_sp_value_passes_and_names_the_same_flow():
    read = read_flow(REAL, HOSTS)
    plain = read_flow(DIRECT, HOSTS)
    assert isinstance(read, FlowAddress) and isinstance(plain, FlowAddress)
    assert read.mark == plain.mark
    assert SP in read.url
    old = read_flow(OLD.replace("&sv=1.0", f"&{SP}&sv=1.0"), HOSTS)
    assert isinstance(old, FlowAddress) and old.form == "workflows"


@pytest.mark.parametrize(
    "bad",
    [
        REAL.replace(SP, "sp=%2ftriggers%2fmanual%2frun"),
        REAL.replace(SP, "sp=%2Ftriggers%2Fmanual%2Frun%2F.."),
        REAL.replace(SP, "sp=%2E%2E"),
        REAL.replace(SP, f"{SP}&{SP}"),
        REAL.replace(SP, f"x{SP}"),
        REAL.replace(SP, "sp=/triggers/manual/run&other=%2F"),
        REAL.replace("sig=s3cr3t-sig", "sig=s3cr3t%2Dsig"),
        REAL.replace("/triggers/manual/paths/invoke", "/triggers/manual/paths%2Finvoke"),
        REAL.replace(f"/workflows/{ID}", f"/workflows/{ID}%2F"),
        REAL.replace(HOST, f"{HOST}%2E"),
        f"{REAL}#{SP}",
    ],
    ids=[
        "lower-case escapes",
        "more after the value",
        "another sp value",
        "the value twice",
        "inside another name",
        "a percent elsewhere in the query",
        "a percent in the sig",
        "a percent in the path",
        "a percent after the id",
        "a percent in the host",
        "in a fragment",
    ],
)
def test_any_other_percent_is_still_refused(bad: str):
    assert read_flow(bad, HOSTS) == NotAFlow()
