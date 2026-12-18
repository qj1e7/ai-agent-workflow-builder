"""Which numbers scripts/service_health.py finds in a query, and how old traces alert."""

import unittest

from service_health import HEALTH, asked_for, names_in


class NamesIn(unittest.TestCase):
    def test_a_name_needs_no_prefix_of_ours(self) -> None:
        self.assertEqual(names_in("sum(rate(http_requests_total[5m])) + go_goroutines"),
                         {"http_requests_total", "go_goroutines"})  # fmt: skip

    def test_labels_and_the_language_s_own_words_are_no_names(self) -> None:
        query = """
          topk(5, sum by (route, le) (increase(a_count{status="5xx",cause=~"ou{r}s"}[10m])) > 0)
          or label_replace(min_over_time(b:c[10m]) offset 10m and on (service) up, "x", "y", "", "")
          unless ignoring (check) d * on (service) group_left (job) e == bool Inf
        """
        self.assertEqual(names_in(query), {"a_count", "b:c", "up", "d", "e"})

    def test_sum_by_after_the_brackets(self) -> None:
        self.assertEqual(names_in("sum(a) by (service) / sum (b) without (job)"), {"a", "b"})

    def test_a_query_of_a_dashboard_an_alert_and_the_rules_each_has_a_name(self) -> None:
        for place, query in asked_for():
            self.assertTrue(names_in(query), f"{place}: {query}")


class OldTraces(unittest.TestCase):
    """Old AI traces that stay are no broken platform, so they have an alert of their own."""

    def setUp(self) -> None:
        folder = HEALTH / "grafana" / "provisioning" / "alerting"
        parts = (folder / "rules.yml").read_text().split("- uid: ")
        self.rules = {part.split("\n", 1)[0]: part for part in parts[1:]}
        self.teams = (folder / "teams.yml").read_text()

    def test_platform_check_failing_leaves_them_out(self) -> None:
        self.assertIn('service_alert:check{check!="old_traces"}', self.rules["platform-check-failing"])

    def test_the_words_say_that_everything_keeps_working(self) -> None:
        rule = self.rules["old-traces-stay"]
        self.assertIn("expr: service_alert:old_traces", rule)
        self.assertIn("The app and every workflow keep working.", rule)
        self.assertNotIn("broken", rule)
        self.assertNotIn("service: platform-api", rule)

    def test_its_end_is_not_posted_as_back_to_normal(self) -> None:
        self.assertIn("disableResolveMessage: true", self.teams)
        self.assertIn("- 'service = Langfuse'", self.teams)
        self.assertIn("service: Langfuse", self.rules["old-traces-stay"])


if __name__ == "__main__":
    unittest.main()
