#!/usr/bin/env bash
# Checks the published editor (deploy/compose.simulation-editor.yaml) on a throwaway sandbox stack
# of its own, as run.sh starts one, and writes what it saw to output/editor.txt:
# - the isolation check on the running stack, which now covers the editor: its one port on
#   127.0.0.1, its own network holding it alone, and no way to it from n8n or the gateway;
# - Docker's own record of the port;
# - from the host, at that port: n8n's health, the editor's page, and a member made through the
#   gateway's account route signing in, as a person would in the browser.
# It builds and pulls nothing, and removes everything it started, by id, at the end.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
project="wab-sim-s3check-$(openssl rand -hex 3)"
out="$here/output"
mkdir -p "$out"
sim="$root/deploy/compose.simulation.yaml"
compose=(docker compose -p "$project" --env-file /dev/null -f "$sim"
  -f "$root/deploy/compose.simulation-editor.yaml" -f "$here/compose.probe.yaml"
  -f "$here/compose.probe-editor.yaml")
for name in $(grep -oE '\$\{SIM_[A-Z0-9_]+:\?' "$sim" | cut -c3- | tr -d ':?' | sort -u); do
  export "$name=$(openssl rand -hex 32)"
done
export SIM_N8N_OWNER_PASSWORD="Aa1$(openssl rand -hex 20)"
export PROBE_SOURCE="$root/platform-api/src/platform_api"
SIM_EDITOR_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export SIM_EDITOR_PORT

cleanup() {
  {
    echo "project $project"
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
    volumes=""
    for id in $ids; do
      volumes+=" $(docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}' "$id")"
    done
    volumes=$(printf '%s\n' $volumes | sort -u | tr '\n' ' ')
    [ -n "$ids" ] && echo "removing containers:" $ids && docker rm -f $ids >/dev/null
    [ -n "${volumes// /}" ] && echo "removing volumes:" $volumes && docker volume rm $volumes >/dev/null
    networks=$(docker network ls -q --filter "label=com.docker.compose.project=$project")
    [ -n "$networks" ] && echo "removing networks:" $networks && docker network rm $networks >/dev/null
    echo "left behind (each list should be empty):"
    echo "containers: [$(docker ps -aq --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
    echo "networks:   [$(docker network ls -q --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
    echo "volumes:    [$(docker volume ls -q --filter "label=com.docker.compose.project=$project" | tr '\n' ' ')]"
  } 2>&1 | tee "$out/editor-cleanup.txt"
}
trap cleanup EXIT

"${compose[@]}" up --detach --wait --wait-timeout 300 --no-build --pull never \
  postgres n8n n8n-runners gateway mock-github mock-slack editor >"$out/editor-up.txt" 2>&1 || { tail -n 20 "$out/editor-up.txt"; docker logs "$("${compose[@]}" ps --all --quiet editor)" 2>&1 | tail -n 20; exit 1; }
"${compose[@]}" up --detach --no-build --pull never bootstrap >/dev/null 2>&1
docker wait "$("${compose[@]}" ps --all --quiet bootstrap)" >/dev/null
gateway=$("${compose[@]}" ps --quiet gateway)
editor=$("${compose[@]}" ps --quiet editor)
base="http://sandbox.localhost:$SIM_EDITOR_PORT"

status=0
{
  echo "== Docker's record of the editor's port (the host port is picked free for this run)"
  docker port "$editor" | sed "s/:$SIM_EDITOR_PORT\$/:<port>/"
  echo "== every published port in the project"
  for id in $(docker ps -q --filter "label=com.docker.compose.project=$project"); do
    service=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")
    ports=$(docker port "$id" | sed "s/:$SIM_EDITOR_PORT\$/:<port>/" | tr '\n' ' ')
    echo "$service: ${ports:-none}"
  done
  echo "== from the host, at sandbox.localhost:<port>, which resolves to this machine"
  echo "GET /healthz: $(curl -s -o /dev/null -w '%{http_code}' "$base/healthz")"
  echo "GET /signin: $(curl -s -o /dev/null -w '%{http_code} %{content_type}' "$base/signin")"
  echo "== what the editor refuses, asked at 127.0.0.1:<port>"
  ask() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
  local_url="http://127.0.0.1:$SIM_EDITOR_PORT"
  echo "GET /healthz with Host 127.0.0.1:<port>: $(ask "$local_url/healthz")"
  echo "GET /healthz with Host localhost:<port>: $(ask -H "Host: localhost:$SIM_EDITOR_PORT" "$local_url/healthz")"
  echo "GET /healthz with Host evil.example (a rebound page): $(ask -H "Host: evil.example" "$local_url/healthz")"
  echo "GET /rest/settings with Origin http://localhost:5678: $(ask -H "Origin: http://localhost:5678" "$base/rest/settings")"
  for path in /webhook/x /webhook-test/x /webhook-waiting/1 /form/x /form-test/x /form-waiting/1 /mcp/x /mcp-test/x /mcp-server/http /api/v1/workflows /.well-known/oauth-authorization-server /WEBHOOK/x /a-prefix-nobody-knows /%77ebhook/x /rest/%2e%2e/webhook/x /rest%2Fwebhook //webhook/x /rest/../webhook/x; do
    echo "GET $path: $(ask --path-as-is "$base$path")"
  done
  echo "POST /rest/x with Transfer-Encoding: chunked: $(ask -X POST -H 'Transfer-Encoding: chunked' --data-binary x "$base/rest/x")"
  # A member made as platform-api makes one, through the gateway's account route.
  link=$(docker exec -i "$gateway" python -I - <<'PY'
import hashlib, hmac, json, os, secrets, time, urllib.request
body = json.dumps({"email": f"editor-{secrets.token_hex(3)}@example.com"}).encode()
path, expires = "/simulation/v1/accounts", int(time.time()) + 120
mac = hmac.new(os.environ["SANDBOX_ROUTES_SECRET"].encode(), f"POST\n{path}\n{expires}\n".encode() + body, hashlib.sha256).hexdigest()
request = urllib.request.Request(f"http://127.0.0.1:8600{path}", body, {"Content-Type": "application/json", "X-Wab-Expires": str(expires), "X-Wab-Signature": mac})
answer = json.load(urllib.request.urlopen(request))
print(answer["email"], answer["set_password_url"])
PY
)
  python3 -I - "$base" $link <<'PY'
import json, secrets, sys, urllib.parse, urllib.request
base, email, link = sys.argv[1:4]
print("the gateway's link points at:", urllib.parse.urlsplit(link).netloc.replace(base.rsplit(":", 1)[1], "<port>"))
token = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)["token"][0]
password = f"Editor-{secrets.token_urlsafe(8)}a1A"
def post(path, value, cookie=""):
    request = urllib.request.Request(base + path, json.dumps(value).encode(), {"Content-Type": "application/json", "Cookie": cookie})
    return urllib.request.urlopen(request)
accept = post("/rest/invitations/accept", {"token": token, "firstName": "E", "lastName": "Probe", "password": password})
print("accept the invitation at sandbox.localhost:<port>:", accept.status)
login = post("/rest/login", {"emailOrLdapLoginId": email, "password": password})
cookie = login.headers.get("Set-Cookie", "").split(";")[0]
print("sign in at sandbox.localhost:<port>:", login.status, "with the cookie", cookie.split("=")[0])
me = urllib.request.urlopen(urllib.request.Request(base + "/rest/projects/personal", headers={"Cookie": cookie}))
print("their own space, read with that sign-in:", me.status, json.load(me)["data"]["type"])
import base64, os, socket
host = urllib.parse.urlsplit(base).netloc
def upgrade(origin):
    key = base64.b64encode(os.urandom(16)).decode()
    sock = socket.create_connection(("127.0.0.1", int(host.rsplit(":", 1)[1])), timeout=10)
    sock.sendall((f"GET /rest/push?pushRef={secrets.token_hex(5)} HTTP/1.1\r\nHost: {host}\r\n"
        f"Origin: {origin}\r\nCookie: {cookie}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    first = sock.recv(200).split(b"\r\n", 1)[0].decode()
    sock.close()
    return first
print("the editor's push WebSocket from its own page:", upgrade(base))
print("the push WebSocket from http://localhost:5678:", upgrade("http://localhost:5678"))
PY
  echo "== the isolation check on the running stack, editor included"
  python3 -I -B "$root/scripts/simulation_isolation.py" --project "$project" | sed "s/$SIM_EDITOR_PORT/<port>/g"
} >"$out/editor.txt" 2>&1 || status=$?
cat "$out/editor.txt"
exit "$status"
