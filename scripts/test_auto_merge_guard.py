"""scripts/auto_merge_guard.py turns auto-merge off for a pull request Dependabot didn't open, and
for a Dependabot pull request someone else pushed to. It leaves Dependabot's own alone.

Run from the repo root: python3 -I -B -m unittest discover -s scripts -p test_auto_merge_guard.py"""

import unittest

from auto_merge_guard import DEPENDABOT, NOT_DEPENDABOT, Leave, Off, decide


class GuardTest(unittest.TestCase):
    def test_a_person_turning_it_on_for_their_own_pull_request_is_turned_off(self) -> None:
        self.assertEqual(decide("auto_merge_enabled", "alice", "alice", True), Off(NOT_DEPENDABOT))

    def test_turning_it_on_for_someone_elses_pull_request_is_turned_off_too(self) -> None:
        self.assertEqual(decide("auto_merge_enabled", "alice", "bob", True), Off(NOT_DEPENDABOT))

    def test_dependabot_turning_it_on_for_its_own_pull_request_stays(self) -> None:
        self.assertEqual(decide("auto_merge_enabled", DEPENDABOT, "github-actions[bot]", True), Leave())

    def test_a_person_pushing_to_a_dependabot_pull_request_turns_it_off_and_names_them(self) -> None:
        verdict = decide("synchronize", DEPENDABOT, "alice", True)
        assert isinstance(verdict, Off)
        self.assertIn("alice pushed to this Dependabot pull request", verdict.why)

    def test_a_push_with_auto_merge_already_off_needs_nothing(self) -> None:
        self.assertEqual(decide("synchronize", DEPENDABOT, "alice", False), Leave())

    def test_dependabot_rebasing_its_own_pull_request_leaves_it_on(self) -> None:
        self.assertEqual(decide("synchronize", DEPENDABOT, DEPENDABOT, True), Leave())

    def test_a_push_to_a_persons_pull_request_is_not_the_guards_business(self) -> None:
        self.assertEqual(decide("synchronize", "alice", "alice", False), Leave())


if __name__ == "__main__":
    unittest.main()
