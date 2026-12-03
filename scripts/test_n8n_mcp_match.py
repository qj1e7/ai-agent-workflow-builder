"""scripts/n8n_mcp_match.py fails when n8n-mcp's database and our pinned n8n disagree (ADR 0060),
and names each block that differs.

Run from the repo root:
    python3 -I -B -m unittest discover -s scripts -p test_n8n_mcp_match.py
"""

import copy
import unittest
from typing import Any

import n8n_mcp_match as check

PACKAGES = {"n8n": "2.42.6", "n8n-nodes-base": "2.42.4", "@n8n/n8n-nodes-langchain": "2.42.4"}


def catalogue() -> dict[str, Any]:
    """contracts/n8n/catalogue.json in small: a block with two version groups, a tool n8n makes of
    a block, a human-in-the-loop tool and one of our blocks."""

    def block(*groups: list[float]) -> dict[str, Any]:
        return {"versions": [{"versions": group} for group in groups]}

    return {
        "image": "n8nio/n8n:2.42.6@sha256:made-up",
        "blocks": {
            "n8n-nodes-base.if": block([1], [2, 2.1, 2.2, 2.3]),
            "n8n-nodes-base.slack": block([1, 2, 2.1]),
            "n8n-nodes-base.slackTool": block([2, 2.1]),
            "n8n-nodes-base.slackHitlTool": block([2, 2.1]),
            "CUSTOM.wabRead": block([1]),
        },
    }


def listing() -> dict[str, Any]:
    """What deploy/n8n-mcp/n8n-match.cjs lists of a matching database."""
    return {
        "blocks": {
            "n8n-nodes-base.if": [1, 2, 2.1, 2.2, 2.3],
            "n8n-nodes-base.slack": [1, 2, 2.1],
            "n8n-nodes-base.slackTool": [2.1],
        },
        "variants": ["n8n-nodes-base.slackTool"],
        "sha256": "abc",
    }


def stamp() -> dict[str, Any]:
    return {**PACKAGES, "n8n-mcp": "2.104.2", "blocks": 3, "blocks_sha256": "abc"}


def problems(**changes: Any) -> list[str]:
    given: dict[str, Any] = {
        "catalogue": catalogue(),
        "packages": dict(PACKAGES),
        "stamp": stamp(),
        "seed": listing(),
        "data": listing(),
    } | changes
    return check.problems(**given)


class MatchTest(unittest.TestCase):
    def test_a_database_built_from_our_n8n_matches(self):
        self.assertEqual(problems(), [])

    def test_a_newer_version_of_a_block_is_named(self):
        newer = listing()
        newer["blocks"]["n8n-nodes-base.if"].append(2.4)
        self.assertEqual(
            problems(seed=newer, data=newer),
            [
                "n8n-nodes-base.if: n8n-mcp has versions 1, 2, 2.1, 2.2, 2.3, 2.4, our n8n has "
                "1, 2, 2.1, 2.2, 2.3."
            ],
        )

    def test_a_missing_version_of_a_block_is_named(self):
        older = listing()
        older["blocks"]["n8n-nodes-base.if"].remove(2.3)
        self.assertEqual(len(problems(seed=older, data=older)), 1)

    def test_a_block_our_n8n_does_not_serve_is_named(self):
        more = listing()
        more["blocks"]["n8n-nodes-community.thing"] = [1]
        self.assertEqual(
            problems(seed=more, data=more),
            ["n8n-nodes-community.thing: n8n-mcp has it, our n8n doesn't serve it."],
        )

    def test_a_block_missing_from_n8n_mcp_is_named(self):
        fewer = listing()
        del fewer["blocks"]["n8n-nodes-base.slack"]
        self.assertEqual(
            problems(seed=fewer, data=fewer),
            ["n8n-nodes-base.slack: our n8n serves it, n8n-mcp doesn't have it."],
        )

    def test_our_blocks_and_n8n_s_human_in_the_loop_tools_may_be_missing(self):
        listed = listing()["blocks"]
        self.assertNotIn("CUSTOM.wabRead", listed)
        self.assertNotIn("n8n-nodes-base.slackHitlTool", listed)
        self.assertEqual(problems(), [])

    def test_a_tool_n8n_mcp_makes_must_hold_a_version_our_n8n_has(self):
        wrong = listing()
        wrong["blocks"]["n8n-nodes-base.slackTool"] = [2.2]
        self.assertEqual(
            problems(seed=wrong, data=wrong),
            ["n8n-nodes-base.slackTool: n8n-mcp has versions 2.2, our n8n has 2, 2.1."],
        )

    def test_a_block_n8n_mcp_did_not_make_needs_every_version(self):
        plain = listing()
        plain["variants"] = []
        self.assertEqual(len(problems(seed=plain, data=plain)), 1)

    def test_a_stamp_from_another_n8n_is_named(self):
        other = stamp() | {"n8n-nodes-base": "2.46.7"}
        self.assertEqual(
            problems(stamp=other),
            [
                "n8n-mcp's database was built from n8n-nodes-base 2.46.7, but the pinned n8n runs "
                "2.42.4."
            ],
        )

    def test_an_image_without_a_stamp_fails(self):
        self.assertEqual(
            problems(stamp=None),
            ["The image has no stamp, so it was not built from deploy/n8n-mcp/Dockerfile."],
        )

    def test_a_stamp_of_other_blocks_fails(self):
        self.assertEqual(
            problems(stamp=stamp() | {"blocks_sha256": "other"}),
            ["The stamp doesn't describe the blocks in the image's database."],
        )

    def test_the_database_n8n_mcp_runs_must_be_the_seed(self):
        stale = copy.deepcopy(listing())
        stale["blocks"]["n8n-nodes-base.if"].append(2.4)
        self.assertEqual(
            problems(data=stale), ["The database n8n-mcp runs is not the one it seeds from."]
        )


if __name__ == "__main__":
    unittest.main()
