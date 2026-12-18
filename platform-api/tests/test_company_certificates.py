"""Systems inside a company's network, whose certificates come from its own authority (ADR 0071,
section 9). The stand-ins speak real TLS on this machine, and the calls go through the platform's
own guarded transport. scripts/company-certificates/check.py does the same for n8n's blocks."""

import json
import os
import ssl
import subprocess
import threading
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

import certifi
import httpcore
import httpx
import pytest

from platform_api.auth import ConfigError
from platform_api.company_certificates import (
    CompanyCertificate,
    end_warnings,
    trust_company_certificates,
)
from platform_api.orchestration.jira import NewIssue
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter, JiraUnavailable
from platform_api.orchestration.key_tests import OWN_TESTS, Passed, TryLater, run_own_test
from platform_api.orchestration.platform_addresses import PlatformAddresses, VettedTransport
from tests.made_up_authority import DAY, Authority, private_text

pytestmark = pytest.mark.anyio

HOST = "jira.ncs.example"
ANSWERS = {
    "/rest/api/2/myself": {"name": "wab", "displayName": "Workflows", "timeZone": "Asia/Singapore"},
    "/rest/api/2/issue": {"id": "1", "key": "OPS-7"},
    "/rest/api/user/current": {"type": "known", "username": "wab", "userKey": "k1"},
}


class System(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.server.asked.append((self.command, self.path))  # pyright: ignore[reportAttributeAccessIssue]
        body = json.dumps(ANSWERS[self.path]).encode()
        self.send_response(201 if self.command == "POST" else 200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer

    def log_message(self, format: str, *args: object) -> None:
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, certificate: Path) -> None:
        super().__init__(("127.0.0.1", 0), System)
        self.asked: list[tuple[str, str]] = []
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate)
        self.socket = context.wrap_socket(
            self.socket, server_side=True, do_handshake_on_connect=False
        )

    def handle_error(self, request: object, client_address: object) -> None:
        """A client that refuses the certificate hangs up, which is what these tests are for."""


class ToThisMachine(httpcore.AsyncNetworkBackend):
    """Stands for the company's network: every address the platform connects to is the stand-in."""

    def __init__(self, port: int) -> None:
        self._port = port
        self._real = cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        return await self._real.connect_tcp("127.0.0.1", self._port, timeout)


async def inside(host: str):
    return frozenset({ip_address("10.1.2.3" if host == HOST else "10.9.9.9")})


type Serve = Callable[[str], tuple[Server, httpx.AsyncClient]]


@pytest.fixture
def serve(tmp_path: Path) -> Iterator[Serve]:
    servers: list[Server] = []

    def start(certificate: str) -> tuple[Server, httpx.AsyncClient]:
        file = tmp_path / f"server{len(servers)}.pem"
        file.write_text(certificate)
        server = Server(file)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        addresses = PlatformAddresses(
            frozenset({"platform-api"}), resolve=inside, private_hosts=frozenset({HOST})
        )
        transport = VettedTransport(addresses, ToThisMachine(server.server_port))
        return server, httpx.AsyncClient(transport=transport)

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def company(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Authority:
    """The authority COMPANY_CERTIFICATES names, trusted as platform-api's start trusts it."""
    authority = Authority()
    trust(monkeypatch, str(authority.write(tmp_path)))
    return authority


def trust(monkeypatch: pytest.MonkeyPatch, given: str) -> Path:
    env = {"COMPANY_CERTIFICATES": given}
    trust_company_certificates(env)
    monkeypatch.setenv("SSL_CERT_FILE", env["SSL_CERT_FILE"])
    return Path(env["SSL_CERT_FILE"])


def jira(client: httpx.AsyncClient) -> JiraRestAdapter:
    async def at_once(seconds: float) -> None:
        pass

    auth = JiraAuth.of("datacenter", "made-up", None)
    return JiraRestAdapter(f"https://{HOST}", "datacenter", auth, client, sleep=at_once)


async def test_our_own_blocks_read_and_write_a_jira_the_company_hosts(
    company: Authority, serve: Serve
):
    server, client = serve(company.for_host(HOST))

    who = await jira(client).whoami()
    key = await jira(client).create_issue(NewIssue(project="OPS", title="Patch n8n", body=""))

    assert (who, key) == ("wab", "OPS-7")
    assert server.asked == [("GET", "/rest/api/2/myself"), ("POST", "/rest/api/2/issue")]


async def test_our_own_connection_test_works_for_a_system_the_company_hosts(
    company: Authority, serve: Serve
):
    _, client = serve(company.for_host(HOST))

    tested = await run_own_test(
        client, OWN_TESTS["confluence"], "Confluence", f"https://{HOST}", {"accessToken": "made-up"}
    )

    assert isinstance(tested, Passed), tested


@pytest.mark.parametrize("fault", ["an authority nobody named", "another host", "expired"])
async def test_a_certificate_that_does_not_fit_is_refused_before_anything_is_sent(
    fault: str, company: Authority, serve: Serve
):
    certificate = {
        "an authority nobody named": lambda: Authority().for_host(HOST),
        "another host": lambda: company.for_host("gitlab.ncs.example"),
        "expired": lambda: company.for_host(HOST, starts=-3 * DAY, ends=-DAY),
    }[fault]()
    server, client = serve(certificate)

    tested = await run_own_test(
        client, OWN_TESTS["confluence"], "Confluence", f"https://{HOST}", {"accessToken": "made-up"}
    )
    with pytest.raises(JiraUnavailable):
        await jira(client).create_issue(NewIssue(project="OPS", title="Patch n8n", body=""))

    assert isinstance(tested, TryLater)
    ended = fault == "expired"
    assert ("has ended" if ended else "certificate the platform doesn’t trust") in tested.words
    assert server.asked == []


async def test_with_nothing_set_a_company_certificate_is_refused(serve: Serve):
    env: dict[str, str] = {"COMPANY_CERTIFICATES": " "}
    trust_company_certificates(env)
    server, client = serve(Authority().for_host(HOST))

    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        await client.get(f"https://{HOST}/rest/api/2/myself")

    assert env == {"COMPANY_CERTIFICATES": " "}
    assert server.asked == []


def test_the_public_authorities_stay_trusted(monkeypatch: pytest.MonkeyPatch):
    first, second = Authority("First"), Authority("Second")

    trust(monkeypatch, first.pem + second.pem)

    def named(context: ssl.SSLContext) -> set[bytes]:
        return set(context.get_ca_certs(binary_form=True))

    public = named(ssl.create_default_context(cafile=certifi.where()))
    both = {ssl.PEM_cert_to_DER_cert(one.pem) for one in (first, second)}
    trusted = httpx.create_ssl_context()
    assert public and named(trusted) == public | both
    assert (trusted.verify_mode, trusted.check_hostname) == (ssl.CERT_REQUIRED, True)


async def test_an_expired_certificate_starts_is_logged_and_vouches_for_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, serve: Serve, caplog: pytest.LogCaptureFixture
):
    old = Authority("Old company", -3 * DAY, -DAY)
    file = tmp_path / "company.pem"
    file.write_text(Authority().pem + old.pem)
    trust(monkeypatch, str(file))
    server, client = serve(old.for_host(HOST))

    tested = await run_own_test(
        client, OWN_TESTS["confluence"], "Confluence", f"https://{HOST}", {"accessToken": "made-up"}
    )

    ended = datetime.now(ZoneInfo("Asia/Singapore")) - DAY
    [said] = caplog.messages
    assert "CN=Old company" in said and f"ended on {ended.day} {ended:%b %Y}" in said
    assert isinstance(tested, TryLater) and "has ended" in tested.words
    assert server.asked == []


async def test_an_expired_certificate_beside_its_renewal_is_no_trouble(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, serve: Serve
):
    company = Authority()
    file = tmp_path / "company.pem"
    file.write_text(company.again(-3 * DAY, -DAY) + company.pem + company.again(DAY, 9 * DAY))
    trust(monkeypatch, str(file))
    _, client = serve(company.for_host(HOST))

    assert await jira(client).whoami() == "wab"


def test_a_certificate_is_warned_of_from_14_days_before_it_ends():
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)

    def words(days: int) -> tuple[str, ...]:
        return end_warnings((CompanyCertificate("CN=NCS Root", now + days * DAY),), now)

    assert words(15) == ()
    assert words(14) == (
        "The company certificate CN=NCS Root ends on 1 Jan 2027. Ask the team that runs the "
        "platform to add the new one to COMPANY_CERTIFICATES before then.",
    )
    assert words(-2) == (
        "The company certificate CN=NCS Root ended on 16 Dec 2026. Systems that still need it "
        "can’t be reached. Ask the team that runs the platform to replace it in "
        "COMPANY_CERTIFICATES.",
    )


def test_the_day_and_the_14_days_are_the_team_s_own():
    """02:18 on 23 Dec in Singapore is still 22 Dec in UTC."""
    root = (CompanyCertificate("CN=NCS Root", datetime(2026, 12, 22, 18, 18, tzinfo=UTC)),)
    singapore = ZoneInfo("Asia/Singapore")

    def words(day: int, hour: int) -> str:
        now = datetime(2026, 12, day, hour, tzinfo=singapore)
        return "".join(end_warnings(root, now, singapore))

    assert words(8, 23) == ""
    assert "ends on 23 Dec 2026" in words(9, 0)
    assert "ends on 23 Dec 2026" in words(23, 1)
    assert "ended on 23 Dec 2026" in words(23, 3)


def cases() -> dict[str, tuple[str, str]]:
    authority = Authority()
    broken = authority.pem.replace("\n", "\nAAAA", 2)
    return {
        "empty": ("", "holds no certificate"),
        "not PEM": ("not a certificate", "holds no certificate"),
        "broken": (broken, "holds no certificate, or one that can’t be read"),
        "one good, one broken": (authority.pem + broken, "or one that can’t be read"),
        "a server's": (
            authority.for_host(HOST).split("-----BEGIN PRIVATE")[0],
            "one server’s certificate",
        ),
        "with a key": (authority.pem + private_text(authority.key), "holds a private key"),
    }


@pytest.mark.parametrize("case", cases())
def test_a_file_that_cannot_be_used_stops_the_start_in_plain_words(case: str, tmp_path: Path):
    text, words = cases()[case]
    file = tmp_path / "company.pem"
    file.write_text(text)
    env = {"COMPANY_CERTIFICATES": str(file)}

    with pytest.raises(ConfigError, match=words):
        trust_company_certificates(env)

    assert "SSL_CERT_FILE" not in env


def test_a_file_that_is_not_there_stops_the_start(tmp_path: Path):
    gone = tmp_path / "gone.pem"

    with pytest.raises(ConfigError, match="isn’t a file that can be read"):
        trust_company_certificates({"COMPANY_CERTIFICATES": str(gone)})


def test_a_key_pasted_without_its_header_is_never_said():
    body = private_text(Authority().key).splitlines()[1]

    with pytest.raises(ConfigError) as refused:
        trust_company_certificates({"COMPANY_CERTIFICATES": body})

    assert body not in str(refused.value)


def test_platform_api_does_not_start_with_a_file_it_cannot_use(tmp_path: Path):
    done = subprocess.run(
        ["python", "-m", "platform_api.serve"],
        env={"PATH": os.environ["PATH"], "COMPANY_CERTIFICATES": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert done.returncode == 1
    assert "COMPANY_CERTIFICATES isn’t a file" in done.stderr
