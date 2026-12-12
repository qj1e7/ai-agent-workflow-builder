"""Fails when n8n-mcp's database and our pinned n8n disagree (ADR 0060).
scripts/check-n8n-mcp-matches.sh gathers what it reads from the images. The rules:

- The stamp the image was built with names the n8n, n8n-nodes-base and @n8n/n8n-nodes-langchain
  versions the pinned n8n image runs, and the digest of the blocks in its database.
- The database the image seeds from and the one it runs as it is hold the same blocks.
- n8n-mcp holds every block contracts/n8n/catalogue.json lists, and no other. Our node pack's
  blocks (CUSTOM.) and n8n's human-in-the-loop tools (...HitlTool) may be missing, since n8n-mcp's
  rebuild reads neither.
- Each block has the same typeVersions in both. A tool n8n-mcp makes of a block itself holds one
  version, which must be one our n8n has.

Usage: python3 -I -B scripts/n8n_mcp_match.py <catalogue> <packages> <stamp> <seed list> <data list>
Each is a JSON file. The stamp is null when the image has none. Pure but for main."""

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

PACKAGES = ("n8n", "n8n-nodes-base", "@n8n/n8n-nodes-langchain")
OURS = "CUSTOM."
NOT_MADE = "HitlTool"
SHOWN = 25

type Json = Mapping[str, Any]


def _versions(versions: set[float]) -> str:
    return ", ".join(f"{v:g}" for v in sorted(versions))


def served(catalogue: Json) -> dict[str, set[float]]:
    """Each block our n8n serves, but our node pack's, with its typeVersions."""
    return {
        name: {float(v) for group in block["versions"] for v in group["versions"]}
        for name, block in catalogue["blocks"].items()
        if not name.startswith(OURS)
    }


def problems(
    catalogue: Json, packages: Json, stamp: Json | None, seed: Json, data: Json
) -> list[str]:
    found: list[str] = []
    if stamp is None:
        found.append("The image has no stamp, so it was not built from deploy/n8n-mcp/Dockerfile.")
    else:
        found += [
            f"n8n-mcp's database was built from {name} {stamp.get(name)}, but the pinned n8n runs "
            f"{packages[name]}."
            for name in PACKAGES
            if stamp.get(name) != packages[name]
        ]
        if stamp.get("blocks_sha256") != seed["sha256"]:
            found.append("The stamp doesn't describe the blocks in the image's database.")
    if data["blocks"] != seed["blocks"]:
        found.append("The database n8n-mcp runs is not the one it seeds from.")

    ours = served(catalogue)
    theirs = {name: {float(v) for v in versions} for name, versions in seed["blocks"].items()}
    made = set(seed["variants"])
    for name in sorted(ours.keys() & theirs.keys()):
        agrees = theirs[name] <= ours[name] if name in made else theirs[name] == ours[name]
        if not agrees:
            found.append(
                f"{name}: n8n-mcp has versions {_versions(theirs[name])}, "
                f"our n8n has {_versions(ours[name])}."
            )
    found += [
        f"{name}: our n8n serves it, n8n-mcp doesn't have it."
        for name in sorted(ours.keys() - theirs.keys())
        if not name.endswith(NOT_MADE)
    ]
    found += [
        f"{name}: n8n-mcp has it, our n8n doesn't serve it."
        for name in sorted(theirs.keys() - ours.keys())
    ]
    return found


def main(argv: Sequence[str]) -> int:
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    catalogue, packages, stamp, seed, data = (json.loads(Path(p).read_text()) for p in argv)
    found = problems(catalogue, packages, stamp, seed, data)
    if found:
        for line in found[:SHOWN]:
            print(line, file=sys.stderr)
        if len(found) > SHOWN:
            print(f"And {len(found) - SHOWN} more.", file=sys.stderr)
        print(
            f"n8n-mcp's database doesn't match our n8n {packages['n8n']}, with {len(found)} "
            "problems. Build deploy/n8n-mcp/Dockerfile again.",
            file=sys.stderr,
        )
        return 1
    left = len(catalogue["blocks"]) - len(seed["blocks"])
    print(
        f"n8n-mcp's database holds {len(seed['blocks'])} blocks, each at the versions our n8n "
        f"{packages['n8n']} serves, from n8n-nodes-base {packages['n8n-nodes-base']} and "
        f"@n8n/n8n-nodes-langchain {packages['@n8n/n8n-nodes-langchain']}. It leaves out {left} "
        "of ours, our node pack's and n8n's human-in-the-loop tools."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
