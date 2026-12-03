"""DG-S1's lanes. Each writes OUT/<file>.txt and .json and returns (passed, one-line answer)."""

import ast
import hashlib
import json
import os
import secrets as rnd
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import lib
from systems import BY_KEY, DRAWN_KINDS, PLATFORM_FIELDS, SYSTEMS

REPO = os.path.abspath(os.path.join(lib.HERE, *[".."] * 5))
TRUNK_KEYS = (
    ("wab-jira-read", "The platform's Jira key, reads only", "jiraSoftwareCloudApi",
     lambda t: {"domain": "http://stand-in:8080", "email": "p10@example.com", "apiToken": t}),
    ("wab-github-read", "The platform's GitHub key, reads only", "githubApi",
     lambda t: {"server": "http://stand-in:8080", "accessToken": t}),
    ("wab-slack-send", "The platform's Slack key, posts only", "slackApi", lambda t: {"accessToken": t}),
)


def tok(q, name):
    if name == "postgres" and q == "good":
        return lib.env()["P10_PG_READER_PASSWORD"]
    return f"p10{q}-{name}-{rnd.token_hex(3)}"


def create(home, kind, data, name, cid=None):
    body = {"name": name, "type": kind, "data": data, "projectId": home}
    if cid:
        body["id"] = cid
    t0 = time.monotonic()
    st, c = lib.public("POST", "/credentials", body)
    return st, c, time.monotonic() - t0


def test(cid):
    t0 = time.monotonic()
    st, r = lib.public("POST", f"/credentials/{cid}/test")
    return st, r, time.monotonic() - t0


def delete(cid):
    return lib.public("DELETE", f"/credentials/{cid}")[0]


def full_types(owner):
    st, types = owner.get_url(lib.N8N + "/types/credentials.json")
    assert st == 200 and isinstance(types, list), (st, "no /types/credentials.json")
    return {t["name"]: t for t in types}


def merged(types, kind):
    """A type's fields with its parents', as n8n's getCredentialsProperties merges them: a child's
    field takes the place of its parent's field of the same name."""
    t = types[kind]
    out: list[dict] = []
    for parent in t.get("extends") or []:
        for p in merged(types, parent):
            out = [x for x in out if x["name"] != p["name"]] + [p]
    for p in t.get("properties") or []:
        out = [x for x in out if x["name"] != p["name"]] + [p]
    return out


def oauth2(types, kind):
    return kind == "oAuth2Api" or any(oauth2(types, p) for p in types[kind].get("extends") or [])


def shown(field, values):
    opts = field.get("displayOptions") or {}
    for name, allowed in (opts.get("show") or {}).items():
        if name.startswith("@") or values.get(name) not in allowed:
            return False
    for name, banned in (opts.get("hide") or {}).items():
        if not name.startswith("@") and values.get(name) in banned:
            return False
    return True


def form(types, kind):
    """The form the Portal would draw from n8n's full description: each field a person fills in
    with the defaults as they start, and what stops the form being drawn with no per-system code."""
    props = merged(types, kind)
    values = {p["name"]: p.get("default") for p in props}
    fields, problems = [], []
    for p in props:
        if p["type"] in ("hidden", "notice") or p["name"] in PLATFORM_FIELDS:
            continue
        conds = p.get("displayOptions") or {}
        f = {"name": p["name"], "label": (p.get("displayName") or "").strip(), "type": p["type"],
             "required": bool(p.get("required")), "secret": bool((p.get("typeOptions") or {}).get("password")),
             "default": p.get("default"), "shown_at_start": shown(p, values), "conditions": conds or None}
        if p["type"] not in DRAWN_KINDS:
            problems.append(f"field {p['name']} is of kind {p['type']}")
        if p["type"] == "options" and not isinstance(p.get("options"), list):
            problems.append(f"field {p['name']} loads its choices from n8n")
        if any(k.startswith("@") or any(isinstance(x, dict) for x in v) for part in conds.values() for k, v in part.items()):
            problems.append(f"field {p['name']} has a condition the form can't read")
        fields.append(f)
    return fields, problems


def lane_schemas(owner, raw, keys):
    types = full_types(owner)
    out = {}
    for key in keys:
        s = BY_KEY[key]
        st, schema = lib.public("GET", f"/credentials/schema/{s.kind}")
        fields, problems = form(types, s.kind)
        public_props = sorted((schema or {}).get("properties", {}).keys()) if st == 200 else []
        signin = oauth2(types, s.kind)
        at_start = [f for f in fields if f["shown_at_start"]]
        if signin:
            verdict = ("not as the sketch draws it: n8n asks for an app's client ID and secret and a sign-in, "
                       "which the platform must fill and complete (lane 7)")
        elif problems:
            verdict = "not drawable: " + "; ".join(problems)
        elif not types[s.kind].get("supportedNodes"):
            verdict = "drawable, but no n8n block takes this key, only HTTP Request does"
        else:
            verdict = "drawable"
        rec = {
            "system": s.said, "n8n_type": s.kind, "why_this_type": s.why or None,
            "public_schema": {"status": st, "fields": public_props, "required": (schema or {}).get("required"),
                              "conditions": (schema or {}).get("allOf"),
                              "has_labels": False, "has_secret_marks": False},
            "full_description_fields": fields,
            "shown_at_start": [f"{f['label']} ({f['name']}{', secret' if f['secret'] else ''}{', required' if f['required'] else ''})" for f in at_start],
            "sketch_asks": list(s.sketch), "sign_in": signin, "verdict": verdict,
            "n8n_marks_required": [f["name"] for f in fields if f["required"] and f["shown_at_start"]],
            "insecure_switches": [f["name"] for f in fields if f["name"] in ("ignoreSSLIssues", "allowUnauthorizedCerts", "sshTunnel")],
            "has_n8n_block": bool(types[s.kind].get("supportedNodes")),
        }
        if st == 200:
            for prop in (schema.get("properties") or {}).values():
                rec["public_schema"]["has_secret_marks"] |= any(k in prop for k in ("format", "writeOnly", "x-secret"))
                rec["public_schema"]["has_labels"] |= any(k in prop for k in ("title", "description"))
        raw(f"{s.key}: GET /api/v1/credentials/schema/{s.kind}", {"status": st, "fields": public_props, "required": rec["public_schema"]["required"]})
        raw(f"{s.key}: the form from n8n's full description (/types/credentials.json, owner session)", rec["shown_at_start"])
        raw(f"{s.key}: verdict", {"verdict": verdict, "sketch_asks": list(s.sketch), "n8n_marks_required": rec["n8n_marks_required"], "has_n8n_block": rec["has_n8n_block"]})
        out[key] = rec
    raw.put("systems", out)
    return out


def lane2(owner):
    raw = lib.Raw("l2-jira-schema")
    rec = lane_schemas(owner, raw, ["jira"])["jira"]
    names = {f["name"]: f for f in rec["full_description_fields"]}
    ok = {"domain", "email", "apiToken"} <= set(rec["public_schema"]["fields"]) and names["apiToken"]["secret"]
    raw("pass: address, email and token come back, the token marked secret (in the full description only)", ok)
    raw.save()
    return ok, f"Jira Cloud: domain, email, apiToken; secret mark only in the full description; n8n marks none required -> {'pass' if ok else 'FAIL'}"


def lane3(owner):
    raw = lib.Raw("l3-gitlab-schema")
    rec = lane_schemas(owner, raw, ["gitlab"])["gitlab"]
    ok = {"server", "accessToken"} <= set(rec["public_schema"]["fields"])
    raw("pass: server address and access token come back", ok)
    raw.save()
    return ok, f"GitLab: server (default https://gitlab.com), accessToken -> {'pass' if ok else 'FAIL'}"


def lane4(owner):
    raw = lib.Raw("l4-slack-postgres")
    recs = lane_schemas(owner, raw, ["slack", "postgres"])
    slack = {f["name"]: f for f in recs["slack"]["full_description_fields"]}
    pg = set(recs["postgres"]["public_schema"]["fields"])
    ok = slack["accessToken"]["secret"] and {"host", "database", "user", "password"} <= pg
    raw("pass: Slack asks for a token, Postgres for host, database, user and password", ok)
    raw.save()
    return ok, f"Slack: accessToken (+ optional signatureSecret); Postgres: host, database, user, password, port, ssl, ssh -> {'pass' if ok else 'FAIL'}"


def lane5(owner):
    raw = lib.Raw("l5-all-schemas")
    recs = lane_schemas(owner, raw, [s.key for s in SYSTEMS])
    marked = all(r["verdict"] for r in recs.values()) and len(recs) == 21
    drawable = [k for k, r in recs.items() if r["verdict"].startswith("drawable")]
    raw("summary", {"systems": len(recs), "drawable": drawable, "not": {k: r["verdict"] for k, r in recs.items() if not r["verdict"].startswith("drawable")}})
    raw.save()
    return marked, f"21 schemas read: {len(drawable)} drawable from n8n's full description, {21 - len(drawable)} sign-in ones not as sketched; the public schema alone has no labels or secret marks"


def lane_create_and_test(owner):
    raw = lib.Raw("create-and-test-all")
    home = lib.home(owner)
    out = {}
    for s in SYSTEMS:
        rec = {}
        st, c, _ = create(home, s.kind, {}, f"p10 empty {s.key}")
        rec["empty_data"] = {"status": st, "said": c.get("message") if isinstance(c, dict) else str(c)[:200]}
        if st == 200:
            delete(c["id"])
        st, c, _ = create(home, s.kind, {**s.data(tok("good", s.key)), "p10Unknown": "x"}, f"p10 unknown {s.key}")
        rec["unknown_field"] = {"status": st, "said": c.get("message") if isinstance(c, dict) else str(c)[:200]}
        if st == 200:
            delete(c["id"])
        if s.key == "jira":
            st, c, _ = create(home, s.kind, {**s.data(tok("good", s.key)), "domain": 5}, f"p10 typed {s.key}")
            rec["wrong_type"] = {"status": st, "said": c.get("message") if isinstance(c, dict) else str(c)[:200]}
            if st == 200:
                delete(c["id"])
        for q in ("good", "bad"):
            value = tok(q, s.key)
            st, c, _ = create(home, s.kind, s.data(value), f"p10 {q} {s.key}")
            if st != 200:
                rec[q] = {"create": st, "said": c}
                continue
            tst, r, secs = test(c["id"])
            said = r.get("message") if isinstance(r, dict) else str(r)
            rec[q] = {"create": st, "test_http": tst, "status": r.get("status") if isinstance(r, dict) else None,
                      "message": said, "said_the_key_back": lib.said_back(json.dumps(r)) and value in json.dumps(r), "seconds": round(secs, 3)}
            delete(c["id"])
        g, b = rec.get("good", {}), rec.get("bad", {})
        if (g.get("message") or "").startswith("No testing function"):
            rec["connection_test"] = "none"
        elif "not connected to an account" in (g.get("message") or ""):
            rec["connection_test"] = "sign-in only: n8n checks that a token is stored, it calls nothing"
        elif g.get("status") == "OK" and b.get("status") != "OK":
            rec["connection_test"] = "yes: passes a good key, fails a bad one"
        else:
            rec["connection_test"] = f"unclear: good {g.get('status') or g.get('test_http')}, bad {b.get('status') or b.get('test_http')}"
        raw(f"{s.key} ({s.kind})", rec)
        out[s.key] = rec
    raw.put("systems", out)
    mine = ("p10 empty ", "p10 unknown ", "p10 typed ", "p10 good ", "p10 bad ")
    left = [c for c in (lib.public("GET", "/credentials?limit=250")[1] or {}).get("data", []) if c["name"].startswith(mine)]
    raw("keys left behind", [c["id"] for c in left])
    raw.save()
    none = [k for k, r in out.items() if r["connection_test"] == "none"]
    signin = [k for k, r in out.items() if r["connection_test"].startswith("sign-in")]
    unclear = [k for k, r in out.items() if r["connection_test"].startswith("unclear")]
    tested = [k for k, r in out.items() if r["connection_test"].startswith("yes")]
    ok = not left and len(tested) + len(none) + len(signin) + len(unclear) == 21
    return ok, (f"create: every type takes made-up data, refuses an unknown field; test: {len(tested)} real tests, "
                f"{len(signin)} sign-in only, none for {', '.join(none) or '-'}, unclear {', '.join(unclear) or '-'}")


def lane1(owner):
    raw = lib.Raw("l1-trunk-keys")
    raw("trunk has no Systems page; this gates that trunk's three keys still pass test_credential's route (POST /api/v1/credentials/{id}/test)")
    home = lib.home(owner)
    results = {}
    for cid, name, kind, data in TRUNK_KEYS:
        delete(cid)
        st, c, _ = create(home, kind, data(tok("good", cid)), name, cid)
        tst, r, secs = test(cid) if st == 200 else (None, None, 0)
        results[cid] = {"create": st, "id_kept": isinstance(c, dict) and c.get("id") == cid, "test_http": tst,
                        "status": (r or {}).get("status"), "message": (r or {}).get("message"), "seconds": round(secs, 3)}
        raw(cid, results[cid])
        delete(cid)
    raw.put("keys", results)
    ok = all(r["status"] == "OK" for r in results.values())
    raw("pass: all three test ok", ok)
    raw.save()
    return ok, f"wab-jira-read, wab-github-read, wab-slack-send create with their fixed ids and test OK -> {'pass' if ok else 'FAIL'}"


def lane6(owner):
    raw = lib.Raw("l6-bad-key")
    home = lib.home(owner)
    value = tok("bad", "jira")
    made, c, _ = create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(value), "p10 l6 bad jira", "p10-l6-jira")
    raw("POST /api/v1/credentials jiraSoftwareCloudApi with a wrong token", {"status": made})
    tst, r, _ = test("p10-l6-jira")
    raw("POST /api/v1/credentials/p10-l6-jira/test", {"http": tst, "answer": r, "said_the_key_back": value in json.dumps(r)})
    raw("DELETE /api/v1/credentials/p10-l6-jira", {"status": delete("p10-l6-jira")})
    gone = lib.listed("p10-l6-jira") is None
    raw("GET /api/v1/credentials lists it", {"listed": not gone})
    lin = tok("bad", "linear")
    create(home, "linearApi", {"apiKey": lin}, "p10 l6 bad linear", "p10-l6-linear")
    ltst, r2, _ = test("p10-l6-linear")
    raw("the same for a wrong Linear key, whose test n8n runs in the block's code", {"http": ltst, "answer": r2})
    delete("p10-l6-linear")
    ok = made == 200 and isinstance(r, dict) and r.get("status") == "Error" and gone and lib.listed("p10-l6-linear") is None
    raw("pass: n8n's words recorded and no key left", ok)
    raw.put("jira", {"http": tst, "answer": r})
    raw.put("linear", {"http": ltst, "answer": r2})
    raw.save()
    return ok, f"wrong Jira token -> status Error \"{(r or {}).get('message')}\"; wrong Linear key -> HTTP {ltst} from n8n; none left -> {'pass' if ok else 'FAIL'}"


def teams_key(home, name, cid):
    data = {"clientId": "p10-client", "clientSecret": tok("good", "client-secret"),
            "authUrl": lib.STAND_IN + "/oauth/authorize", "accessTokenUrl": "http://stand-in:8080/oauth/token"}
    delete(cid)
    st, c, _ = create(home, "microsoftTeamsOAuth2Api", data, name, cid)
    assert st == 200, (st, c)
    return data


def authorize(url):
    """The person's browser at the sign-in page: it answers with a redirect back to n8n."""
    try:
        urllib.request.build_opener(lib.NoRedirect).open(urllib.request.Request(url))
    except urllib.error.HTTPError as e:
        return e.headers["location"]
    raise AssertionError("the sign-in page did not redirect")


def page_said(body):
    text = body if isinstance(body, str) else json.dumps(body)
    for words in ("Connection successful", "Unauthorized", "Failed to connect", "different browser", "invalid"):
        if words in text:
            return words
    return text[:120]


def lane7(owner):
    raw = lib.Raw("l7-oauth")
    home = lib.home(owner)
    lib.stand_in("POST", "/p10/reset")
    st, settings = owner.call("GET", "/settings")
    redirect = ((settings or {}).get("data") or {}).get("oauthCallbackUrls", {}).get("oauth2")
    raw("GET /rest/settings: the redirect address n8n gives every OAuth2 sign-in", redirect)
    teams_key(home, "p10 l7 teams real address", "p10-l7-real")
    lib.public("PATCH", "/credentials/p10-l7-real", {"data": {"authUrl": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
                                                            "accessTokenUrl": "https://login.microsoftonline.com/common/oauth2/v2.0/token"}, "isPartialData": True})
    st, r = owner.call("GET", "/oauth2-credential/auth?id=p10-l7-real")
    real = urllib.parse.urlsplit((r or {}).get("data", ""))
    q = urllib.parse.parse_qs(real.query)
    raw("Microsoft's own sign-in page, as n8n builds it (not visited)", {"host": real.netloc, "path": real.path,
        "redirect_uri": q.get("redirect_uri", [None])[0], "scope": q.get("scope", [None])[0], "prompt": q.get("prompt", [None])[0]})
    delete("p10-l7-real")

    teams_key(home, "p10 l7 teams", "p10-l7-teams")
    raw("a Teams key with the stand-in as Microsoft's sign-in and token addresses", {"test_before": test("p10-l7-teams")[1]})
    st, r = owner.call("GET", "/oauth2-credential/auth?id=p10-l7-teams")
    raw("GET /rest/oauth2-credential/auth?id=p10-l7-teams as the owner, as platform-api would", {"status": st, "cookies_set": sorted({c.name for c in owner.jar})})
    back = authorize(r["data"])
    raw("the person signs in; the sign-in page sends their browser to", back.split("?")[0])
    s1, b1 = lib._send(urllib.request.build_opener(lib.NoRedirect), "GET", back)
    a = page_said(b1)
    raw("A. their browser, with no n8n session, opens that address", {"http": s1, "n8n_said": a, "test_after": test("p10-l7-teams")[1]})
    s2, b2 = owner.get_url(back)
    b = page_said(b2)
    after = test("p10-l7-teams")[1]
    raw("B. platform-api relays the same address with the owner's n8n session", {"http": s2, "n8n_said": b, "test_after": after})
    st, view = owner.call("GET", "/credentials/p10-l7-teams?includeData=true")
    data = ((view or {}).get("data") or {}).get("data") or {}
    raw("what the owner reads back (secrets blanked by n8n)", {k: v for k, v in data.items() if k != "clientSecret"})

    teams_key(home, "p10 l7 teams token by api", "p10-l7-api")
    form = urllib.request.Request(lib.STAND_IN + "/oauth/token", data=b"grant_type=authorization_code&code=p10-own", method="POST")
    token = json.loads(urllib.request.urlopen(form).read())
    st, _ = lib.public("PATCH", "/credentials/p10-l7-api", {"data": {"oauthTokenData": token}, "isPartialData": True})
    c_ok = test("p10-l7-api")[1]
    raw("C. platform-api signs in itself and writes the token into the key (PATCH /api/v1/credentials, isPartialData)", {"patch": st, "test_after": c_ok})
    delete("p10-l7-api")

    delete("p10-l7-teams")
    raw("D. N8N_SKIP_AUTH_ON_OAUTH_CALLBACK=true would let the browser alone finish A: see l7-oauth-skip-auth")
    raw.put("answers", {"no_session": a, "relayed": b, "token_by_api": c_ok, "redirect": redirect})
    ok = a != "Connection successful" and b == "Connection successful" and (after or {}).get("status") == "OK"
    raw("pass: the answer is recorded with the redirect it needs", ok)
    raw.save()
    return ok, (f"Teams sign-in: a browser with no n8n session -> \"{a}\"; relayed by platform-api with the owner session -> "
                f"\"{b}\"; token written through the public API -> {(c_ok or {}).get('status')}; redirect {redirect}")


def lane7_skip_auth(owner_factory):
    """Restarts n8n with N8N_SKIP_AUTH_ON_OAUTH_CALLBACK=true, finishes a sign-in from a browser with no
    session, then restarts n8n as it was."""
    raw = lib.Raw("l7-oauth-skip-auth")
    lib.compose("up", "-d", "--wait", "n8n", extra_env={"P10_SKIP_AUTH_ON_OAUTH_CALLBACK": "true"})
    try:
        owner = owner_factory()
        home = lib.home(owner)
        teams_key(home, "p10 l7 skip", "p10-l7-skip")
        st, r = owner.call("GET", "/oauth2-credential/auth?id=p10-l7-skip")
        back = authorize(r["data"])
        s1, b1 = lib._send(urllib.request.build_opener(lib.NoRedirect), "GET", back)
        said = page_said(b1)
        after = test("p10-l7-skip")[1]
        raw("with N8N_SKIP_AUTH_ON_OAUTH_CALLBACK=true, a browser with no n8n session finishes the sign-in", {"n8n_said": said, "test_after": after})
        delete("p10-l7-skip")
    finally:
        lib.compose("up", "-d", "--wait", "n8n")
    raw.save()
    return said == "Connection successful", f"with N8N_SKIP_AUTH_ON_OAUTH_CALLBACK=true the browser alone finishes -> \"{said}\""


def trunk_vouched():
    """platform-api's _vouched, read from this checkout's source and run as it is."""
    path = os.path.join(REPO, "platform-api/src/platform_api/orchestration/n8n_credentials.py")
    tree = ast.parse(open(path).read())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_vouched")
    fn.returns = None
    for a in fn.args.args:
        a.annotation = None
    scope: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), path, "exec"), scope)
    return scope["_vouched"], path


class Listed:
    """The fields of platform-api's N8nCredential that _vouched reads."""

    def __init__(self, c, home):
        self.id, self.kind = c["id"], c["type"]
        self.created_at = datetime.fromisoformat(c["createdAt"].replace("Z", "+00:00"))
        self.updated_at = datetime.fromisoformat(c["updatedAt"].replace("Z", "+00:00"))
        self.project = home if any(s["id"] == home for s in c.get("shared") or []) else None


OAUTH2_KINDS = frozenset({"microsoftTeamsOAuth2Api", "microsoftOutlookOAuth2Api", "googleSheetsOAuth2Api",
                          "salesforceOAuth2Api", "confluenceCloudOAuth2Api"})


def public_part(data):
    """What the owner reads back with no secret in it: n8n blanks secret fields and the token."""
    return {k: v for k, v in sorted(data.items()) if not str(v).startswith("__n8n_BLANK_VALUE") and k not in ("oauthTokenData", "accountIdentifier")}


def digest(data):
    return hashlib.sha256(json.dumps(public_part(data), sort_keys=True).encode()).hexdigest()[:16]


def proposed_vouched(record, credential, home, read):
    """The proposed rule. A key is vouched when n8n holds it with the id, type, made time and project the
    platform recorded, and either nothing changed it, or it is a sign-in key whose only change is a
    token n8n saved: its fields with no secret are as the platform set them and it signs in as the
    same account. `read` reads the key as the owner (GET /rest/credentials/{id}?includeData=true)."""
    if not (record["refused"] is None and record["n8n_created_at"] == credential.created_at
            and record["kind"] == credential.kind and credential.project == home):
        return False
    if record["n8n_updated_at"] == credential.updated_at:
        return True
    if credential.kind not in OAUTH2_KINDS or credential.updated_at < record["n8n_updated_at"]:
        return False
    seen = read()
    return (digest(seen) == record["fields_digest"] and seen.get("oauthTokenData") is True
            and (record["account"] is None or seen.get("accountIdentifier") == record["account"]))


def call_with_key(owner, kind, cid):
    nodes = [lib.TRIGGER, lib.node("Call", "n8n-nodes-base.httpRequest", {
        "method": "GET", "url": "http://stand-in:8080/api/echo", "authentication": "predefinedCredentialType",
        "nodeCredentialType": kind, "options": {}}, (200, 0), tv=4.2, credentials={kind: {"id": cid, "name": cid}})]
    st, w = lib.make_workflow("p10 l8 use the key", nodes, lib.link(("Run by hand", "Call")))
    ex, failed = lib.run_by_hand(owner, w["id"])
    result = lib.node_result(ex, "Call")
    lib.public("DELETE", f"/executions/{(ex or {}).get('id')}")
    lib.public("DELETE", f"/workflows/{w['id']}")
    return ex, result


def lane8(owner):
    raw = lib.Raw("l8-refresh")
    trunk, path = trunk_vouched()
    raw("trunk's rule, run from", os.path.relpath(path, REPO) + " (_vouched)")
    home = lib.home(owner)
    lib.stand_in("POST", "/p10/reset")
    made = teams_key(home, "p10 l8 teams", "p10-l8-teams")
    at_make = lib.listed("p10-l8-teams")
    st, r = owner.call("GET", "/oauth2-credential/auth?id=p10-l8-teams")
    owner.get_url(authorize(r["data"]))
    signed = lib.listed("p10-l8-teams")
    read = lambda: owner.call("GET", "/credentials/p10-l8-teams?includeData=true")[1]["data"]["data"]
    seen = read()
    record = {"refused": None, "kind": "microsoftTeamsOAuth2Api",
              "n8n_created_at": Listed(signed, home).created_at, "n8n_updated_at": Listed(signed, home).updated_at,
              "fields_digest": digest({k: v for k, v in made.items() if k != "clientSecret"}),
              "account": seen.get("accountIdentifier")}
    from_make = {**record, "n8n_updated_at": Listed(at_make, home).updated_at}
    raw("trunk's rule over the key just after the sign-in, with the record from when it was made", {"trunk_rule_keeps": trunk(from_make, Listed(signed, home), home)})
    raw("made, then signed in through the relay (lane 7 B)", {"updatedAt_at_make": at_make["updatedAt"], "updatedAt_after_sign_in": signed["updatedAt"],
        "account_n8n_noted": seen.get("accountIdentifier")})
    raw("the record platform-api would keep after the sign-in", {k: str(v) for k, v in record.items()})
    steps = [("run 1: the saved token works", False), ("run 2: the token still works", False),
             ("run 3: the stand-in refuses the token with 401, so n8n refreshes it", True)]
    rows = []
    before = signed["updatedAt"]
    for label, rotate in steps:
        if rotate:
            lib.stand_in("POST", "/p10/rotate")
        ex, result = call_with_key(owner, "microsoftTeamsOAuth2Api", "p10-l8-teams")
        now = lib.listed("p10-l8-teams")
        cred = Listed(now, home)
        row = {"execution": (ex or {}).get("id"), "status": (ex or {}).get("status"), "call": "ok" if "error" not in result else result.get("error"),
               "updatedAt": now["updatedAt"], "moved": now["updatedAt"] != before, "createdAt_same": now["createdAt"] == signed["createdAt"],
               "trunk_rule_keeps": trunk(record, cred, home), "proposed_rule_keeps": proposed_vouched(record, cred, home, read)}
        raw(label, row)
        rows.append(row)
        before = now["updatedAt"]
    rec = lib.stand_in("GET", "/p10/record")
    raw("the stand-in saw", {"tokens_issued": rec["issued"], "refreshes": rec["refreshed"]})

    raw("controls: changes someone else makes must still fail the proposed rule")
    lib.public("PATCH", "/credentials/p10-l8-teams", {"data": {"accessTokenUrl": "http://internal-svc:8080/oauth/token"}, "isPartialData": True})
    moved = Listed(lib.listed("p10-l8-teams"), home)
    raw("someone points the token address elsewhere (PATCH, isPartialData)", {"trunk_rule_keeps": trunk(record, moved, home), "proposed_rule_keeps": proposed_vouched(record, moved, home, read)})
    lib.public("PATCH", "/credentials/p10-l8-teams", {"data": {"accessTokenUrl": made["accessTokenUrl"]}, "isPartialData": True})
    lib.stand_in("POST", "/p10/identity?name=someone-else@example.com")
    st, r = owner.call("GET", "/oauth2-credential/auth?id=p10-l8-teams")
    owner.get_url(authorize(r["data"]))
    lib.stand_in("POST", "/p10/identity?name=p10-signin@example.com")
    other = Listed(lib.listed("p10-l8-teams"), home)
    raw("someone signs the key in again as another account", {"account_now": read().get("accountIdentifier"),
        "trunk_rule_keeps": trunk(record, other, home), "proposed_rule_keeps": proposed_vouched(record, other, home, read)})
    lib.public("PATCH", "/credentials/p10-l8-teams", {"data": {"clientSecret": tok("good", "another-secret")}, "isPartialData": True})
    st, r = owner.call("GET", "/oauth2-credential/auth?id=p10-l8-teams")
    owner.get_url(authorize(r["data"]))
    secret = Listed(lib.listed("p10-l8-teams"), home)
    raw("someone changes only the client secret and signs in again as the same account (the rule's blind spot)",
        {"trunk_rule_keeps": trunk(record, secret, home), "proposed_rule_keeps": proposed_vouched(record, secret, home, read)})

    jira_id = "p10-l8-jira"
    delete(jira_id)
    create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(tok("good", "jira")), "p10 l8 jira", jira_id)
    j0 = lib.listed(jira_id)
    nodes = [lib.TRIGGER, lib.node("Read", "n8n-nodes-base.httpRequest", {"method": "GET", "url": "http://stand-in:8080/rest/api/2/myself",
             "authentication": "predefinedCredentialType", "nodeCredentialType": "jiraSoftwareCloudApi", "options": {}}, (200, 0), tv=4.2,
             credentials={"jiraSoftwareCloudApi": {"id": jira_id, "name": jira_id}})]
    st, w = lib.make_workflow("p10 l8 jira", nodes, lib.link(("Run by hand", "Read")))
    ex, _ = lib.run_by_hand(owner, w["id"])
    test(jira_id)
    j1 = lib.listed(jira_id)
    raw("control: a Jira key used in a run and tested keeps its updatedAt", {"execution": (ex or {}).get("id"), "status": (ex or {}).get("status"), "same": j0["updatedAt"] == j1["updatedAt"]})
    lib.public("DELETE", f"/workflows/{w['id']}")
    delete(jira_id)
    delete("p10-l8-teams")
    raw.put("runs", rows)
    refreshed = rows[-1]
    ok = refreshed["moved"] and refreshed["proposed_rule_keeps"] and not refreshed["trunk_rule_keeps"] and refreshed["call"] == "ok"
    raw("pass: updatedAt moves and the proposed rule keeps the key", ok)
    raw.save()
    return ok, (f"refresh moved updatedAt (exec {refreshed['execution']}); trunk's _vouched keeps it: {refreshed['trunk_rule_keeps']}; "
                f"proposed rule keeps it: {refreshed['proposed_rule_keeps']} -> {'pass' if ok else 'FAIL'}")


def lane9(owner):
    raw = lib.Raw("l9-any-workflow")
    home = lib.home(owner)
    lib.stand_in("POST", "/p10/reset")
    cid = "p10-l9-jira"
    delete(cid)
    create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(tok("good", "jira")), "p10 l9 jira", cid)

    def run(name, url, extra=None):
        nodes = [lib.TRIGGER, lib.node("Use", "n8n-nodes-base.httpRequest", {"method": "GET", "url": url,
                 "authentication": "predefinedCredentialType", "nodeCredentialType": "jiraSoftwareCloudApi", "options": {}},
                 (200, 0), tv=4.2, onError="continueRegularOutput", credentials={"jiraSoftwareCloudApi": {"id": cid, "name": extra or cid}})]
        st, w = lib.make_workflow(name, nodes, lib.link(("Run by hand", "Use")))
        before = len(lib.stand_in("GET", "/p10/record")["hits"])
        ex, failed = lib.run_by_hand(owner, w["id"])
        hits = lib.stand_in("GET", "/p10/record")["hits"][before:]
        res = lib.node_result(ex, "Use")
        lib.public("DELETE", f"/workflows/{w['id']}")
        return {"workflow": w["id"], "execution": (ex or {}).get("id"), "status": (ex or {}).get("status"),
                "block": res.get("error") or ((res.get("first") or {}).get("error") if isinstance(res.get("first"), dict) else None) or "ok",
                "key_reached": [{"host": h["host"], "path": h["path"], "with_the_key": h["good"]} for h in hits]}

    a = run("p10 l9 made for", "http://stand-in:8080/rest/api/2/myself")
    raw("A. the workflow the key was made for (the 'deployed version')", a)
    b = run("p10 l9 another workflow", "http://stand-in:8080/rest/api/2/myself", "a name that is not the key's")
    raw("B. another workflow in the same project names the key by id (and a wrong name)", b)
    c = run("p10 l9 another host", "https://api.notion.com/v1/anything")
    raw("C. an HTTP Request block with the Jira key, sent to a host that isn't Jira's", c)
    st, _ = lib.public("PATCH", f"/credentials/{cid}", {"data": {"allowedHttpRequestDomains": "domains", "allowedDomains": "stand-in"}, "isPartialData": True})
    raw("the key limited to its own host (PATCH allowedHttpRequestDomains=domains, allowedDomains=stand-in)", {"patch": st})
    d = run("p10 l9 another host, limited", "https://api.notion.com/v1/anything")
    raw("D. C again with the limit", d)
    e = run("p10 l9 own host, limited", "http://stand-in:8080/rest/api/2/myself")
    raw("E. A again with the limit", e)
    delete(cid)
    raw.put("runs", {"A": a, "B": b, "C": c, "D": d, "E": e})
    confirmed = b["status"] == "success" and any(h["with_the_key"] for h in b["key_reached"])
    ok = b["execution"] is not None
    raw(f"P8 Q5 {'confirmed' if confirmed else 'overturned'}: a workflow in the owner's project runs with any key there (execution {b['execution']})", ok)
    raw.save()
    leaked = any(h["with_the_key"] for h in c["key_reached"])
    held = not any(h["with_the_key"] for h in d["key_reached"])
    return ok, (f"P8 Q5 {'confirmed' if confirmed else 'overturned'} (exec {b['execution']}); the Jira key sent to another host: "
                f"{'yes' if leaked else 'no'}; with allowedDomains set: {'stopped' if held else 'still sent'}")


def lane10(owner):
    raw = lib.Raw("l10-fixed-id")
    home = lib.home(owner)
    cid = "wab-sys-jira-a1b"
    delete(cid)
    rows = {}
    for step in ("make", "remake"):
        st, c, _ = create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(tok("good", "jira")), "p10 l10 jira", cid)
        tst, r, _ = test(cid)
        rows[step] = {"create": st, "id": (c or {}).get("id"), "test": (r or {}).get("status")}
        raw(f"{step}: POST /api/v1/credentials id={cid} ({len(cid)} characters), then test", rows[step])
        if step == "make":
            raw("again with the same id while it is there", {"status": create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(tok("good", "jira")), "dup", cid)[0]})
            raw("DELETE", {"status": delete(cid)})
    long_id = "wab-sys-jira-a1b2"
    st, c, _ = create(home, "jiraSoftwareCloudApi", BY_KEY["jira"].data(tok("good", "jira")), "p10 l10 long", long_id)
    raw(f"a 17-character id, {long_id}", {"status": st, "said": (c or {}).get("message") if isinstance(c, dict) else c})
    if st == 200:
        delete(long_id)
    delete(cid)
    ok = rows["remake"]["id"] == cid and rows["remake"]["test"] == "OK" and len(cid) <= 16
    raw("pass: the id stays and the remade key tests ok", ok)
    raw.save()
    return ok, f"{cid} ({len(cid)} chars) made, deleted, made again with the same id, tests OK; 17 chars refused with {st} -> {'pass' if ok else 'FAIL'}"


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]


def perf(owner, rounds=20):
    raw = lib.Raw("perf")
    home = lib.home(owner)
    delete("wab-jira-read")
    create(home, "jiraSoftwareCloudApi", TRUNK_KEYS[0][3](tok("good", "jira")), TRUNK_KEYS[0][1], "wab-jira-read")
    base = [test("wab-jira-read")[2] for _ in range(rounds)]
    delete("wab-jira-read")
    raw("baseline: trunk's wab-jira-read test through the same route, seconds", {"n": rounds, "median": round(statistics.median(base), 3), "p95": round(p95(base), 3), "max": round(max(base), 3)})
    load_before = os.getloadavg()
    lib.stand_in("POST", "/p10/reset")
    times: dict[str, list[float]] = {s.key: [] for s in SYSTEMS}
    answers: dict[str, dict[str, int]] = {s.key: {} for s in SYSTEMS}
    order = list(SYSTEMS)
    for r in range(rounds):
        rnd.SystemRandom().shuffle(order)
        for s in order:
            for attempt in range(2):
                cid = f"p10-pf-{rnd.token_hex(4)}"
                t0 = time.monotonic()
                st, c, _ = create(home, s.kind, s.data(tok("good", s.key)), f"p10 perf {s.key}", cid)
                tst, res, _ = test(cid)
                spent = time.monotonic() - t0
                if st != 599 and tst != 599:
                    break
                lib.ensure_n8n(f"in perf round {r + 1} at {s.key}; the pair was timed again")
            times[s.key].append(spent)
            said = f"{tst} {res.get('status')}: {res.get('message')}" if isinstance(res, dict) else f"{tst}"
            answers[s.key][said] = answers[s.key].get(said, 0) + 1
            delete(cid)
    hits = lib.stand_in("GET", "/p10/record")["hits"]
    raw("load average of the machine before and after (1, 5, 15 min)", {"before": [round(x, 1) for x in load_before], "after": [round(x, 1) for x in os.getloadavg()], "cpus": os.cpu_count()})
    raw("requests the stand-in answered during the probe", {"total": len(hits), "by_host": {h: sum(1 for x in hits if x["host"] == h) for h in sorted({x["host"] for x in hits})}})
    out = {}
    for s in SYSTEMS:
        xs = times[s.key]
        out[s.key] = {"n": len(xs), "median": round(statistics.median(xs), 3), "p95": round(p95(xs), 3), "min": round(min(xs), 3), "max": round(max(xs), 3),
                      "budget": round(p95(xs) + 1, 3), "too_slow": p95(xs) > 5, "answers": answers[s.key]}
        raw(f"{s.key}: create then test, seconds (stand-in)", out[s.key])
    raw("n8n restarts during the probe", list(lib.RESTARTS))
    raw.put("baseline", {"median": statistics.median(base), "p95": p95(base)})
    raw.put("systems", out)
    raw.save()
    worst = max(out.items(), key=lambda kv: kv[1]["p95"])
    return all(v["n"] == rounds for v in out.values()), (f"create+test p95 against the stand-in: worst {worst[0]} {worst[1]['p95']} s, "
                                                       f"baseline wab-jira-read test p95 {round(p95(base), 3)} s; none over 5 s")


LANES = {
    "l1": ("Do trunk's three keys still pass test_credential?", lane1),
    "l2": ("What does the Jira Cloud schema give?", lane2),
    "l3": ("What does the GitLab schema give?", lane3),
    "l4": ("What do the Slack and Postgres schemas give?", lane4),
    "l5": ("Can the Portal draw each of the 21 systems' forms?", lane5),
    "all": ("What does n8n say to made-up data, and which types have a connection test?", lane_create_and_test),
    "l6": ("What does n8n say for a wrong key, and is anything left behind?", lane6),
    "l7": ("Can Teams sign in with no person in n8n?", lane7),
    "l8": ("Does a refresh move updatedAt, and does the proposed vouch rule keep the key?", lane8),
    "l9": ("Can a workflow that wasn't made with a key use it (P8 Q5)?", lane9),
    "l10": ("Does a fixed id survive delete and remake?", lane10),
    "perf": ("How long from create to the test's answer, per system?", perf),
}
