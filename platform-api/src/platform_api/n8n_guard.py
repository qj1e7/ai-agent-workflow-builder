"""What bootstrap checks of n8n before the platform starts on it (ADR 0051, section 2, as spike
P9 and build step 12 settled it).

n8n loads every built-in block but seven, so its own settings are what keep a workflow's code and
files away from n8n's secrets. Bootstrap fails the start unless all of these hold:

- n8n loads every type the class file names and all of our blocks, none of the seven left out,
  and no community or fetched block (`loaded_findings`);
- the settings the deploy gives n8n keep `$env` closed, run code in the external task runner, run
  expressions in n8n's `vm` engine, refuse the deprecated blocks, keep the file blocks out of
  n8n's own folders and `/proc`, and let code load no module of its own choosing
  (`deployed_findings`). The deploy gives bootstrap the same block of settings it gives n8n:
  `x-n8n-guards` in deploy/compose.yaml and `local.n8n_guards` in infra/envs/dev/main.tf;
- what n8n itself shows of those settings agrees (`shown_findings`), and what n8n does when
  bootstrap runs a workflow by hand: it refuses each deprecated block (`DEPRECATED`), refuses an
  expression that reads `$env` with its own words (`env_probe`) while the same block runs a plain
  one (`fields_probe`), keeps an item as it was when an expression writes to it (`item_probe`),
  and runs a Python Code block, which only the external task runner can (`python_probe`). A run
  that doesn't start or doesn't end in time fails the check.

Pure. The folder rules know where n8n's image keeps its own files (`N8NS_FOLDERS`).
"""

import json
import posixpath
from collections.abc import Collection, Mapping, Sequence
from typing import Any, cast

from platform_api.orchestration.n8n_blocks import LEFT_OUT, OURS, SHIPPED, package
from platform_api.orchestration.node_classes import NODE_CLASSES
from platform_api.settings import N8N_GUARDED

SAFE: Mapping[str, str] = {
    "NODES_EXCLUDE": json.dumps(sorted(LEFT_OUT), separators=(",", ":")),
    "N8N_BLOCK_ENV_ACCESS_IN_NODE": "true",
    "N8N_RUNNERS_MODE": "external",
    "N8N_EXPRESSION_ENGINE": "vm",
    "N8N_DEPRECATED_NODES_BLOCK": "true",
    "N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES": "true",
    "N8N_RESTRICT_FILE_ACCESS_TO": "/home/node/.n8n-files",
}
"""The guards as the platform deploys them. bootstrap checks each by its own rule, so another
value that is as safe also passes."""
UNSET = ("NODE_FUNCTION_ALLOW_BUILTIN", "NODE_FUNCTION_ALLOW_EXTERNAL", "N8N_RUNNERS_INSECURE_MODE")
"""Settings n8n must not have at all: the first two let code load Node's modules and npm
packages, also in n8n's own process, and the third drops the runner's own guards."""
WATCHED = N8N_GUARDED
"""The names bootstrap reads from the block of n8n's settings the deploy gives it: each of SAFE
and UNSET."""
HOME = "/home/node"
"""n8n's user's home in its image, where `~` points."""
N8NS_FOLDERS = (
    f"{HOME}/.n8n",
    "/proc",
    "/sys",
    "/dev",
    "/opt/wab",
    "/usr/local/lib/node_modules",
)
"""Where n8n keeps something of its own: its settings, encryption key and the blocks it loads at
start, its environment (/proc), the kernel's views of it, our node pack, and n8n's own code. The
file blocks may use none of them, nor a folder that holds one."""
SYSTEM_FOLDERS = ("/etc", "/root", "/tmp")
"""Folders of the host the file blocks may not use either, nor any folder inside one: its own
settings, root's home, and `/tmp`, where Webhook, Form, Edit Image, SSH and FTP keep other runs'
files while they work."""
FALSE = frozenset({"false", "0"})
"""What n8n's config reads as false (`@n8n/config`'s decorators.js)."""
DEPRECATED = (
    "n8n-nodes-base.function",
    "n8n-nodes-base.functionItem",
    "@n8n/n8n-nodes-langchain.code",
)
"""The blocks that run code inside n8n's own process (spike P9). NODES_EXCLUDE leaves them
out, and n8n refuses them as deprecated while N8N_DEPRECATED_NODES_BLOCK is anything but false,
so bootstrap checks that n8n refuses each, whichever stops it."""
SHOWN = 5


def loaded_findings(served: Collection[str]) -> list[str]:
    """n8n loads every type the class file names and every one of our blocks, neither type left
    out, and no type from a package that isn't n8n's own or ours. A type the file names that n8n
    doesn't load is also how an allow list left in NODES_INCLUDE shows."""
    loaded = set(served)
    findings: list[str] = []
    strangers = sorted(t for t in loaded if not t.startswith(OURS) and package(t) not in SHIPPED)
    if strangers:
        findings.append(
            f"n8n loads {len(strangers)} block(s) that are not n8n’s own or ours, "
            f"{_named(strangers)}: community nodes and fetched blocks stay off"
        )
    if left_in := sorted(LEFT_OUT & loaded):
        findings.append(
            f"n8n loads {', '.join(left_in)}, which NODES_EXCLUDE must leave out: each reaches "
            "n8n’s own secrets, disk or host"
        )
    if missing := sorted(set(NODE_CLASSES.names()) - loaded):
        findings.append(
            f"n8n does not load {len(missing)} block(s) the class file names, {_named(missing)}: "
            "NODES_INCLUDE must be unset, so n8n loads every built-in block"
        )
    return findings


def deployed_findings(settings: Mapping[str, str]) -> list[str]:
    """Each guard the deploy's settings for n8n break."""
    findings: list[str] = []
    said = {name: value.strip() for name, value in settings.items()}
    if missing := sorted(LEFT_OUT - _excluded(said.get("NODES_EXCLUDE"))):
        findings.append(
            f"NODES_EXCLUDE must leave out {', '.join(missing)}, as a JSON list: each reaches "
            "n8n’s own secrets, disk or host"
        )
    if said.get("N8N_BLOCK_ENV_ACCESS_IN_NODE", "").lower() != "true":
        findings.append(
            "N8N_BLOCK_ENV_ACCESS_IN_NODE must be true, or n8n hands its whole environment to "
            "every expression and every block’s code"
        )
    if said.get("N8N_RUNNERS_MODE") != "external":
        findings.append(
            "N8N_RUNNERS_MODE must be external, so code runs in the task runner’s own container "
            "and never in n8n’s"
        )
    if said.get("N8N_EXPRESSION_ENGINE") != "vm":
        findings.append(
            "N8N_EXPRESSION_ENGINE must be vm, or an expression in one block can change the items "
            "the blocks after it get, the ids our API checked included"
        )
    for name, why in (
        ("N8N_DEPRECATED_NODES_BLOCK", "Function, Function Item and LangChain Code run in n8n"),
        ("N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES", "the file blocks could reach n8n’s own folders"),
    ):
        if said.get(name, "").lower() in FALSE:
            findings.append(f"{name} must not be false: {why}")
    if "N8N_RESTRICT_FILE_ACCESS_TO" in said:
        findings += folder_findings(said["N8N_RESTRICT_FILE_ACCESS_TO"])
    findings += [
        f"{name} must be unset on n8n, and the deploy sets it" for name in UNSET if name in said
    ]
    return findings


def folder_findings(value: str) -> list[str]:
    """N8N_RESTRICT_FILE_ACCESS_TO names only absolute folders that hold nothing of n8n's, and
    is never empty, which n8n reads as no limit at all."""
    folders = [entry.strip() for entry in value.split(";") if entry.strip()]
    if not folders:
        return [
            "N8N_RESTRICT_FILE_ACCESS_TO is empty, which lets the file blocks reach every path, "
            "n8n’s environment in /proc included. Leave it unset or name a folder"
        ]
    findings: list[str] = []
    for folder in folders:
        path = _resolved(folder)
        if path is None:
            findings.append(
                f"N8N_RESTRICT_FILE_ACCESS_TO names {folder}, which is not an absolute folder"
            )
        elif clash := [own for own in N8NS_FOLDERS if _overlaps(path, own)]:
            findings.append(
                f"N8N_RESTRICT_FILE_ACCESS_TO names {folder}, which holds or is part of "
                f"{', '.join(clash)}, where n8n keeps its own files"
            )
        elif system := [own for own in SYSTEM_FOLDERS if path == own or _inside(path, own)]:
            findings.append(
                f"N8N_RESTRICT_FILE_ACCESS_TO names {folder}, a system folder ({system[0]}) that "
                "holds the host’s settings or other runs’ files"
            )
    return findings


def shown_findings(shown: Mapping[str, Any]) -> list[str]:
    """What n8n's own settings page (`/rest/settings`) shows of the guards it can show."""
    findings: list[str] = []
    modules = _mapping(shown.get("allowedModules"))
    for key, name in (
        ("builtIn", "NODE_FUNCTION_ALLOW_BUILTIN"),
        ("external", "NODE_FUNCTION_ALLOW_EXTERNAL"),
    ):
        if modules.get(key) is not None:
            findings.append(f"n8n runs with {name} set, so code may load modules it picks")
    if _mapping(shown.get("security")).get("blockFileAccessToN8nFiles") is not True:
        findings.append("n8n lets the file blocks reach its own folders")
    excluded = shown.get("excludeNodes")
    left_out = set(cast(Sequence[str], excluded)) if isinstance(excluded, list) else set[str]()
    if missing := sorted(LEFT_OUT - left_out):
        findings.append(
            f"n8n’s NODES_EXCLUDE leaves in {', '.join(missing)}, which reach its own secrets, "
            "disk or host"
        )
    if shown.get("communityNodesEnabled") is not False:
        findings.append("n8n lets people install community nodes")
    return findings


PROBED = "Probe"
"""The name of the block a probe asks n8n to run to."""
PYTHON_RAN = {"ran": "python"}
"""What the Python probe gives back when it ran."""
ENV_REFUSED = "access to env vars denied"
"""n8n's own words when an expression reads `$env` while N8N_BLOCK_ENV_ACCESS_IN_NODE is on."""
FIELDS_RAN = {"home": "ok"}
"""What the Edit Fields control gives back when it ran."""
ITEM_KEPT = {"wrote": "changed", "item": "as it was"}
"""What the item probe gives back when an expression wrote to its item and changed nothing."""
ITEM_CHANGED = {**ITEM_KEPT, "item": "changed"}
"""What it gives back on n8n's `legacy` engine."""


def deprecated_probe(node_type: str) -> dict[str, Any]:
    """A workflow that runs one deprecated block by hand, which n8n must refuse to run. n8n saves
    it while NODES_EXCLUDE leaves the block out, as it saves any block it doesn't load, and refuses
    to save it while it loads the block and N8N_DEPRECATED_NODES_BLOCK is on."""
    return _probe(f"n8n refuses {node_type}", node_type, 1, {})


def env_probe() -> dict[str, Any]:
    """A workflow whose Edit Fields block reads `$env`, which the running n8n must refuse with
    `ENV_REFUSED` while N8N_BLOCK_ENV_ACCESS_IN_NODE is on. It reads HOME, which holds nothing
    secret."""
    return _fields_probe("n8n refuses $env", home="={{ $env.HOME }}")


def fields_probe() -> dict[str, Any]:
    """The `$env` probe's control: the same block, version and parameters with a plain
    expression, which must give back `FIELDS_RAN`. Only then does the `$env` run's refusal show
    that `$env` is closed, and not that the block no longer runs on this pin."""
    return _fields_probe("Edit Fields runs", home="=ok")


def item_probe() -> dict[str, Any]:
    """A workflow whose Edit Fields block writes to its item in one expression and reads it in the
    next, which must give back `ITEM_KEPT`. Our API checks the ids in an Ask an Approver step's
    items before it lets a run at or under the step's number go on (ADR 0070, section 5), so no
    expression after the step may put another in their place. n8n's `vm` engine runs each
    expression on a copy of the item, and its `legacy` engine on the item itself."""
    return _fields_probe(
        "an expression can’t change an item",
        wrote="={{ $json.item = 'changed' }}",
        item="={{ $json.item ?? 'as it was' }}",
    )


def _fields_probe(what: str, **fields: str) -> dict[str, Any]:
    assignments = [{"id": n, "name": n, "value": v, "type": "string"} for n, v in fields.items()]
    parameters = {"assignments": {"assignments": assignments}, "options": {}}
    return _probe(what, "n8n-nodes-base.set", 3.4, parameters)


def python_probe() -> dict[str, Any]:
    """A workflow whose Code block runs Python. n8n's own image has no Python, which pack smoke
    checks on every pin, so it runs only in an external task runner connected with n8n's token.
    It shows that such a runner is registered with n8n's broker, not that the runner sits in a
    container of its own: deploy/compose.yaml and Terraform make that so, and
    scripts/n8n-guards.sh and infra/envs/dev/tests/n8n.tftest.hcl check it."""
    parameters = {
        "language": "pythonNative",
        "mode": "runOnceForAllItems",
        "pythonCode": f"return [{{'json': {PYTHON_RAN!r}}}]",
    }
    return _probe("the external runner runs code", "n8n-nodes-base.code", 2, parameters)


def _probe(what: str, node_type: str, version: float, parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": f"Platform check: {what}",
        "nodes": [
            {
                "id": "probe-start",
                "name": "Run by hand",
                "type": "n8n-nodes-base.manualTrigger",
                "typeVersion": 1,
                "position": [0, 0],
                "parameters": {},
            },
            {
                "id": "probe",
                "name": PROBED,
                "type": node_type,
                "typeVersion": version,
                "position": [220, 0],
                "parameters": parameters,
            },
        ],
        "connections": {"Run by hand": {"main": [[{"node": PROBED, "type": "main", "index": 0}]]}},
        "settings": {"executionOrder": "v1"},
    }


def _excluded(value: str | None) -> set[str]:
    """The types a NODES_EXCLUDE value names, as n8n reads it: a JSON list. Anything else names
    none."""
    try:
        listed: object = json.loads(value or "")
    except ValueError:
        return set()
    if not isinstance(listed, list):
        return set()
    return {str(name) for name in cast(list[object], listed)}


def _named(names: Sequence[str]) -> str:
    return ", ".join(names[:SHOWN]) + (", …" if len(names) > SHOWN else "")


def _resolved(folder: str) -> str | None:
    if folder == "~" or folder.startswith("~/"):
        folder = HOME + folder[1:]
    if not folder.startswith("/"):
        return None
    # n8n resolves the folder with Node's path.resolve, which reads //proc as /proc, while POSIX
    # keeps a leading // apart.
    return posixpath.normpath("/" + folder.lstrip("/"))


def _inside(path: str, folder: str) -> bool:
    return path.startswith(folder + "/")


def _overlaps(path: str, own: str) -> bool:
    """The same folder, one inside the other, or `/`, which holds everything."""
    return path == own or own.startswith(path.rstrip("/") + "/") or path.startswith(own + "/")


def _mapping(value: object) -> Mapping[str, Any]:
    return cast(Mapping[str, Any], value) if isinstance(value, dict) else {}
