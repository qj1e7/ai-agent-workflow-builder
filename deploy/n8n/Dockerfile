# syntax=docker/dockerfile:1
# Build from the repo root: docker build -f deploy/n8n/Dockerfile -t wab/n8n .
# Node 26, as in n8n-node-pack/.nvmrc and in n8n 2.42.6 itself.
FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS build
WORKDIR /pack
COPY n8n-node-pack/package.json n8n-node-pack/package-lock.json n8n-node-pack/.npmrc ./
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts
COPY n8n-node-pack/tsconfig.json n8n-node-pack/tsconfig.build.json ./
COPY n8n-node-pack/src ./src
RUN npm run build

# The base pin is also in infra/public-images.json; the n8n-node-pack CI job checks they match.
FROM n8nio/n8n:2.42.6@sha256:526daa38b68e923cc00c5280d18b4da5d489f115a73bdbf3b8e452b184197a9a
# Outside /home/node/.n8n, which is a volume, so a new image always brings its own pack.
COPY --from=build /pack/dist /opt/wab/n8n-nodes-wab
ENV N8N_CUSTOM_EXTENSIONS=/opt/wab/n8n-nodes-wab
# A read by n8n's own blocks (GET, HEAD or OPTIONS) waits on a source for
# WAB_REQUEST_TIMEOUT_SECONDS a try, not n8n's fixed 300 s (ADR 0056). The build fails unless the
# script finds where n8n sets that limit.
USER root
COPY deploy/n8n/request-limit.mjs /tmp/request-limit.mjs
RUN node /tmp/request-limit.mjs /usr/local/lib/node_modules/n8n && rm /tmp/request-limit.mjs
# n8n's metrics page moves off the editor's port to 9464, and opens only with WAB_N8N_METRICS_KEY
# (ADR 0073). The build fails unless the script finds where n8n puts the page. The page counts
# requests by method and status. Every n8n setting that would add a workflow's name or id, a path or
# a webhook stays at its default, off. n8n's own count of runs stays off too: it has test runs in it.
COPY deploy/n8n/metrics-page.cjs /opt/wab/metrics-page.cjs
COPY deploy/n8n/metrics-port.mjs /tmp/metrics-port.mjs
RUN node /tmp/metrics-port.mjs /usr/local/lib/node_modules/n8n && rm /tmp/metrics-port.mjs
ENV N8N_METRICS=true \
    N8N_METRICS_INCLUDE_API_ENDPOINTS=true \
    N8N_METRICS_INCLUDE_API_METHOD_LABEL=true \
    N8N_METRICS_INCLUDE_API_STATUS_CODE_LABEL=true \
    N8N_METRICS_INCLUDE_WORKFLOW_EXECUTION_DURATION=false
# n8n trusts the company's own certificates on top of the public ones, and does not start when
# COMPANY_CERTIFICATES can't be used (ADR 0071, section 9).
COPY deploy/n8n/company-certificates.cjs /opt/wab/company-certificates.cjs
COPY --chmod=755 deploy/n8n/start.sh /opt/wab/start.sh
ENTRYPOINT ["tini", "--", "/opt/wab/start.sh"]
USER node
