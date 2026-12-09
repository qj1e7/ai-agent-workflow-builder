import time

import psycopg
from harness import DATABASE_URL, N8N_OWNER, Api, Json

ROWS = {
    "deploys": "SELECT deploy_id, state, version, n8n_version_id, run_digest, settings,"
    " systems IS NULL AS no_systems, carried_path FROM builder.deploys WHERE use_case_id = %s",
    "versions": "SELECT version, n8n_version_id, digest FROM builder.use_case_versions"
    " WHERE use_case_id = %s ORDER BY version",
}


def show(use_case_id: str, when: str) -> None:
    for name, sql in ROWS.items():
        try:
            with psycopg.connect(DATABASE_URL) as conn:
                print(f"PROBE {when} {name}: {conn.execute(sql, (use_case_id,)).fetchall()}")
        except psycopg.Error as error:
            print(f"PROBE {when} {name}: unreadable ({error})")


def test_probe_the_watchlist_run(api: Api) -> None:
    use_case_id = api.watch_langgraph("alice")
    show(use_case_id, "at once")
    held: Json = api.in_n8n(use_case_id)
    workflow = N8N_OWNER.call("GET", f"/workflows/{held['workflow_id']}")
    print("PROBE n8n:", workflow.get("versionId"), workflow.get("activeVersionId"), workflow.get("settings"))
    time.sleep(15)
    show(use_case_id, "after 15 s")
    run_id, _ = api.start_run("alice", use_case_id)
    deadline = time.monotonic() + 60
    view: Json = {}
    while time.monotonic() < deadline:
        view = api.run_view("alice", run_id)
        if view["state"] in {"failed", "awaiting_approval", "completed"}:
            break
        time.sleep(1)
    print("PROBE run:", view.get("state"), view.get("reason"), view.get("message"), view.get("use_case_version"))
    show(use_case_id, "after the run")
    assert view.get("state") == "awaiting_approval", view
