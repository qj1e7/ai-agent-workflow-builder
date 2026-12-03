# n8n-mcp rebuilt from our n8n, 3 Dec 2026

n8n-mcp 2.104.2 ships a database built from a newer n8n than our pinned 2.42.6. In the spike and the first knowledge eval, 10 of 16 first plans were sent back for block versions our n8n doesn't have, such as If 2.4, Filter 2.4 and Extract from File 1.2. This run rebuilds n8n-mcp's database from the node packages of our pinned n8n image and adds checks that fail when the two disagree (ADR 0060, amended 3 Dec 2026).

## What we found

**Where our n8n is pinned.** `infra/public-images.json` pins `n8nio/n8n:2.42.6` by digest. `deploy/n8n/Dockerfile` builds `wab/n8n` on that pin, and the CI job `n8n-node-pack` checks the two agree. `scripts/pack-smoke.sh` starts the image with the settings compose gives n8n and saves what n8n serves at `/types/nodes.json`. `scripts/n8n-catalogue.sh` turns that into `contracts/n8n/catalogue.json`, and CI fails when the committed file differs. The catalogue holds 845 blocks: 706 from n8n-nodes-base, 131 from @n8n/n8n-nodes-langchain and our 8.

**What the image ships.** n8n 2.42.6 runs on Node 26.7.0. Its packages sit in a pnpm layout under `/usr/local/lib/node_modules/n8n/node_modules`. They are n8n-nodes-base 2.42.4 and @n8n/n8n-nodes-langchain 2.42.4.

**How n8n-mcp builds its database.** `dist/scripts/rebuild.js` loads `n8n-nodes-base` and `@n8n/n8n-nodes-langchain` through Node's own module lookup, so `NODE_PATH` can point it at any copy of the packages. It reads each package's `n8n.nodes` list, parses every block class, and records a version row for each key of a versioned block. It adds its own tool variant (`...Tool`) for each block usable as a tool, with one version. It reads docs from an `n8n-docs` checkout in its working folder, if there is one. It deletes only n8n's own blocks before writing them again. It keeps community blocks and leaves the templates table alone, so a rebuild on top of the bundled database keeps the 2,352 templates. It needs no network. It reads `src/database/schema.sql`, which the published image leaves out, so the Dockerfile fetches that one file from the commit tagged v2.104.2, checked by its SHA-256. Every statement in it is `CREATE ... IF NOT EXISTS`. The `fetch-templates` scripts fetch from n8n.io and are not needed.

**How the image starts.** The start script copies `/app/.db-seed/nodes.db` into `/app/data` when that folder is empty, as our tmpfs mount is. Otherwise it uses `/app/data/nodes.db` as it is. So our image replaces both copies.

**Our node pack.** Not included. n8n-mcp's loader reads only the two core packages, so adding our blocks would mean calling n8n-mcp's internal parser and repository from our own script, against an internal API that can change in any release. The drafter already reads our 8 blocks from the catalogue through `describe_block`, and ADR 0060 says a block's type and version come only from there.

## What the image does

`deploy/n8n-mcp/Dockerfile` has three stages.

1. It names the pinned n8n image and the pinned n8n-mcp image, both by digest.
2. It copies the bundled database, mounts the n8n image's package folder read-only, and runs n8n-mcp's own `rebuild.js` against it. The versions match by construction. Then `deploy/n8n-mcp/n8n-match.cjs finish` keeps only the blocks and versions the catalogue lists, puts back each block's bundled docs, rebuilds the search index and writes the stamp.
3. It copies the database to both places on the pinned n8n-mcp image, and the stamp to `/app/n8n-match.json`.

What the finish step removes, and why:

| Removed | Count | Why |
|---|---|---|
| Community blocks | 2,973 | Our n8n has community packages off. |
| Blocks `NODES_EXCLUDE` leaves out, and n8n-mcp's own tool for Execute Command | 8 | Our n8n never loads them. |
| `mcpRegistryClientTool`, `e2eTest`, `e2eTestTool`, `dynamicCredentialCheck` | 4 | Our n8n hides them or turns their module off. |
| AI Agent version 2.3 | 1 row | n8n's Agent maps the key 2.3 to a class whose own versions are 2, 2.1 and 2.2, so n8n never serves 2.3. |

The step fails the build if it would remove a block's newest version. That would mean the packages and the catalogue come from different n8n releases.

The rebuild loaded 569 block classes (444 + 125) and made 270 tool variants, with no failures and no stubbed dependency (`rebuild-summary.txt`). After the finish step, the database holds 827 blocks, 634 version rows, docs for 707 blocks and all 2,352 templates. It is 44.6 MB, where the bundled one is 85.9 MB.

The stamp of this build. The digest covers one line per block, with its name and its versions.

```json
{
  "n8n": "2.42.6",
  "n8n-nodes-base": "2.42.4",
  "@n8n/n8n-nodes-langchain": "2.42.4",
  "n8n-mcp": "2.104.2",
  "blocks": 827,
  "blocks_sha256": "92e741346aeeb41f411dc3cacee19bba37f4344cc16836799cbffeb983046ca3"
}
```

## The check

`scripts/check-n8n-mcp-matches.sh` builds the image, or takes one, and fails unless all of these hold (`scripts/n8n_mcp_match.py`, with 12 tests in `scripts/test_n8n_mcp_match.py`).

- The stamp names the n8n, n8n-nodes-base and @n8n/n8n-nodes-langchain versions that the pinned n8n image runs.
- The stamp's digest is the digest of the blocks in the image's database.
- The seed copy and the running copy hold the same blocks.
- n8n-mcp holds every block in the catalogue and no other. Our node pack's 8 blocks and n8n's 10 human-in-the-loop tools (`...HitlTool`) may be missing, because n8n-mcp's rebuild reads neither.
- Each block has the same typeVersions in both. A tool variant n8n-mcp makes itself holds one version, and that version must be one our n8n has.

CI runs it in the `n8n-node-pack` job after pack smoke, and checks that `deploy/n8n-mcp/Dockerfile` rebuilds from the pin in `infra/public-images.json`.

Results:

- Our image passes (`check-pass.txt`).
- The stock image fails with 3,101 problems (`check-fail-stock.txt`). It has no stamp. 112 blocks have other versions, among them If, Filter, Extract from File, Switch and Postgres. 2,988 blocks are ones our n8n doesn't serve, and 15 of those are n8n's own.

## The runtime guard

n8n-mcp has no route or tool that could hand the stamp to the runtime without patching its code. So the runtime checks what matters instead. Before it offers the knowledge tools, the drafter's knowledge client asks n8n-mcp's `get_node` for the versions of nine blocks. They are If, Filter, Extract from File, HTTP Request, Edit Fields, Code, Switch, Merge and Schedule Trigger. It compares them with the catalogue it carries, which is stamped with the n8n pin. When they differ, the draft goes on without the knowledge tools and the runtime logs which blocks differ. It asks once for each catalogue. When n8n-mcp can't answer, it asks again for the next draft. The knowledge eval runs the same check and refuses to start before any model call.

This needs no second copy of the n8n version in a setting such as `DRAFTER_KNOWLEDGE_N8N_VERSION`, because the catalogue already names the pin.

Against the two servers (`runtime-probe.txt`), our image matches. The stock image doesn't. It gives If and Filter at 2.4, Extract from File at 1.2 and Switch at 3.5.

## get_node on the matched server

Both servers ran locally on 127.0.0.1, in HTTP mode with telemetry off (`get-node.txt`).

| Block | Ours | Stock 2.104.2 |
|---|---|---|
| If, versions | 2.3, 2.2, 2.1, 2, 1 | 2.4, 2.3, 2.2, 2.1, 2, 1 |
| If, current | 2.3 | 2.4 |
| Extract from File, versions | 1.1, 1 | 1.2, 1.1, 1 |
| Extract from File, current | 1.1 | 1.2 |

On the matched server, `search_templates` still finds templates and `get_node` in docs mode still gives the If block's page. `search_nodes` for "execute command" doesn't list Execute Command, and no community block shows.

## Rerun it

```sh
scripts/check-n8n-mcp-matches.sh                    # builds deploy/n8n-mcp/Dockerfile and checks it
scripts/check-n8n-mcp-matches.sh <image>            # checks an image already built
python3 -I -B -m unittest discover -s scripts -p test_n8n_mcp_match.py
```

To run the knowledge eval against the matched server on this machine, from the repo root:

```sh
docker build -f deploy/n8n-mcp/Dockerfile -t wab/n8n-mcp:dev .
scripts/check-n8n-mcp-matches.sh wab/n8n-mcp:dev
token=$(openssl rand -hex 24)
docker run -d --rm --name wab-n8n-mcp-eval -p 127.0.0.1:3000:3000 \
  -e MCP_MODE=http -e PORT=3000 -e AUTH_TOKEN="$token" -e N8N_MCP_TELEMETRY_DISABLED=true \
  -e DISABLED_TOOLS="$(docker compose -f deploy/compose.yaml --profile knowledge config --no-interpolate --format json | jq -r '.services["n8n-mcp"].environment.DISABLED_TOOLS')" \
  --read-only --tmpfs /app/data:size=256m,mode=1777 --tmpfs /tmp:size=16m \
  --cap-drop ALL --security-opt no-new-privileges:true wab/n8n-mcp:dev
DRAFTER_KNOWLEDGE_URL=http://host.docker.internal:3000/mcp DRAFTER_KNOWLEDGE_TOKEN="$token" \
  EVAL_JOBS=workflow_draft_knowledge,workflow_draft_long_knowledge scripts/evals.sh
docker stop wab-n8n-mcp-eval
```

The eval refuses to start when the server gives other block versions than the catalogue.
