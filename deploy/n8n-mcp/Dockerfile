# syntax=docker/dockerfile:1
# n8n-mcp's knowledge tools (ADR 0060) with its database rebuilt from the blocks of our pinned n8n,
# so search_nodes and get_node describe the blocks and versions our n8n runs. The rebuild reads
# n8n's own packages from the pinned image, so the versions match by construction.
# It keeps only the blocks and versions contracts/n8n/catalogue.json says our n8n serves.
# Build from the repo root: docker build -f deploy/n8n-mcp/Dockerfile -t wab/n8n-mcp .
# scripts/check-n8n-mcp-matches.sh checks the result against contracts/n8n/catalogue.json.

# The pin in infra/public-images.json, as deploy/n8n/Dockerfile builds on. CI checks they match.
FROM n8nio/n8n:2.42.6@sha256:526daa38b68e923cc00c5280d18b4da5d489f115a73bdbf3b8e452b184197a9a AS n8n

FROM ghcr.io/czlonkowski/n8n-mcp:2.104.2@sha256:4473ab16c90c8b9da76b6ef25b888e5afe95e8109944eb0ccbdfb15a49a798c5 AS mcp

FROM mcp AS rebuild
USER root
# n8n-mcp's rebuild script reads this schema, which its image leaves out. It is the file of the
# commit tagged v2.104.2, and every statement in it is CREATE ... IF NOT EXISTS.
ADD --checksum=sha256:0e398f5cccaf332596994291e7c37587ee868527e4351aa5a72dbd5e2aeba867 \
  https://raw.githubusercontent.com/czlonkowski/n8n-mcp/c8e7e467d48a7e98b967796d38ab9ae2a3542658/src/database/schema.sql \
  /app/src/database/schema.sql
COPY deploy/n8n-mcp/n8n-match.cjs contracts/n8n/catalogue.json /opt/wab/
# The rebuild starts from the bundled database, so the templates stay: it replaces only n8n's own
# blocks, with those it loads from the n8n packages mounted here. Nothing is fetched.
RUN --mount=type=bind,from=n8n,source=/usr/local/lib/node_modules/n8n,target=/opt/n8n \
  mkdir /work \
  && cp /app/.db-seed/nodes.db /work/nodes.db \
  && NODE_PATH=/opt/n8n/node_modules NODE_DB_PATH=/work/nodes.db node dist/scripts/rebuild.js >/work/rebuild.log \
  && node /opt/wab/n8n-match.cjs finish \
    /work/nodes.db /app/.db-seed/nodes.db /opt/n8n /opt/wab/catalogue.json /work/n8n-match.json

FROM mcp
# The start script copies the seed into /app/data when that is an empty mount, and uses
# /app/data/nodes.db as it is otherwise, so both are ours.
COPY --from=rebuild --chown=nodejs:nodejs /work/nodes.db /app/.db-seed/nodes.db
COPY --from=rebuild --chown=nodejs:nodejs /work/nodes.db /app/data/nodes.db
COPY --from=rebuild /work/n8n-match.json /app/n8n-match.json
# The upstream image's own user. Only the rebuild stage above runs as root.
USER nodejs
