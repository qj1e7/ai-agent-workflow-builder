"""Entry point for check.sh. `python3 run.py up` boots the stack; `python3 run.py lanes [names]` runs the
lanes and the review's checks and prints one line per question."""

import sys

import lib


def up():
    lib.make_env()
    for attempt in range(3):
        r = lib.compose("up", "-d", "--wait", check=False)
        if r.returncode == 0:
            break
        print(f"the p10 stack did not start ({r.stderr.strip().splitlines()[-1]}); trying again", flush=True)
        lib.time.sleep(20)
    else:
        sys.exit("the p10 stack did not start")
    lib.setup_owner()
    pw = lib.env()["P10_PG_READER_PASSWORD"]
    sql = ("DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'p10reader') THEN "
           f"CREATE ROLE p10reader LOGIN PASSWORD '{pw}'; END IF; END $$;")
    lib.compose("exec", "-T", "postgres", "psql", "-q", "-U", "n8n", "-d", "n8n", "-c", sql)


def lanes(only):
    import lanes as dg
    import review

    checks = {**dg.LANES, **review.CHECKS}
    owner = lib.setup_owner()
    status = 0
    for name in only or list(checks):
        question, fn = checks[name]
        lib.ensure_n8n(f"before {name}")
        try:
            ok, answer = fn(owner)
        except Exception as e:  # a lane that breaks is a failed answer, and the rest still run
            ok, answer = False, f"lane broke: {type(e).__name__}: {e}"
        print(f"{'PASS' if ok else 'FAIL'} {name}: {question} {answer}", flush=True)
        status |= 0 if ok else 1
        if name == "l7":
            ok, answer = dg.lane7_skip_auth(lib.setup_owner)
            owner = lib.setup_owner()
            print(f"{'PASS' if ok else 'FAIL'} l7b: Would n8n's skip-auth setting let the browser finish alone? {answer}", flush=True)
            status |= 0 if ok else 1
    for line in lib.RESTARTS:
        print(f"NOTE n8n restarted: {line}", flush=True)
    return status


if __name__ == "__main__":
    if sys.argv[1] == "up":
        up()
    elif sys.argv[1] == "lanes":
        sys.exit(lanes(sys.argv[2:]))
