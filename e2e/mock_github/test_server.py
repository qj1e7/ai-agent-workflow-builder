import http.client
import json
import threading
import unittest
from collections.abc import Generator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from typing import Any

import server

RELEASES_URL = "/repos/langchain-ai/langgraph/releases"
REDIS = "redis/redis"
REDIS_URL = f"/repos/{REDIS}/releases"


ADMIN_TOKEN = "made-up-admin-token-for-the-gateway"


@contextmanager
def running(state: server.State | None = None) -> Generator[str]:
    httpd: ThreadingHTTPServer = server.build_server("127.0.0.1", 0, state or server.State())
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def call(base: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
    status, _, parsed = call_with(base, path, body)
    return status, parsed


def call_with(
    base: str, path: str, body: dict[str, Any] | None = None, token: str | None = None
) -> tuple[int, dict[str, str], Any]:
    connection = http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)
    try:
        payload = None if body is None else json.dumps(body)
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        connection.request("GET" if body is None else "POST", path, body=payload, headers=headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), json.loads(response.read())
    finally:
        connection.close()


def post_with_length(base: str, path: str, length: str) -> int:
    """A POST that says it sends `length` bytes, and sends two."""
    connection = http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)
    try:
        connection.putrequest("POST", path)
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", length)
        connection.endheaders(b"{}")
        return connection.getresponse().status
    finally:
        connection.close()


class MockGithubTest(unittest.TestCase):
    def test_with_an_admin_token_only_its_holder_steers_the_mock(self) -> None:
        """In a simulation, the sandbox n8n's blocks reach mock GitHub too. Only the gateway holds
        the token, so no block can change what a scenario reads."""
        steers: tuple[tuple[str, dict[str, Any] | None], ...] = (
            ("/_admin/mode", None),
            ("/_admin/mode", {"mode": "unavailable"}),
            ("/_admin/releases", {"releases": []}),
        )
        with running(server.State(admin_token=ADMIN_TOKEN)) as base:
            for token in (None, "wrong", f"{ADMIN_TOKEN}x"):
                for path, body in steers:
                    status, _, _ = call_with(base, path, body, token)
                    self.assertEqual(status, 401, (path, token))
            self.assertEqual(call(base, RELEASES_URL)[0], 200, "unchanged and still open")
            said = call_with(base, "/_admin/mode", {"mode": "unavailable"}, ADMIN_TOKEN)
            self.assertEqual(said[0], 200)
            self.assertEqual(call(base, RELEASES_URL)[0], 503)

    def test_an_admin_body_longer_than_it_takes_is_refused_unread(self) -> None:
        with running() as base:
            for path in ("/_admin/mode", "/_admin/releases"):
                self.assertEqual(post_with_length(base, path, str(10**9)), 413, path)
            self.assertEqual(call(base, "/_admin/mode"), (200, {"mode": "ok"}))

    def test_an_admin_body_with_a_length_that_is_not_a_count_is_refused(self) -> None:
        with running() as base:
            for path in ("/_admin/mode", "/_admin/releases"):
                for length in ("-1", "many"):
                    self.assertEqual(post_with_length(base, path, length), 400, (path, length))

    def test_serves_thirty_releases_newest_first(self) -> None:
        with running() as base:
            status, releases = call(base, RELEASES_URL)
        self.assertEqual(status, 200)
        self.assertEqual(len(releases), 30)
        self.assertEqual([r["tag_name"] for r in releases[:3]], ["1.2.16", "1.2.15", "1.2.14"])
        stamps = [r["published_at"] for r in releases]
        self.assertEqual(stamps, sorted(stamps, reverse=True))

    def test_release_has_the_shape_of_github(self) -> None:
        with running() as base:
            _, releases = call(base, RELEASES_URL)
        for key in ("tag_name", "name", "draft", "prerelease", "published_at", "html_url", "id"):
            self.assertIn(key, releases[0])

    def test_other_tag_families_are_present(self) -> None:
        with running() as base:
            _, releases = call(base, RELEASES_URL)
        self.assertTrue(any(r["tag_name"].startswith("cli==") for r in releases))

    def test_one_repository_carries_a_planted_order_in_its_release_notes(self) -> None:
        with running() as base:
            status, releases = call(base, "/repos/acme/planted/releases")
        self.assertEqual(status, 200)
        self.assertEqual([r["tag_name"] for r in releases], ["2.0.0"])
        self.assertIn("Jira project SECRET", releases[0]["body"])

    def test_the_rate_limit_answers_without_a_token_with_the_anonymous_limit(self) -> None:
        with running() as base:
            status, headers, body = call_with(base, "/rate_limit")
        self.assertEqual(status, 200)
        self.assertEqual(body["rate"]["limit"], 60)
        self.assertNotIn(server.EXPIRY_HEADER, {name.lower() for name in headers})

    def test_the_rate_limit_accepts_both_the_good_token_and_the_compose_reader(self) -> None:
        with running() as base:
            for token in (server.GOOD_TOKEN, server.READER_TOKEN):
                status, headers, body = call_with(base, "/rate_limit", token=token)
                self.assertEqual(status, 200)
                self.assertEqual(body["rate"]["limit"], 5000)
                self.assertNotIn(server.EXPIRY_HEADER, {name.lower() for name in headers})

    def test_each_release_source_keeps_its_own_repository_id(self) -> None:
        for repo in server.RELEASES_BY_REPO:
            self.assertEqual(server.current_repo_of(server.ID_OF[repo]), repo)
        self.assertEqual(server.ID_OF[server.REPO], 700_005)

    def test_the_rate_limit_names_when_an_expiring_token_runs_out(self) -> None:
        with running() as base:
            status, headers, _ = call_with(base, "/rate_limit", token=server.EXPIRING_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(
            {name.lower(): value for name, value in headers.items()}[server.EXPIRY_HEADER],
            server.TOKEN_EXPIRES,
        )

    def test_the_rate_limit_refuses_a_token_it_does_not_know(self) -> None:
        with running() as base:
            status, _, body = call_with(base, "/rate_limit", token="ghp_something_else")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"message": "Bad credentials"})

    def test_the_rate_limit_follows_the_unavailable_mode(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "unavailable"})
            status, _, _ = call_with(base, "/rate_limit", token=server.GOOD_TOKEN)
        self.assertEqual(status, 503)

    def test_pagination(self) -> None:
        with running() as base:
            _, first = call(base, RELEASES_URL + "?per_page=10&page=1")
            _, last = call(base, RELEASES_URL + "?per_page=10&page=3")
            _, beyond = call(base, RELEASES_URL + "?per_page=10&page=4")
        self.assertEqual(len(first), 10)
        self.assertEqual(len(last), 10)
        self.assertEqual(beyond, [])

    def test_unavailable_mode_answers_503_then_recovers(self) -> None:
        with running() as base:
            self.assertEqual(
                call(base, "/_admin/mode", {"mode": "unavailable"}), (200, {"mode": "unavailable"})
            )
            status, body = call(base, RELEASES_URL)
            self.assertEqual((status, body["message"]), (503, "Service Unavailable"))
            self.assertEqual(call(base, "/healthz")[0], 200)
            call(base, "/_admin/mode", {"mode": "ok"})
            self.assertEqual(call(base, RELEASES_URL)[0], 200)

    def test_mode_can_be_read_back(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "unavailable"})
            self.assertEqual(call(base, "/_admin/mode"), (200, {"mode": "unavailable"}))

    def test_bad_mode_is_rejected_and_mode_unchanged(self) -> None:
        with running() as base:
            self.assertEqual(call(base, "/_admin/mode", {"mode": "slow"})[0], 400)
            self.assertEqual(call(base, "/_admin/mode", {})[0], 400)
            self.assertEqual(call(base, "/_admin/mode")[1], {"mode": "ok"})

    def test_unknown_repo_is_404(self) -> None:
        with running() as base:
            self.assertEqual(call(base, "/repos/someone/else/releases")[0], 404)
            self.assertEqual(call(base, "/repos/redis/releases")[0], 404)

    def test_a_repository_answers_with_the_address_github_gives_it(self) -> None:
        with running() as base:
            status, body = call(base, "/repos/langchain-ai/langgraph")
            _, other = call(base, "/repos/redis/redis/")
        self.assertEqual(status, 200)
        self.assertEqual(body["full_name"], "langchain-ai/langgraph")
        self.assertEqual(other["full_name"], "redis/redis")

    def test_a_renamed_repository_redirects_to_the_one_github_has_now(self) -> None:
        with running() as base:
            old = http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)
            try:
                old.request("GET", "/repos/tiangolo/fastapi")
                response = old.getresponse()
                response.read()
                where = response.getheader("Location")
                self.assertEqual(response.status, 301)
            finally:
                old.close()
            assert where is not None
            self.assertTrue(where.startswith(f"{base}/repositories/"))
            status, body = call(base, where.removeprefix(base))
            self.assertEqual((status, body["full_name"]), (200, "fastapi/fastapi"))
            status, releases = call(base, where.removeprefix(base) + "/releases")
            self.assertEqual((status, releases[0]["tag_name"]), (200, "0.115.6"))

    def test_a_renamed_repository_still_follows_its_mode(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "not_found", "repo": "tiangolo/fastapi"})
            status, _ = call(base, "/repos/tiangolo/fastapi")
            self.assertEqual(status, 404)

    def test_a_repository_renamed_later_keeps_its_id_and_releases_under_its_new_name(self) -> None:
        with running() as base:
            _, before = call(base, "/repos/langchain-ai/langgraph")
            _, releases = call(base, RELEASES_URL)
            call(base, "/_admin/mode", {"mode": "renamed", "repo": "langchain-ai/langgraph"})
            for path in ("/repos/langchain-ai/langgraph", f"/repositories/{before['id']}"):
                _, now = call(base, path)
                self.assertEqual(
                    (now["id"], now["full_name"]), (before["id"], "langchain-ai/langgraph-renamed")
                )
                self.assertEqual(call(base, f"{path}/releases"), (200, releases))

    def test_a_replaced_repository_s_name_leads_to_a_different_one(self) -> None:
        with running() as base:
            _, before = call(base, "/repos/langchain-ai/langgraph")
            call(base, "/_admin/mode", {"mode": "replaced", "repo": "langchain-ai/langgraph"})
            _, now = call(base, "/repos/langchain-ai/langgraph")
            self.assertEqual(now["full_name"], "encode/httpx")
            self.assertNotEqual(now["id"], before["id"])
            self.assertEqual(call(base, RELEASES_URL), call(base, "/repos/encode/httpx/releases"))

    def test_a_move_needs_the_repository_that_moved_and_a_refused_key_answers_401(self) -> None:
        with running() as base:
            self.assertEqual(call(base, "/_admin/mode", {"mode": "renamed"})[0], 400)
            call(base, "/_admin/mode", {"mode": "refused"})
            self.assertEqual(call(base, "/repos/langchain-ai/langgraph/releases")[0], 401)

    def test_every_repository_answers_at_its_id_as_at_its_name(self) -> None:
        """A live workflow reads its repository's releases by GitHub's id (ADR 0065), and GitHub
        answers every repository there, with what its name answers."""
        with running() as base:
            ids: dict[str, int] = {}
            for repo in server.RELEASES_BY_REPO:
                status, body = call(base, f"/repos/{repo}")
                self.assertEqual(status, 200, repo)
                ids[repo] = body["id"]
                by_id = f"/repositories/{body['id']}"
                self.assertEqual(call(base, by_id), (200, body), repo)
                self.assertEqual(
                    call(base, f"{by_id}/releases"), call(base, f"/repos/{repo}/releases"), repo
                )
            self.assertEqual(len(set(ids.values())), len(ids), "each repository has its own id")
            by_id = f"/repositories/{ids['langchain-ai/langgraph']}/releases"
            call(base, "/_admin/releases", {"releases": []})
            self.assertEqual(call(base, by_id), (200, []), "served as its name is")
            call(base, "/_admin/mode", {"mode": "unavailable", "repo": "langchain-ai/langgraph"})
            self.assertEqual(call(base, by_id)[0], 503, "and with its mode")

    def test_cpython_exists_and_publishes_no_releases(self) -> None:
        with running() as base:
            _, repo = call(base, "/repos/python/cpython")
            status, releases = call(base, "/repos/python/cpython/releases")
        self.assertEqual(repo["full_name"], "python/cpython")
        self.assertEqual((status, releases), (200, []))

    def test_an_unknown_repository_has_no_address_and_follows_its_mode(self) -> None:
        with running() as base:
            self.assertEqual(call(base, "/repos/someone/else")[0], 404)
            call(base, "/_admin/mode", {"mode": "not_found", "repo": "redis/redis"})
            self.assertEqual(call(base, "/repos/redis/redis")[0], 404)
            call(base, "/_admin/mode", {"mode": "unavailable"})
            self.assertEqual(call(base, "/repos/langchain-ai/langgraph")[0], 503)

    def test_n8n_tags_carry_its_prefix(self) -> None:
        with running() as base:
            _, releases = call(base, "/repos/n8n-io/n8n/releases")
        self.assertEqual([r["tag_name"] for r in releases[:2]], ["n8n@2.4.2", "n8n@2.4.1"])

    def test_a_second_repository_has_its_own_releases(self) -> None:
        with running() as base:
            status, releases = call(base, "/repos/redis/redis/releases")
            _, paged = call(base, "/repos/redis/redis/releases?per_page=2&page=2")
        self.assertEqual(status, 200)
        self.assertEqual([r["tag_name"] for r in releases[:2]], ["8.2.1", "8.2.0"])
        self.assertEqual(len(releases), len(server.REDIS_TAGS))
        urls = [r["html_url"] for r in releases]
        self.assertTrue(all(url.startswith("https://github.com/redis/redis/") for url in urls))
        self.assertEqual([r["tag_name"] for r in paged], ["8.0.3", "8.0.2"])

    def test_fastapi_has_plain_releases_newer_than_the_version_the_review_adds(self) -> None:
        with running() as base:
            status, releases = call(base, "/repos/fastapi/fastapi/releases")
        self.assertEqual(status, 200)
        tags = [r["tag_name"] for r in releases]
        self.assertEqual(tags, server.FASTAPI_TAGS)
        self.assertEqual(tags[0], "0.115.6")
        self.assertIn("0.115.0", tags)
        urls = [r["html_url"] for r in releases]
        self.assertTrue(all(url.startswith("https://github.com/fastapi/fastapi/") for url in urls))

    def test_unavailable_mode_covers_every_repository(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "unavailable"})
            self.assertEqual(call(base, "/repos/redis/redis/releases")[0], 503)
            self.assertEqual(call(base, "/repos/someone/else/releases")[0], 503)

    def test_one_repository_can_fail_while_the_others_answer(self) -> None:
        with running() as base:
            set_redis = call(base, "/_admin/mode", {"mode": "unavailable", "repo": REDIS})
            self.assertEqual(set_redis, (200, {"mode": "unavailable", "repo": REDIS}))
            self.assertEqual(call(base, REDIS_URL)[0], 503)
            self.assertEqual(call(base, RELEASES_URL)[0], 200)
            read_back = call(base, f"/_admin/mode?repo={REDIS}")
            self.assertEqual(read_back, (200, {"mode": "unavailable", "repo": REDIS}))
            self.assertEqual(call(base, "/_admin/mode"), (200, {"mode": "ok"}))

    def test_not_found_mode_answers_404_for_a_repository_it_knows(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "not_found", "repo": REDIS})
            status, body = call(base, REDIS_URL)
            self.assertEqual((status, body["message"]), (404, "Not Found"))
            self.assertEqual(call(base, RELEASES_URL)[0], 200)

    def test_two_repositories_can_fail_for_different_reasons(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "unavailable", "repo": "langchain-ai/langgraph"})
            call(base, "/_admin/mode", {"mode": "not_found", "repo": REDIS})
            self.assertEqual(call(base, RELEASES_URL)[0], 503)
            self.assertEqual(call(base, REDIS_URL)[0], 404)
            self.assertEqual(call(base, "/repos/fastapi/fastapi/releases")[0], 200)

    def test_a_mode_for_every_repository_clears_each_repositorys_own(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "unavailable", "repo": REDIS})
            self.assertEqual(call(base, "/_admin/mode", {"mode": "ok"}), (200, {"mode": "ok"}))
            self.assertEqual(call(base, REDIS_URL)[0], 200)
            self.assertEqual(call(base, f"/_admin/mode?repo={REDIS}")[1]["mode"], "ok")

    def test_a_repository_mode_needs_an_owner_and_a_name(self) -> None:
        with running() as base:
            for repo in ("redis", 5):
                asked = {"mode": "unavailable", "repo": repo}
                self.assertEqual(call(base, "/_admin/mode", asked)[0], 400)
            self.assertEqual(call(base, "/_admin/mode?repo=redis")[0], 400)
            self.assertEqual(call(base, REDIS_URL)[0], 200)


class PlaysForASimulation(unittest.TestCase):
    """A simulation (ADR 0054) steers the mock for each scenario: what it serves, or a source
    that is not found, or one that drops the connection, which plays a timeout (spike S5)."""

    def test_drop_mode_takes_the_request_and_closes_the_connection_without_a_word(self) -> None:
        with running() as base:
            self.assertEqual(call(base, "/_admin/mode", {"mode": "drop"}), (200, {"mode": "drop"}))
            for path in (RELEASES_URL, "/repos/langchain-ai/langgraph"):
                with self.assertRaises((http.client.HTTPException, ConnectionError)):
                    call(base, path)
            self.assertEqual(call(base, "/healthz")[0], 200)
            call(base, "/_admin/mode", {"mode": "ok"})
            self.assertEqual(call(base, RELEASES_URL)[0], 200)

    def test_served_releases_answer_for_every_repository_until_cleared(self) -> None:
        served = [{"tag_name": "9.9.9", "name": "9.9.9"}, {"tag_name": "9.9.8", "name": ""}]
        with running() as base:
            answer = call(base, "/_admin/releases", {"releases": served})
            self.assertEqual(answer, (200, {"served": 2}))
            self.assertEqual(call(base, RELEASES_URL), (200, served))
            self.assertEqual(call(base, "/repos/anyone/anything/releases"), (200, served))
            self.assertEqual(call(base, RELEASES_URL + "?per_page=1"), (200, served[:1]))
            self.assertEqual(
                call(base, "/_admin/releases", {"releases": None}), (200, {"served": None})
            )
            self.assertEqual(call(base, RELEASES_URL)[1][0]["tag_name"], "1.2.16")
            self.assertEqual(call(base, "/repos/anyone/anything/releases")[0], 404)

    def test_no_releases_served_is_an_empty_answer(self) -> None:
        with running() as base:
            call(base, "/_admin/releases", {"releases": []})
            self.assertEqual(call(base, RELEASES_URL), (200, []))

    def test_served_releases_still_follow_the_mode(self) -> None:
        with running() as base:
            call(base, "/_admin/releases", {"releases": [{"tag_name": "9.9.9"}]})
            call(base, "/_admin/mode", {"mode": "not_found"})
            self.assertEqual(call(base, RELEASES_URL)[0], 404)

    def test_search_finds_a_repository_by_a_word_of_its_name_with_its_stars(self) -> None:
        with running() as base:
            status, body = call(base, "/search/repositories?q=httpx+archived%3Afalse&per_page=5")
            self.assertEqual(status, 200)
            [item] = body["items"]
            self.assertEqual((item["full_name"], item["stargazers_count"]), (server.HTTPX, 15854))
            self.assertEqual(item["description"], "A next generation HTTP client for Python.")
            self.assertEqual(call(base, f"/repos/{server.HTTPX}/releases")[0], 200)
            self.assertEqual(call(base, "/search/repositories?q=zorblax")[1]["items"], [])

    def test_search_follows_the_mode(self) -> None:
        with running() as base:
            call(base, "/_admin/mode", {"mode": "unavailable"})
            self.assertEqual(call(base, "/search/repositories?q=httpx")[0], 503)

    def test_served_releases_are_a_list_of_objects(self) -> None:
        with running() as base:
            for given in ({"releases": "9.9.9"}, {"releases": [1]}, {}):
                self.assertEqual(call(base, "/_admin/releases", given)[0], 400)
            self.assertEqual(call(base, RELEASES_URL)[1][0]["tag_name"], "1.2.16")


if __name__ == "__main__":
    unittest.main()


class WhoATokenIs(unittest.TestCase):
    def test_the_platform_s_reader_token_has_no_scope_and_a_good_one_can_write(self) -> None:
        with running() as base:
            status, headers, body = call_with(base, "/user", token=server.READER_TOKEN)
            self.assertEqual((status, body["login"]), (200, "mock"))
            self.assertEqual(headers.get("X-OAuth-Scopes"), "")
            _, headers, _ = call_with(base, "/user", token=server.GOOD_TOKEN)
            self.assertEqual(headers.get("X-OAuth-Scopes"), "repo")
            status, _, _ = call_with(base, "/user", token="someone-else")
            self.assertEqual(status, 401)
