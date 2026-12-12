# Sourced by up.sh, down.sh and check.sh. The spike's own compose projects and image tag, so no
# wab or wab-sim container, volume, network or image tag is touched.
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../../../../.." && pwd)
export HARNESS_DIR="$here" HARNESS_RAW="$here/../raw" WAB_IMAGE_TAG=dgs2
export SIMULATION_LINK_NETWORK=dgs2-sim_link
project=dgs2
sim_project=dgs2-sim
platform=(docker compose -p "$project" -f deploy/compose.yaml -f deploy/compose.e2e.yaml
  -f "$here/compose.harness.yaml")
linked=("${platform[@]}" -f deploy/compose.simulation-link.yaml)
sim=(env SIM_PROJECT="$sim_project" SIM_LINK="$project" SIM_BUILD=0 scripts/simulation.sh)
