# DAST configuration (`scripts/dast.sh`)

`scripts/dast.sh` runs OWASP ZAP against the local Docker Compose stack (`api`, `api-via-portal`, and `portal`). Any alert rule not explicitly ignored in `dast/zap-rules.conf` (or `dast/zap-rules-via-portal.conf` for the nginx scan) fails the run.

## Custom passive checks (`dast/api-security-checks.js`)

Loaded into ZAP via GraalJS (`script.scripts(0)`). Both rules fail by default when triggered:

| Rule ID  | Name                                             | What it checks                                                                                                                                                                                                                                                                                                          | Why it fails the scan                                                                                                                                          |
| -------- | ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `990001` | Internal Upstream Hostname or Stack Trace Leaked | Scans response headers and bodies for internal Docker hostnames (`platform-api:8000`, `portal:8080`) and stack traces (`Traceback (most recent call last):`, `"stackTrace"`). _(Exempts the seeded mock system addresses in the `GET /api/v1/settings/systems` JSON body, while still checking headers on that route.)_ | Prevents internal infrastructure addresses or unhandled tracebacks from leaking to browsers or API callers through nginx redirects or error responses.         |
| `990002` | API Response Missing `Cache-Control: no-store`   | Checks `2xx` `application/json` responses on API endpoints (`/api/` and `:8000/`) for `Cache-Control: no-store`.                                                                                                                                                                                                        | Ensures authenticated API JSON responses are not stored in shared or browser caches (while leaving static Portal JSON files like `/config.json` out of scope). |

## Related files

- `dast/zap-rules.conf` — Shared rule suppressions with reasons.
- `dast/zap-rules-via-portal.conf` — Additional suppressions specific to scanning `/api/` behind nginx.
- `docs/evidence/dast/README.md` — Point-in-time evidence report from the initial ZAP baseline run.
