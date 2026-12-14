"""scripts/record_jira_createmeta.py keeps only what its allow list names, and writes nothing when
the scrubbed answers still hold the site, the account, the token or anything shaped like them.

Every answer here is made up. A made-up token is built from pieces at run time.

Run from the repo root:
    python3 -I -B -m unittest discover -s scripts -p test_record_jira_createmeta.py"""

import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import record_jira_createmeta as rec

HOST = "acme-sandbox.atlassian.net"
URL = "https://" + HOST
EMAIL = "rec.bot" + "@" + "acme-corp.test"
TOKEN = "ATATT" + "3xFfGF0" + "Wq8Rt5Yu" * 3 + "=Z9Y8X7"
ACCOUNT_ID = "5b10a284" + "4c20165700ede21g"[:-1] + "a"
CLOUD_ACCOUNT_ID = "557058:" + "f58131cb-b67d-43c7-b30d-6b58d40bd077"


def settings(flavor: str = "cloud", project: str = "SCRUM") -> rec.Settings:
    return rec.Settings(URL, flavor, TOKEN, EMAIL, project)


def issue_type(id_: str, name: str) -> dict:
    return {
        "self": f"{URL}/rest/api/3/issuetype/{id_}",
        "id": id_,
        "name": name,
        "description": f"Made by {EMAIL} for the team.",
        "iconUrl": f"{URL}/images/icons/issuetypes/{id_}.png",
        "subtask": name == "Subtask",
        "avatarId": 10318,
        "entityId": "9a2c4c0e-1b6e-4a55-9a3c-2f0e6c0d1a11",
        "hierarchyLevel": 0,
    }


def field(field_id: str, name: str, required: bool = False, **schema: str) -> dict:
    return {
        "fieldId": field_id,
        "key": field_id,
        "name": name,
        "required": required,
        "hasDefaultValue": False,
        "operations": ["set"],
        "schema": {"type": "string", **schema},
        "autoCompleteUrl": f"{URL}/rest/api/3/user/search?query=",
        "defaultValue": {"accountId": ACCOUNT_ID, "emailAddress": EMAIL},
        "allowedValues": [{"self": f"{URL}/rest/api/3/component/1", "name": "Payments team"}],
        "configuration": {"owner": CLOUD_ACCOUNT_ID},
    }


TYPES = [issue_type("10001", "Task"), issue_type("10002", "Bug"), issue_type("10003", "Subtask")]
SPRINT = "com.pyxis.greenhopper.jira:gh-sprint"
OUR_APP = "com.acme.jira.plugins:secret-codename-picker"
FIELDS = {
    "10001": [
        field("summary", "Summary", True, system="summary"),
        field("issuetype", "Issue Type", True, system="issuetype"),
        field("project", "Project", True, system="project"),
        field("reporter", "Reporter", True, system="reporter"),
        field("labels", "Labels", type="array", items="string", system="labels"),
        field("customfield_10020", "Sprint", custom=SPRINT, customId="10020"),
        field("customfield_10050", "Acme payroll approver", True, custom=OUR_APP),
        field("customfield_10060", "Components"),
    ],
    "10002": [
        field("summary", "Summary", True, system="summary"),
        field("customfield_10050", "Acme payroll approver", custom=OUR_APP),
        field("customfield_10070", "Severity for Acme", custom="com.atlassian.jira:select"),
    ],
    "10003": [field("summary", "Summary", True, system="summary")],
}


class FakeJira:
    """Answers the recorder's GETs from the made-up answers above, a page at a time."""

    def __init__(
        self, flavor: str = "cloud", page: int = 2, fields: dict | None = None, types=None
    ) -> None:
        self.flavor = flavor
        self.page = page
        self.fields = FIELDS if fields is None else fields
        self.types = TYPES if types is None else types
        self.asked: list[tuple[str, dict]] = []

    def _paged(self, items: list, key: str, params: dict) -> dict:
        start = int(params.get("startAt", 0))
        size = min(int(params.get("maxResults", 50)), self.page)
        chunk = items[start : start + size]
        if self.flavor == "cloud":
            return {key: chunk, "startAt": start, "maxResults": size, "total": len(items)}
        last = start + len(chunk) >= len(items)
        return {
            "values": chunk,
            "startAt": start,
            "maxResults": size,
            "total": len(items),
            "isLast": last,
        }

    def __call__(self, path: str, params: dict) -> rec.Answer:
        self.asked.append((path, dict(params)))
        api = "/rest/api/3" if self.flavor == "cloud" else "/rest/api/2"
        if path == f"{api}/serverInfo":
            return rec.Answer(
                200,
                {
                    "baseUrl": URL,
                    "version": "9.12.4",
                    "versionNumbers": [9, 12, 4],
                    "deploymentType": "Server",
                    "buildNumber": 9120004,
                    "serverTitle": "Acme Jira",
                    "scmInfo": "1f51473f5c7b75c1a69a0090f4832cdc5053702a",
                },
            )
        unknown = f"{api}/issue/createmeta/{rec.UNKNOWN_PROJECT}/issuetypes"
        if path == unknown:
            return rec.Answer(
                404,
                {
                    "errorMessages": [
                        f"No project could be found with key '{rec.UNKNOWN_PROJECT}'."
                    ],
                    "errors": {"project": f"Ask {EMAIL}"},
                },
            )
        types = f"{api}/issue/createmeta/SCRUM/issuetypes"
        if path == types:
            key = "issueTypes" if self.flavor == "cloud" else "values"
            return rec.Answer(200, self._paged(self.types, key, params))
        if path.startswith(types + "/"):
            listed = self.fields[path.rsplit("/", 1)[1]]
            key = "fields" if self.flavor == "cloud" else "values"
            return rec.Answer(200, self._paged(listed, key, params))
        return rec.Answer(404, None)


def written(out: Path) -> dict[str, Any]:
    return {p.relative_to(out).as_posix(): json.loads(p.read_text()) for p in out.rglob("*.json")}


def quiet(call, *args, **kwargs):
    said = io.StringIO()
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        result = call(*args, **kwargs)
    return result, said.getvalue()


class TheScrub(unittest.TestCase):
    def test_an_issue_type_keeps_its_id_name_and_subtask_flag_only(self):
        self.assertEqual(
            rec.scrub_issue_type(issue_type("10003", "Subtask")),
            {"id": "10003", "name": "Subtask", "subtask": True},
        )

    def test_an_issue_type_with_an_odd_name_or_id_is_renamed_not_kept(self):
        odd = rec.scrub_issue_type({"id": "x/../1", "name": "Ask " + EMAIL, "subtask": "yes"})
        self.assertEqual(odd, {"id": "unreadable", "name": "Issue type unreadable"})

    def test_a_system_field_keeps_its_name_and_a_custom_field_becomes_custom_field_n(self):
        names = rec.CustomNames()
        summary = rec.scrub_field(field("summary", "Summary", True, system="summary"), names)
        payroll = rec.scrub_field(FIELDS["10001"][6], names)
        self.assertEqual(
            summary,
            {
                "fieldId": "summary",
                "key": "summary",
                "name": "Summary",
                "required": True,
                "hasDefaultValue": False,
                "operations": ["set"],
                "schema": {"type": "string", "system": "summary"},
            },
        )
        self.assertEqual(payroll["name"], "Custom field 1")
        self.assertEqual(payroll["required"], True)

    def test_values_defaults_links_and_configuration_are_dropped(self):
        kept = rec.scrub_field(FIELDS["10001"][3], rec.CustomNames())
        self.assertNotIn("allowedValues", kept)
        self.assertNotIn("defaultValue", kept)
        self.assertNotIn("autoCompleteUrl", kept)
        self.assertNotIn("configuration", kept)

    def test_a_custom_field_on_the_allow_list_keeps_its_name(self):
        names = rec.CustomNames()
        self.assertEqual(rec.scrub_field(FIELDS["10001"][5], names)["name"], "Sprint")
        self.assertEqual(rec.scrub_field(FIELDS["10001"][7], names)["name"], "Components")

    def test_the_same_custom_field_has_the_same_name_in_every_issue_type(self):
        names = rec.CustomNames()
        first = rec.scrub_field(FIELDS["10001"][6], names)
        rec.scrub_field(FIELDS["10002"][2], names)
        again = rec.scrub_field(FIELDS["10002"][1], names)
        self.assertEqual(first["name"], again["name"])
        self.assertEqual(rec.scrub_field(FIELDS["10002"][2], names)["name"], "Custom field 2")

    def test_only_atlassians_own_custom_types_are_kept(self):
        names = rec.CustomNames()
        self.assertEqual(rec.scrub_field(FIELDS["10001"][5], names)["schema"]["custom"], SPRINT)
        ours = rec.scrub_field(FIELDS["10001"][6], names)["schema"]
        self.assertEqual(ours, {"type": "string", "custom": rec.APP_FIELD_TYPE})
        self.assertNotIn("customId", rec.scrub_field(FIELDS["10001"][5], names)["schema"])

    def test_an_error_keeps_its_shape_but_not_jiras_words(self):
        said = {
            "errorMessages": ["No project 'X' for " + EMAIL],
            "errors": {"project": "x"},
            "httpStatusCode": {"present": True},
        }
        self.assertEqual(
            rec.scrub_error(said),
            {"errorMessages": [rec.LEFT_OUT], "errors": {"project": rec.LEFT_OUT}},
        )
        self.assertEqual(rec.scrub_error(None), {})

    def test_server_info_keeps_the_version_and_drops_the_rest(self):
        answer = FakeJira("datacenter")("/rest/api/2/serverInfo", {})
        self.assertEqual(
            rec.scrub_server_info(answer.body),
            {"version": "9.12.4", "versionNumbers": [9, 12, 4], "deploymentType": "Server"},
        )


class ThePages(unittest.TestCase):
    def test_cloud_pages_are_read_to_the_total(self):
        jira = FakeJira("cloud", page=2)
        page = rec.read_pages(jira, "/rest/api/3/issue/createmeta/SCRUM/issuetypes/10001")
        self.assertEqual(len(page.items), 8)
        self.assertEqual(page.pages, 4)
        self.assertEqual(page.list_keys, ("fields",))
        self.assertEqual([p["startAt"] for _, p in jira.asked], [0, 2, 4, 6])

    def test_data_center_pages_are_read_until_is_last(self):
        jira = FakeJira("datacenter", page=3)
        page = rec.read_pages(jira, "/rest/api/2/issue/createmeta/SCRUM/issuetypes")
        self.assertEqual([t["name"] for t in page.items], ["Task", "Bug", "Subtask"])
        self.assertEqual(page.pages, 1)
        self.assertEqual(page.list_keys, ("values",))

    def test_an_empty_page_ends_the_reading_even_when_jira_says_there_is_more(self):
        def stuck(path: str, params: dict) -> rec.Answer:
            return rec.Answer(200, {"values": [], "startAt": 0, "total": 9, "isLast": False})

        page = rec.read_pages(stuck, "/x")
        self.assertEqual((page.items, page.pages), ([], 1))

    def test_a_jira_that_never_stops_paging_is_refused(self):
        def endless(path: str, params: dict) -> rec.Answer:
            return rec.Answer(200, {"values": [{"id": "1"}], "isLast": False})

        with self.assertRaises(rec.RecordError):
            rec.read_pages(endless, "/x")

    def test_an_answer_other_than_200_is_an_error_naming_only_its_status(self):
        def refused(path: str, params: dict) -> rec.Answer:
            return rec.Answer(401, {"errorMessages": [TOKEN]})

        with self.assertRaises(rec.RecordError) as raised:
            rec.read_pages(refused, "/x")
        self.assertIn("401", str(raised.exception))
        self.assertNotIn(TOKEN, str(raised.exception))


class TheGuard(unittest.TestCase):
    def clean(self) -> dict[str, str]:
        return {"cloud/issuetypes.200.json": '{"issueTypes": [{"id": "1", "name": "Task"}]}\n'}

    def reasons(self, text: str) -> list[str]:
        return rec.leaks({"cloud/x.json": text}, settings())

    def test_clean_samples_pass(self):
        self.assertEqual(rec.leaks(self.clean(), settings()), [])

    def test_the_site_its_name_the_email_and_the_token_are_each_refused(self):
        self.assertEqual(self.reasons(HOST.upper()), ["the site's host name"])
        self.assertEqual(self.reasons('{"name": "Acme-Sandbox bugs"}'), ["the site's name"])
        self.assertEqual(
            self.reasons("written by " + EMAIL),
            ["the account's email", "something shaped like an email"],
        )
        self.assertIn("the token", self.reasons("x" + TOKEN + "x"))

    def test_any_email_account_id_address_or_key_shape_is_refused(self):
        self.assertEqual(
            self.reasons("ann" + "@" + "other.test"), ["something shaped like an email"]
        )
        self.assertEqual(
            self.reasons(ACCOUNT_ID), ["something shaped like an Atlassian account id"]
        )
        self.assertEqual(
            self.reasons(CLOUD_ACCOUNT_ID), ["something shaped like an Atlassian account id"]
        )
        self.assertEqual(self.reasons("see https://elsewhere.test/a"), ["a web address"])
        other = "ghp_" + "Wq8Rt5Yu" * 5
        self.assertEqual(self.reasons(other), ["something shaped like a key"])

    def test_a_data_center_host_is_checked_and_its_generic_first_label_is_not(self):
        dc = rec.Settings("https://jira.acme.test/jira", "datacenter", TOKEN, None, "SUP")
        self.assertEqual(rec.leaks({"x": "jira and more jira"}, dc), [])
        self.assertEqual(rec.leaks({"x": "JIRA.ACME.TEST"}, dc), ["the site's host name"])


class TheCredentials(unittest.TestCase):
    def test_an_email_saved_as_a_link_and_a_quoted_token_are_read_plain(self):
        base = {
            "JIRA_CONTRACT_URL": URL,
            "JIRA_CONTRACT_FLAVOR": "cloud",
            "JIRA_CONTRACT_PROJECT": "SCRUM",
        }
        for email in (EMAIL, f"[{EMAIL}](mailto:{EMAIL})", f"mailto:{EMAIL}", f" <{EMAIL}> "):
            with self.subTest(email=email):
                read = rec.Settings.read({**base, "JIRA_CONTRACT_EMAIL": email, "JIRA_CONTRACT_TOKEN": f"`{TOKEN}`"})
                self.assertIsInstance(read, rec.Settings)
                self.assertEqual((read.email, read.token), (EMAIL, TOKEN))
        said = rec.Settings.read({**base, "JIRA_CONTRACT_EMAIL": "not an address", "JIRA_CONTRACT_TOKEN": TOKEN})
        self.assertIn("JIRA_CONTRACT_EMAIL is missing, and Cloud needs it.", said)


class TheDiagnosis(unittest.TestCase):
    def test_a_failed_recording_says_yes_no_and_a_count_never_a_key_or_site(self):
        def jira(path: str, params: dict) -> rec.Answer:
            if path.endswith("/myself"):
                return rec.Answer(200, {"accountId": ACCOUNT_ID, "emailAddress": EMAIL})
            if path.endswith("/project/search"):
                return rec.Answer(200, {"total": 3, "values": [{"key": "PAY", "name": "Payments team"}]})
            return rec.Answer(404, {"errorMessages": ["No project could be found with key 'SCRUM'."]})

        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, jira, settings(), Path(out), ())
        self.assertEqual(code, 1)
        self.assertIn("The account signs in: yes.", said)
        self.assertIn("Project SCRUM is visible to it: no (404).", said)
        self.assertIn("It can see 3 project(s) in all.", said)
        for secret in (HOST, EMAIL, TOKEN, ACCOUNT_ID, "PAY", "Payments team"):
            self.assertNotIn(secret, said)

    def test_a_refused_key_stops_the_diagnosis_there(self):
        def jira(path: str, params: dict) -> rec.Answer:
            return rec.Answer(401, {})

        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, jira, settings(), Path(out), ())
        self.assertEqual(code, 1)
        self.assertIn("The account signs in: no (401).", said)
        self.assertNotIn("visible", said)


class TheRecording(unittest.TestCase):
    def test_a_cloud_recording_writes_the_fixture_layout_scrubbed(self):
        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, FakeJira("cloud"), settings(), Path(out), ())
            self.assertEqual(code, 0, said)
            files = written(Path(out))
        self.assertEqual(
            sorted(files),
            [
                "cloud/fields-bug.200.json",
                "cloud/fields-subtask.200.json",
                "cloud/fields-task.200.json",
                "cloud/issuetypes.200.json",
                "cloud/sample.json",
                "cloud/unknown-project.404.json",
            ],
        )
        types = files["cloud/issuetypes.200.json"]
        self.assertEqual(types["total"], 3)
        self.assertEqual(types["issueTypes"][0], {"id": "10001", "name": "Task", "subtask": False})
        task = files["cloud/fields-task.200.json"]
        self.assertEqual(len(task["fields"]), 8)
        self.assertEqual(files["cloud/sample.json"]["source"], "recorded")
        self.assertEqual(files["cloud/sample.json"]["pages"]["fields-task.200.json"], 4)
        everything = json.dumps(files)
        for secret in (HOST, EMAIL, TOKEN, ACCOUNT_ID, "Payments team", "payroll", "codename"):
            self.assertNotIn(secret, everything)

    def test_a_recording_only_reads_the_flavors_own_api(self):
        jira = FakeJira("cloud")
        with tempfile.TemporaryDirectory() as out:
            quiet(rec.record_to, jira, settings(), Path(out), ())
        self.assertTrue(jira.asked)
        self.assertTrue(
            all(path.startswith("/rest/api/3/issue/createmeta/") for path, _ in jira.asked)
        )

    def test_named_issue_types_limit_the_fields_recorded(self):
        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, FakeJira("cloud"), settings(), Path(out), ("Bug",))
            self.assertEqual(code, 0, said)
            self.assertEqual(
                sorted(p.name for p in (Path(out) / "cloud").glob("fields-*")),
                ["fields-bug.200.json"],
            )

    def test_an_issue_type_the_project_lacks_is_an_error(self):
        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, FakeJira("cloud"), settings(), Path(out), ("Epic",))
            self.assertEqual(code, 1)
            self.assertIn("1 of the issue types asked for", said)
            self.assertEqual(list(Path(out).rglob("*")), [])

    def test_a_data_center_recording_adds_the_server_version(self):
        with tempfile.TemporaryDirectory() as out:
            dc = rec.Settings("https://jira.acme.test", "datacenter", TOKEN, None, "SCRUM")
            code, said = quiet(rec.record_to, FakeJira("datacenter"), dc, Path(out), ("Task",))
            self.assertEqual(code, 0, said)
            files = written(Path(out))
        self.assertEqual(files["datacenter/serverinfo.200.json"]["version"], "9.12.4")
        self.assertTrue(files["datacenter/issuetypes.200.json"]["isLast"])
        self.assertEqual(len(files["datacenter/issuetypes.200.json"]["values"]), 3)

    def test_a_leak_the_allow_list_let_through_writes_nothing_and_shows_nothing(self):
        named = [field("summary", HOST, True, system="summary")]
        jira = FakeJira("cloud", fields={"10001": named, "10002": named, "10003": named})
        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, jira, settings(), Path(out), ())
            self.assertEqual(code, 1)
            self.assertEqual(list(Path(out).rglob("*")), [])
        self.assertIn("the site's host name", said)
        self.assertNotIn(HOST, said)

    def test_a_new_recording_replaces_the_files_it_owns_and_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as out:
            folder = Path(out) / "cloud"
            folder.mkdir()
            (folder / "fields-epic.200.json").write_text("{}")
            (folder / "browse-only-issuetypes.200.json").write_text("{}")
            code, said = quiet(rec.record_to, FakeJira("cloud"), settings(), Path(out), ("Task",))
            self.assertEqual(code, 0, said)
            names = sorted(p.name for p in folder.iterdir())
        self.assertIn("browse-only-issuetypes.200.json", names)
        self.assertNotIn("fields-epic.200.json", names)

    def test_a_refused_key_names_its_status_and_not_the_token(self):
        def refused(path: str, params: dict) -> rec.Answer:
            return rec.Answer(401, {"errorMessages": ["Bad token " + TOKEN]})

        with tempfile.TemporaryDirectory() as out:
            code, said = quiet(rec.record_to, refused, settings(), Path(out), ())
        self.assertEqual(code, 1)
        self.assertIn("401", said)
        self.assertNotIn(TOKEN, said)
        self.assertNotIn(EMAIL, said)


class TheSettings(unittest.TestCase):
    def test_missing_settings_are_named_and_nothing_is_read(self):
        code, said = quiet(rec.main, [], {"JIRA_CONTRACT_TOKEN": TOKEN})
        self.assertEqual(code, 2)
        self.assertIn("JIRA_CONTRACT_URL", said)
        self.assertIn("JIRA_CONTRACT_EMAIL", said)
        self.assertNotIn(TOKEN, said)

    def test_only_https_a_known_flavor_and_a_project_key_are_taken(self):
        base = {
            "JIRA_CONTRACT_URL": URL,
            "JIRA_CONTRACT_FLAVOR": "cloud",
            "JIRA_CONTRACT_TOKEN": TOKEN,
            "JIRA_CONTRACT_EMAIL": EMAIL,
            "JIRA_CONTRACT_PROJECT": "SCRUM",
        }
        self.assertIsInstance(rec.Settings.read(base), rec.Settings)
        for name, value in (
            ("JIRA_CONTRACT_URL", "http://" + HOST),
            ("JIRA_CONTRACT_URL", "https://user:pw@" + HOST),
            ("JIRA_CONTRACT_FLAVOR", "server"),
            ("JIRA_CONTRACT_PROJECT", "../etc"),
        ):
            with self.subTest(name=name, value=value):
                self.assertIsInstance(rec.Settings.read({**base, name: value}), list)

    def test_a_bare_site_name_is_read_as_https(self):
        base = {
            "JIRA_CONTRACT_FLAVOR": "cloud",
            "JIRA_CONTRACT_TOKEN": TOKEN,
            "JIRA_CONTRACT_EMAIL": EMAIL,
            "JIRA_CONTRACT_PROJECT": "SCRUM",
        }
        for value in (HOST, HOST + "/", " " + HOST + " ", '"https://' + HOST + '"', "'https://" + HOST + "'", "<https://" + HOST + ">", "JIRA_URL=https://" + HOST, "\ufeffhttps://" + HOST, "[https://" + HOST + "](https://" + HOST + ")"):
            with self.subTest(value=value):
                settings = rec.Settings.read({**base, "JIRA_CONTRACT_URL": value})
                self.assertIsInstance(settings, rec.Settings)
                self.assertEqual(settings.url, "https://" + HOST)
        for value in ("user@" + HOST, "ftp://" + HOST):
            with self.subTest(value=value):
                self.assertIsInstance(rec.Settings.read({**base, "JIRA_CONTRACT_URL": value}), list)

    def test_a_cloud_page_address_keeps_only_its_site(self):
        base = {
            "JIRA_CONTRACT_FLAVOR": "cloud",
            "JIRA_CONTRACT_TOKEN": TOKEN,
            "JIRA_CONTRACT_EMAIL": EMAIL,
            "JIRA_CONTRACT_PROJECT": "SCRUM",
        }
        page = "https://" + HOST + "/jira/software/projects/SCRUM/boards/1"
        settings = rec.Settings.read({**base, "JIRA_CONTRACT_URL": page})
        self.assertIsInstance(settings, rec.Settings)
        self.assertEqual(settings.url, "https://" + HOST)
        center = rec.Settings.read(
            {**base, "JIRA_CONTRACT_FLAVOR": "datacenter", "JIRA_CONTRACT_URL": "https://" + HOST + "/jira"}
        )
        self.assertEqual(center.url, "https://" + HOST + "/jira", "a Data Center context path stays")

    def test_a_wrong_address_says_which_part_is_wrong_never_the_value(self):
        base = {
            "JIRA_CONTRACT_FLAVOR": "cloud",
            "JIRA_CONTRACT_TOKEN": TOKEN,
            "JIRA_CONTRACT_EMAIL": EMAIL,
            "JIRA_CONTRACT_PROJECT": "SCRUM",
        }
        said = rec.Settings.read({**base, "JIRA_CONTRACT_URL": "http://" + HOST})
        self.assertEqual(said, ["JIRA_CONTRACT_URL must start with https://, not http://."])
        said = rec.Settings.read({**base, "JIRA_CONTRACT_URL": "https://me@" + HOST})
        self.assertEqual(said, ["JIRA_CONTRACT_URL must have no user name in it."])
        said = rec.Settings.read({**base, "JIRA_CONTRACT_URL": "http://[" + HOST})
        self.assertEqual(said, ["JIRA_CONTRACT_URL can't be read as an address."])
        said = rec.Settings.read({**base, "JIRA_CONTRACT_URL": "`http://" + HOST})
        self.assertEqual(said, ["JIRA_CONTRACT_URL must start with https:// (check for a stray character before it)."])


class Redirects(BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self) -> None:
        Redirects.seen.append(self.headers.get("Authorization", ""))
        self.send_response(302)
        self.send_header("Location", "http://127.0.0.1:1/elsewhere")
        self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        return None


class TheHttpGet(unittest.TestCase):
    def test_a_redirect_is_not_followed_so_the_token_goes_nowhere_else(self):
        server = HTTPServer(("127.0.0.1", 0), Redirects)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            get = rec.http_get(base, "Bearer x")
            answer = get("/rest/api/2/serverInfo", {})
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(answer.status, 302)
        self.assertEqual(Redirects.seen, ["Bearer x"])


if __name__ == "__main__":
    unittest.main()
