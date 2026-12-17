#!/usr/bin/env bash
# Checks n8n's guards in deploy/compose.yaml (ADR 0051, spike P9, build step 12), as compose
# renders the file:
# - bootstrap gets each guard n8n gets, with the same value, so its check is a check of n8n;
# - NODES_EXCLUDE leaves out every block in platform-api's n8n_blocks.LEFT_OUT, each of which
#   reaches n8n's own secrets, disk or host;
# - n8n has no allow list (NODES_INCLUDE) and none of the settings that must stay unset;
# - n8n publishes its port on the laptop only, and its task runner's broker listens only on its
#   address on the runners network;
# - n8n-runners runs the runner pin in infra/public-images.json, holds none of n8n's secrets,
#   sits only on the runners network, which has no way out, and starts again by itself, here and
#   in deploy/compose.simulation.yaml;
# - n8n's limit for each try of a block's read is the one platform-api's stop words say, here, in
#   deploy/compose.simulation.yaml and in Terraform;
# - n8n's SSRF protection (ADR 0059, amended 3 Dec 2026) is on, with one blocked list, in this file,
#   with deploy/compose.e2e.yaml laid over it, in deploy/compose.simulation.yaml and in Terraform,
#   and each n8n allows by name only the host its blocks' API is at and that stack's mocks, and
#   none of the platform's own host names (compose only: on Container Apps the allowed name is
#   platform-api's, and infra/envs/dev/tests/n8n.tftest.hcl checks every app refuses a caller
#   without its key);
# - n8n calls platform-api at the door platform-api reads from the same WAB_API_URL, an alias on
#   a network that n8n and platform-api alone sit on, with no way out, and the platform's own
#   addresses hold every service that shares a network with n8n (DG-NET);
# - no service publishes the metrics port, 9464, only n8n and Prometheus hold n8n's metrics key, n8n doesn't hold
#   the other services' key, and nothing changes which numbers our n8n image shows (ADR 0073).
# infra/envs/dev/tests/n8n.tftest.hcl checks the same of Terraform. Needs Docker, jq and python3.
set -euo pipefail
cd "$(dirname "$0")/.."

# platform-api's settings.N8N_GUARDED, which bootstrap reads.
guards='["NODES_EXCLUDE","N8N_BLOCK_ENV_ACCESS_IN_NODE","N8N_RUNNERS_MODE","N8N_EXPRESSION_ENGINE","N8N_DEPRECATED_NODES_BLOCK","N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES","N8N_RESTRICT_FILE_ACCESS_TO"]'
unset_on_n8n='["NODES_INCLUDE","NODE_FUNCTION_ALLOW_BUILTIN","NODE_FUNCTION_ALLOW_EXTERNAL","N8N_RUNNERS_INSECURE_MODE","NODE_TLS_REJECT_UNAUTHORIZED"]'
runner_may_hold='["N8N_RUNNERS_TASK_BROKER_URI","N8N_RUNNERS_AUTH_TOKEN","N8N_RUNNERS_AUTO_SHUTDOWN_TIMEOUT","GENERIC_TIMEZONE"]'
# n8n_blocks.py reads in nothing but the standard library, so it loads without platform-api's
# packages.
left_out=$(python3 -I -c '
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("n8n_blocks", sys.argv[1])
blocks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blocks)
print(json.dumps(sorted(blocks.LEFT_OUT)))
' platform-api/src/platform_api/orchestration/n8n_blocks.py)

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# Each setting compose insists on gets a made-up value, so the file renders without deploy/.env.
grep -oE '\$\{[A-Z0-9_]+:\?' deploy/compose.yaml | sort -u | sed -E 's/^\$\{([A-Z0-9_]+):\?$/\1=made-up/' >"$work/env"
docker compose --env-file "$work/env" -f deploy/compose.yaml config --format json >"$work/config.json"

status=0
pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*" >&2; status=1; }

differ=$(jq -c --argjson g "$guards" '[$g[] as $name | select(.services.n8n.environment[$name] == null or .services.n8n.environment[$name] != .services.bootstrap.environment[$name]) | $name]' "$work/config.json")
if [ "$differ" = "[]" ]; then
  pass "n8n and bootstrap get the same $(jq length <<<"$guards") guards."
else
  fail "n8n and bootstrap differ on, or n8n lacks, $differ."
fi

missing=$(jq -c --argjson want "$left_out" '$want - (.services.n8n.environment.NODES_EXCLUDE // "[]" | fromjson)' "$work/config.json")
if [ "$missing" = "[]" ]; then
  pass "NODES_EXCLUDE leaves out all $(jq length <<<"$left_out") blocks that reach n8n's own secrets, disk or host."
else
  fail "NODES_EXCLUDE leaves in $missing."
fi

present=$(jq -c --argjson u "$unset_on_n8n" '[$u[] as $name | select(.services.n8n.environment[$name] != null) | $name]' "$work/config.json")
if [ "$present" = "[]" ]; then
  pass "n8n has none of $unset_on_n8n."
else
  fail "n8n sets $present."
fi

hosts=$(jq -c '[.services.n8n.ports[]?.host_ip] | unique' "$work/config.json")
if [ "$hosts" = '["127.0.0.1"]' ]; then
  pass "n8n publishes its port on the laptop only."
else
  fail "n8n publishes its port on $hosts."
fi

broker=$(jq -r '[(.services.n8n.environment.N8N_RUNNERS_BROKER_LISTEN_ADDRESS // "unset"), (.services.n8n.entrypoint // [] | join(" ") | test("lookup\\(.n8n-broker.")), (.services.n8n.networks.runners.aliases // [] | index("n8n-broker") != null), .services["n8n-runners"].environment.N8N_RUNNERS_TASK_BROKER_URI] | @tsv' "$work/config.json")
if [ "$broker" = "$(printf 'unset\ttrue\ttrue\thttp://n8n-broker:5679')" ]; then
  pass "n8n's broker listens only on its address on the runners network, where n8n-runners calls it."
else
  fail "n8n's broker: listen address, its own lookup, its alias and the runner's address are $broker."
fi

pin=$(jq -r '."n8n-runners" | "\(.repository | sub("^library/"; "")):\(.tag)@\(.digest)"' infra/public-images.json)
image=$(jq -r '.services["n8n-runners"].image' "$work/config.json")
if [ "$image" = "$pin" ]; then
  pass "n8n-runners runs the pin $pin."
else
  fail "n8n-runners runs $image, not the pin $pin."
fi

extra=$(jq -c --argjson may "$runner_may_hold" '(.services["n8n-runners"].environment // {} | keys) - $may' "$work/config.json")
if [ "$extra" = "[]" ]; then
  pass "n8n-runners holds only its broker's address, its token and its runners' own settings."
else
  fail "n8n-runners also holds $extra."
fi

networks=$(jq -c '(.services["n8n-runners"].networks // {}) | keys' "$work/config.json")
internal=$(jq -r '.networks.runners.internal // false' "$work/config.json")
if [ "$networks" = '["runners"]' ] && [ "$internal" = true ]; then
  pass "n8n-runners sits only on the runners network, which has no way out."
else
  fail "n8n-runners sits on $networks, and the runners network is internal: $internal."
fi

# n8n's own blocks give up on a source after this long a try (ADR 0056), and platform-api's stop
# words say that limit. It is read from source_stops.py without running the module.
said=$(python3 -I -c '
import ast, sys
tree = ast.parse(open(sys.argv[1]).read())
print(next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "REQUEST_LIMIT_SECONDS"))
' platform-api/src/platform_api/monitoring/source_stops.py)
limit=$(jq -r '.services.n8n.environment.WAB_REQUEST_TIMEOUT_SECONDS // "unset"' "$work/config.json")
# The simulation n8n (ADR 0054) renders with its own made-up SIM_ settings, as
# scripts/simulation_isolation.py renders it.
grep -oE '\$\{[A-Z0-9_]+:\?' deploy/compose.simulation.yaml | sort -u | sed -E 's/^\$\{([A-Z0-9_]+):\?$/\1=made-up/' >"$work/sim.env"
docker compose --env-file "$work/sim.env" -f deploy/compose.simulation.yaml config --format json >"$work/sim.json"
sim=$(jq -r '.services.n8n.environment.WAB_REQUEST_TIMEOUT_SECONDS // "unset"' "$work/sim.json")
# The runner's launcher can exit and stay down, and Code then waits on a runner that never comes
# (DG-S2, raw/sandbox-runner.log), so Docker starts it again.
restarts=$(jq -rs '[.[] | .services["n8n-runners"].restart // "no"] | @tsv' "$work/config.json" "$work/sim.json")
if [[ "$restarts" =~ ^(always|unless-stopped)$'\t'(always|unless-stopped)$ ]]; then
  pass "n8n-runners starts again by itself, in the platform's stack and the simulation's."
else
  fail "n8n-runners restarts with $restarts in the platform's stack and the simulation's, so a launcher that exits stays down."
fi
# Terraform's n8n and simulation n8n both read the one local.
terraform=$(sed -nE 's/^ *n8n_request_timeout_seconds *= *"([0-9]+)".*/\1/p' infra/envs/dev/main.tf)
used=$(cat infra/envs/dev/main.tf infra/envs/dev/simulation.tf | grep -cE '^ *WAB_REQUEST_TIMEOUT_SECONDS *= *local\.n8n_request_timeout_seconds$' || true)
if [ "$limit" = "$said" ] && [ "$sim" = "$said" ] && [ "$terraform" = "$said" ] && [ "$used" = 2 ]; then
  pass "n8n and the simulation n8n give up on a read after $said seconds a try, in compose and Terraform, as the stop words say."
else
  fail "The stop words say $said seconds a try, but n8n has $limit and the simulation n8n $sim in compose, and Terraform has ${terraform:-unset} for $used of its 2 n8n apps."
fi

# The metrics pages (ADR 0073). n8n runs people's blocks, so its key must open no other page.
docker compose --env-file "$work/env" -f deploy/compose.yaml --profile service-health config --format json >"$work/health.json"
found=$(jq -r '
  .services as $s | ($s.n8n.environment // {}) as $env
  | [ ([$s | to_entries[] | select([.value.ports[]?.target] | index(9464)) | .key] | if . == [] then empty else "\(join(", ")) publish port 9464" end),
      (if $env | has("WAB_N8N_METRICS_KEY") then empty else "n8n does not read WAB_N8N_METRICS_KEY" end),
      (if $env | has("WAB_METRICS_KEY") then "n8n holds the key of the other pages" else empty end),
      ([$s | to_entries[] | select(.key != "n8n" and .key != "prometheus" and (.value.environment // {} | has("WAB_N8N_METRICS_KEY"))) | .key] | if . == [] then empty else "\(join(", ")) hold n8n'"'"'s key" end),
      ([$env | keys[] | select(startswith("N8N_METRICS"))] | if . == [] then empty else "\(join(", ")) change which numbers n8n shows" end) ]
  | join("; ")' "$work/health.json")
if [ -z "$found" ]; then
  pass "The metrics pages stay inside, and n8n's has a key of its own."
else
  fail "The metrics pages: $found."
fi

# n8n's SSRF protection (ADR 0059, amended 3 Dec 2026). The e2e stack renders with the same made-up
# settings, and those compose.e2e.yaml insists on.
grep -ohE '\$\{[A-Z0-9_]+:\?' deploy/compose.yaml deploy/compose.e2e.yaml | sort -u | sed -E 's/^\$\{([A-Z0-9_]+):\?$/\1=made-up/' >"$work/e2e.env"
docker compose --env-file "$work/e2e.env" -f deploy/compose.yaml -f deploy/compose.e2e.yaml config --format json >"$work/e2e.json"
blocked=$(jq -r '.services.n8n.environment.N8N_SSRF_BLOCKED_IP_RANGES // "unset"' "$work/config.json")
if [[ "$blocked" == default,* ]] && [[ ",$blocked," == *,100.64.0.0/10,* ]] && [[ ",$blocked," == *,168.63.129.16/32,* ]]; then
  pass "n8n's SSRF protection refuses n8n's own ranges, Container Apps' shared range and Azure's platform address."
else
  fail "n8n's SSRF blocked list is $blocked, which lacks n8n's default, 100.64.0.0/10 or 168.63.129.16/32."
fi
# Each stack's n8n: protection on, the platform's blocked list, no address let through by its
# range, and only its API's host and its own mocks (a service named mock-*, or an alias of one)
# allowed by name.
for stack in config sim e2e; do
  label=${stack/config/platform}
  found=$(jq -r --arg blocked "$blocked" '
    .services as $s
    | ($s.n8n.environment // {}) as $env
    | ($env.WAB_API_URL // "" | capture("^https?://(?<h>[^:/]+)").h // "none") as $api
    | ([$s | to_entries[] | select(.key | startswith("mock-")) | .key, (.value.networks // {} | .[]? | .aliases? // [] | .[])]) as $mocks
    | ([$s | to_entries[] | select(.key | startswith("mock-") | not) | .key, (.value.networks // {} | .[]? | .aliases? // [] | .[])] - [$api]) as $platform
    | ($env.N8N_SSRF_ALLOWED_HOSTNAMES // "" | split(",") | map(select(. != ""))) as $allowed
    | [ (if $env.N8N_SSRF_PROTECTION_ENABLED == "true" then empty else "protection is not on" end),
        (if $env.N8N_SSRF_BLOCKED_IP_RANGES == $blocked then empty else "its blocked list differs from the platform n8n'"'"'s" end),
        (if $env.N8N_SSRF_ALLOWED_IP_RANGES == null then empty else "it lets addresses through by range" end),
        (if ($allowed | index($api)) != null then empty else "it does not allow its API'"'"'s host \($api)" end),
        ($allowed - [$api] - $mocks | if length == 0 then empty else "it also allows \(join(","))" end),
        ([$allowed[] | select(. as $name | $platform | index($name))] | if length == 0 then empty else "it allows the platform'"'"'s own \(join(","))" end) ]
    | join("; ")' "$work/$stack.json")
  if [ -z "$found" ]; then
    pass "The $label n8n has SSRF protection on, allowing by name only $(jq -r '.services.n8n.environment.N8N_SSRF_ALLOWED_HOSTNAMES' "$work/$stack.json")."
  else
    fail "The $label n8n's SSRF protection: $found."
  fi
done
# n8n's door into platform-api (DG-NET). platform-api reads the same WAB_API_URL as n8n, so it
# answers there only what n8n calls, and that host is platform-api's alias on one network that
# n8n and platform-api alone sit on, with no way out, so it reaches no port of anyone else's.
for stack in config e2e; do
  label=${stack/config/platform}
  found=$(jq -r '
    .services as $s | .networks as $n
    | ($s.n8n.environment.WAB_API_URL // "") as $url
    | ($url | capture("^https?://(?<h>[^:/]+)").h // "none") as $host
    | [$s | to_entries[] | select([.value.networks // {} | .[]? | .aliases? // [] | .[]] | index($host)) | .key] as $holders
    | [$s["platform-api"].networks // {} | to_entries[] | select(.value.aliases? // [] | index($host)) | .key] as $doors
    | [ (if $s["platform-api"].environment.WAB_API_URL == $url then empty else "platform-api reads WAB_API_URL as \($s["platform-api"].environment.WAB_API_URL // "unset"), not n8n'"'"'s \($url)" end),
        (if $s["platform-api"].environment.WAB_API_OWN_NETWORK == "true" then empty else "platform-api doesn'"'"'t set WAB_API_OWN_NETWORK=true, so a door host with no address of its own would not stop its start" end),
        (if $holders == ["platform-api"] then empty else "\($host) is an alias of [\($holders | join(","))], not of platform-api alone" end),
        (if ($doors | length) == 1 then empty else "platform-api holds \($host) on \($doors | length) networks, not one" end),
        ($doors[] as $net | [$s | to_entries[] | select(.value.networks // {} | has($net)) | .key] | sort | if . == ["n8n", "platform-api"] then empty else "the \($net) network holds \(join(","))" end),
        ($doors[] as $net | if $n[$net].internal == true then empty else "the \($net) network has a way out" end) ]
    | join("; ")' "$work/$stack.json")
  if [ -z "$found" ]; then
    pass "The $label n8n calls platform-api at $(jq -r '.services.n8n.environment.WAB_API_URL' "$work/$stack.json"), a door of its own on a network the two share alone."
  else
    fail "The $label n8n's door into platform-api: $found."
  fi
done
# Terraform's two n8n apps both merge the one local, which holds the same blocked list.
terraform_blocked=$(sed -nE 's/^ *N8N_SSRF_BLOCKED_IP_RANGES *= *"([^"]+)".*/\1/p' infra/envs/dev/main.tf)
terraform_on=$(sed -nE 's/^ *N8N_SSRF_PROTECTION_ENABLED *= *"([^"]+)".*/\1/p' infra/envs/dev/main.tf)
merged=$(cat infra/envs/dev/main.tf infra/envs/dev/simulation.tf | grep -cE '^ *(env = merge\(local\.n8n_guards, )?local\.n8n_ssrf,' || true)
allowed=$(cat infra/envs/dev/main.tf infra/envs/dev/simulation.tf | grep -cE '^ *N8N_SSRF_ALLOWED_HOSTNAMES *=' || true)
if [ "$terraform_on" = true ] && [ "$terraform_blocked" = "$blocked" ] && [ "$merged" = 2 ] && [ "$allowed" = 2 ]; then
  pass "Terraform's 2 n8n apps get the same SSRF protection, each with its own allowed hosts."
else
  fail "Terraform's SSRF protection is ${terraform_on:-unset} with ${terraform_blocked:-no list}, merged into $merged and given allowed hosts in $allowed of its 2 n8n apps."
fi

# The platform's own addresses (DG-NET) hold every service that shares a network with n8n, with
# every profile on: a URL platform-api's settings name, or a name on its PLATFORM_SERVICES.
docker compose --env-file "$work/env" -f deploy/compose.yaml --profile '*' config --format json >"$work/full.json"
unlisted=$(jq -c '
  .services as $s
  | ($s.n8n.networks // {} | keys) as $nets
  | [$s | to_entries[] | select(.key != "n8n" and (.key | startswith("mock-") | not))
      | select(.value.networks // {} | keys | any(. as $k | $nets | index($k)))
      | .key, (.value.networks // {} | to_entries[] | select(.key as $k | $nets | index($k)) | .value.aliases? // [] | .[])] as $neighbours
  | [$s["platform-api"].environment | to_entries[] | .value | strings | capture("://([^/@]*@)?(?<h>[^/:?,]+)").h?] as $named
  | ($s["platform-api"].environment.PLATFORM_SERVICES // "" | split(",")) as $listed
  | $neighbours - $named - $listed | unique' "$work/full.json")
if [ "$unlisted" = "[]" ]; then
  pass "The platform's own addresses hold every service that shares a network with n8n."
else
  fail "platform-api's settings and PLATFORM_SERVICES leave out $unlisted, which share a network with n8n."
fi

# Terraform's n8n and platform-api read the one door, which infra/envs/dev/tests/n8n.tftest.hcl
# also checks opens only inside the environment.
door=$(grep -cE '^ *WAB_API_URL *= *local\.blocks_api_url$' infra/envs/dev/main.tf || true)
if [ "$door" = 2 ]; then
  pass "Terraform's n8n and platform-api both read n8n's door from local.blocks_api_url."
else
  fail "Terraform's n8n and platform-api read local.blocks_api_url in $door of 2 places."
fi

exit "$status"
