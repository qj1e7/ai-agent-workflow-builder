"""The n8n-mcp arm: the same drafter, prompt, model and `submit_plan` check, with n8n-mcp's tools
in place of `find_blocks`, and `describe_block` kept only for our own blocks, which n8n-mcp
doesn't know. From agent-runtime, with the gateway's settings in the shell:

    N8N_MCP_ENTRY=<n8n-mcp>/dist/mcp/index.js EVAL_JOBS=draft_cases GATEWAY_MODELS=claude-sonnet-5-5 \
      uv run --locked --no-dev --group evals python ../docs/evidence/2026-12-02-drafter-anything-spike/drive_mcp.py out.json"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

import agent_runtime.workflow_drafter as drafter
import evals.runner as runner
from drive import JOBS

ENV = {**os.environ, "MCP_MODE": "stdio", "LOG_LEVEL": "error", "DISABLE_CONSOLE_OUTPUT": "true"}


class Mcp:
    """n8n-mcp over stdio, one call at a time."""

    def __init__(self, entry: str) -> None:
        self.process = subprocess.Popen(
            ["node", entry], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=ENV,
        )
        self.lock = threading.Lock()
        self.next_id = 0
        self._ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "spike", "version": "0"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, message: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def _ask(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.next_id += 1
            asked = self.next_id
            self._send({"jsonrpc": "2.0", "id": asked, "method": method, "params": params})
            assert self.process.stdout is not None
            while True:
                line = self.process.stdout.readline()
                if not line:
                    raise RuntimeError("n8n-mcp closed")
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get("id") == asked:
                    return message

    def call(self, tool: str, args: dict[str, Any]) -> str:
        message = self._ask("tools/call", {"name": tool, "arguments": args})
        if "error" in message:
            return f"Not used: {message['error'].get('message')}"
        text = "\n".join(c.get("text", "") for c in message["result"].get("content", []))
        if len(text) > drafter.RESULT_LIMIT:
            return text[: drafter.RESULT_LIMIT] + " (cut short)"
        return text


class SearchNodes(BaseModel):
    """Search n8n's own blocks by words, with their operations."""

    query: str = Field(description="A few words, as slack or rss feed.")


class GetNode(BaseModel):
    """One of n8n's own blocks: its versions, resources, operations and parameters."""

    node_type: str = Field(description="The type, as n8n-nodes-base.slack.")
    detail: Literal["minimal", "standard", "full"]


class ValidateNode(BaseModel):
    """Check one block's parameters against n8n's rules for it."""

    node_type: str = Field(description="The type, as n8n-nodes-base.slack.")
    parameters: str = Field(description="The block's parameters as one JSON object, in text.")


class SearchTemplates(BaseModel):
    """Search n8n's community templates by words."""

    query: str


class GetTemplate(BaseModel):
    """One template's blocks and wires."""

    template_id: int


def _mcp_args(name: str, shape: BaseModel) -> tuple[str, dict[str, Any]]:
    match shape:
        case SearchNodes(query=q):
            return "search_nodes", {"query": q, "limit": 10, "includeOperations": True}
        case GetNode(node_type=t, detail=d):
            return "get_node", {"nodeType": t, "detail": d}
        case ValidateNode(node_type=t, parameters=p):
            return "validate_node", {"nodeType": t, "config": json.loads(p), "profile": "runtime"}
        case SearchTemplates(query=q):
            return "search_templates", {"searchMode": "keyword", "query": q, "limit": 5}
        case GetTemplate(template_id=i):
            return "get_template", {"templateId": i, "mode": "structure"}
    raise ValueError(name)


MCP_TOOLS: dict[str, type[BaseModel]] = {
    "search_nodes": SearchNodes,
    "get_node": GetNode,
    "validate_node": ValidateNode,
    "search_templates": SearchTemplates,
    "get_template": GetTemplate,
}


def _briefing(text: str) -> str:
    swaps = {
        "You act only through three tools. find_blocks searches n8n's blocks, describe_block shows "
        "a block's parameters for one resource and operation, and submit_plan hands in the whole "
        "plan.": "You act only through these tools. search_nodes, get_node, validate_node, "
        "search_templates and get_template come from n8n-mcp and cover n8n's own blocks and "
        "community templates. describe_block shows one of our own blocks (CUSTOM.*) for one "
        "resource and operation. submit_plan hands in the whole plan.",
        "- Find each block with find_blocks, then describe it with describe_block for the "
        "resource and operation you use, before it goes in a plan.": "- Find each of n8n's "
        "blocks with search_nodes and read it with get_node, and describe each of our blocks with "
        "describe_block for the resource and operation you use, before it goes in a plan. A "
        "template may show a layout that works. In a plan, write each type in full, as "
        "n8n-nodes-base.slack.",
        "the parameters describe_block showed": "the parameters get_node or describe_block showed",
        "the exits describe_block lists": "the exits get_node or describe_block lists",
        "the number describe_block gives": "the number get_node or describe_block gives",
    }
    for old, new in swaps.items():
        assert old in text, old
        text = text.replace(old, new)
    return text


def arm(mcp: Mcp) -> None:
    drafter.TOOLS = (
        *(drafter.Tool(name, shape) for name, shape in MCP_TOOLS.items()),
        drafter.Tool("describe_block", drafter.DescribeBlock),
        drafter.Tool("submit_plan", drafter.ProposedPlan),
    )
    drafter.BRIEFING = _briefing(drafter.BRIEFING)
    ours = drafter.Draft.answer

    def answer(self: drafter.Draft, call: dict[str, Any]) -> Any:
        name = str(call.get("name"))
        args = call.get("args") or {}
        if name in MCP_TOOLS:
            self.tools.append(name)
            try:
                tool, mcp_args = _mcp_args(name, MCP_TOOLS[name].model_validate(args))
            except (ValidationError, ValueError) as error:
                return f"Not used: the arguments don't fit {name}: {error}"
            return mcp.call(tool, mcp_args)
        if name == "describe_block" and not str(args.get("type", "")).startswith("CUSTOM."):
            self.tools.append(name)
            return "Not used: describe_block is for our own blocks. Use get_node for n8n's blocks."
        return ours(self, call)

    drafter.Draft.answer = answer  # type: ignore[method-assign]


if __name__ == "__main__":
    arm(Mcp(os.environ["N8N_MCP_ENTRY"]))
    runner.JOBS = (*runner.JOBS, *JOBS)
    sys.exit(runner.main(Path(sys.argv[1])))
