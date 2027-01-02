# Container scan: Trivy over every image we ship

**Date.** 23 Dec 2026 (Singapore time).
**Code.** Branch `ci/container-scan`, from `main` at `57771d63`.
**What runs.** `.github/workflows/container-scan.yml`, on every pull request, every push to `main` and every day at 09:00 Singapore time, since new vulnerabilities are published while the code stands still. It builds the four images `deploy.yml` builds (platform-api, agent-runtime, portal and n8n), pulls the two public images `deploy.yml` copies (n8n's task runner and PostgreSQL, from `infra/public-images.json`), and scans each one with Trivy.
**Result.** Our three own images have no critical or high finding that a newer package fixes. n8n's findings stay until we move to a newer n8n release.

## How the scan works

| Item | Value |
|---|---|
| Tool | Trivy 0.77.0, pinned by digest in `TRIVY_IMAGE` |
| What it looks for | Known vulnerabilities in system packages and in the app's own libraries (`--scanners vuln`) |
| How it reads an image | From a saved file (`docker save`). Trivy gets no Docker socket and no secret |
| When it fails | Never on a finding. It reports only, as the team chose. It fails when an image can't be built, saved or scanned, so nothing goes unscanned without notice |
| Where the results go | A table in the run's summary, and Trivy's JSON reports in the `container-scan-reports` artifact |

`scripts/container_scan.py` turns the reports into the table, and `scripts/test_container_scan.py` tests it.

## Why this Trivy image can be trusted

Trivy's releases were attacked in March 2026 ([GHSA-69fq-xp46-6x23](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)). We use a later release, pinned by digest, and checked it two ways on 23 Dec 2026:

1. Docker Hub (`aquasec/trivy:0.77.0`) and GitHub's registry (`ghcr.io/aquasecurity/trivy:0.77.0`) serve the same digest, `sha256:6c905f47…7f54a36`.
2. cosign checks that Aqua's own release workflow signed that digest, and that the signature is in the public transparency log:

```sh
docker run --rm gcr.io/projectsigstore/cosign:v3.0.2 verify \
  ghcr.io/aquasecurity/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 \
  --certificate-identity 'https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/v0.77.0' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Do the same check before moving `TRIVY_IMAGE` to another release.

## Before and after the fixes in this branch

Each cell is every finding, with those a newer package fixes in brackets.

| Image | Before | After |
|---|---|---|
| platform-api | Critical 3 (1), high 46 (27) | Critical 2 (0), high 19 (0) |
| agent-runtime | Critical 4 (1), high 48 (27) | Critical 3 (0), high 21 (0) |
| portal | Critical 3 (3), high 77 (77) | Critical 0 (0), high 0 (0) |
| PostgreSQL | Critical 2 (1), high 253 (170) | Critical 2 (1), high 114 (29) |
| n8n | Critical 24 (24), high 164 (164) | No change |
| n8n task runner | Critical 2 (2), high 60 (60) | No change |

What changed:

- **platform-api and agent-runtime.** The Python base image moved to its 19 Dec 2026 rebuild, which brings Debian's fixes. The runtime images also drop pip. The apps run from `/opt/venv` and never install anything, and pip's own bundled copies of certifi, urllib3, msgpack and setuptools were the old Python libraries the scan found. The apps' own libraries come from `uv.lock` and were already current.
- **portal.** nginx moved from 1.27, which no longer gets new builds, to 1.30, the current stable line (Alpine 3.24). busybox is brought up to date when the image is built, since the nginx image can lag Alpine's fixes for it.
- **PostgreSQL.** The pin moved to the 19 Dec 2026 build of the same `postgres:17` tag, PostgreSQL 17.12. The fixable findings left, 1 critical and 29 high, are all in the Go runtime of `gosu`, a helper the image ships.

## Keeping the fixes coming

`.github/dependabot.yml` has Dependabot open a pull request when a pinned base image, Python library (`uv.lock`), npm package or GitHub Action has a newer version. It checks base images every day, and libraries and actions each Monday. The container scan runs on each one, so its table shows what the bump fixes, and a person merges it.

- A new release waits 7 days before Dependabot proposes it, so a hijacked release has time to be found. Docker's official images (python, nginx, node and postgres) don't wait. Docker's own team builds them from public sources, and GitHub has no security advisories for images, so waiting would only hold back their fixes. A new build of one is proposed the next morning.
- n8n's images and `n8n-workflow` stay where they are, since moving n8n is its own change. Major versions of PostgreSQL and Python wait for a person.
- Security updates for libraries, which don't wait for Monday or the 7 days, need "Dependabot security updates" turned on in the repository's settings. A person does that.

### Merging by themselves

`.github/workflows/dependabot-auto-merge.yml` turns on GitHub's auto-merge for Dependabot's patch and minor bumps, and for its new builds of the same image tag. GitHub squash-merges each one once every required check on `main` has passed. A major version, and any pull request a person opened, waits for a person. AGENTS.md records the exception.

An Admin of the repository sets two things first:

1. Settings, General: turn on "Allow auto-merge".
2. Settings, Rules (or Branches): on `main`, require these checks to pass before merging. Without required checks, GitHub would merge at once, before any test ran.
   - `checks (platform-api)`, `checks (agent-runtime)`, `checks (e2e)`
   - `platform-api tests (1/4)` to `platform-api tests (4/4)`
   - `portal`, `n8n-node-pack`, `simulation`, `simulation-link`, `service-health`
   - `scans`, `container-scan`

`.github/workflows/auto-merge-guard.yml` keeps it that way. Once the repository allows auto-merge, anyone with write access can turn it on for any pull request. The guard turns it back off, with a comment saying why, when it is turned on for a pull request Dependabot didn't open, or when someone else pushes to a Dependabot pull request. `@dependabot recreate` puts back Dependabot's change alone. The guard runs from `main` and never runs a pull request's code. `scripts/test_auto_merge_guard.py` tests its decisions.

The end to end tests, the browser tests, DAST and the load test run only after a push to `main`, so they test a bump after it merges. If one fails, the run on `main` turns red and the bump can be reverted. Deploying stays a person's step, so nothing reaches Azure by itself.

### Telling the team

The daily run's `alert` job keeps one GitHub issue, labelled `container-scan`, about critical and high findings that a newer package fixes. GitHub emails the people it mentions and whoever watches the repository.

- The first time there are any, it opens the issue with the table and a link to the run.
- When they change, it updates the issue and comments, so the people mentioned hear again.
- While they stay the same, it stays quiet, so nobody gets the same alert every day.
- When none are left, it comments and closes the issue.

An Admin names who to mention in the repository variable `SCAN_ALERT_MENTIONS` (Settings, Secrets and variables, Actions, Variables), such as `@alice @bob`. Without it, the issue still opens. Only the daily and manual runs can write issues, never a pull request's run. `scripts/test_scan_alert.py` tests it.

## What is left

- **The findings that have no fix yet.** platform-api and agent-runtime still have findings in Debian 12 packages, such as zlib and SQLite, and agent-runtime in orjson, that no newer package fixes yet. They show in the table and drop out once a fix exists and the base image is rebuilt.
- **n8n and its task runner.** Their findings are in n8n's own Node packages (tar, axios, undici) and in its Alpine packages. The n8n image has no package manager, so only a newer n8n release fixes them. That is its own change, since the block catalogue and the node pack check against n8n's version.

## How the fixes were checked

- Each image was rebuilt and scanned again with the same Trivy image and database.
- The local stack was rebuilt on the new images with `scripts/up.sh`. Every service came up healthy, a Run now of a live workflow succeeded, and the agent runtime's 10,863 unit tests passed in its rebuilt test image.
- The Portal's nginx checks ran on nginx 1.30: `node --test nginx/metrics.test.mjs` passed 20 of 20. `nginx/render.test.sh` fails 2 golden-line checks on Windows, the same 2 on nginx 1.27, so the cause is Windows and not nginx. CI runs it on Linux.
