"""Which numbers scripts/service_health.py finds in a query."""

import unittest

from service_health import asked_for, names_in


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


if __name__ == "__main__":
    unittest.main()
