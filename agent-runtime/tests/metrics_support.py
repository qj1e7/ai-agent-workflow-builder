"""agent-runtime's metrics page, read as Prometheus reads it (ADR 0073)."""

from collections import Counter

from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from prometheus_client.samples import Sample

METRICS_KEY = "-".join(("a", "made", "up", "metrics", "key")) * 2
KEYED = {"Authorization": f"Bearer {METRICS_KEY}"}
PAGE = "http://agent-runtime:9464/metrics"

type Labels = tuple[str, str, str, str]
"""A request's method, route, status and cause."""


def samples(page: str) -> list[Sample]:
    return [sample for family in text_string_to_metric_families(page) for sample in family.samples]


def counted(page: str) -> Counter[Labels]:
    """How many requests the page counted, by their labels."""
    return Counter(
        {
            (s.labels["method"], s.labels["route"], s.labels["status"], s.labels["cause"]): int(
                s.value
            )
            for s in samples(page)
            if s.name == "wab_http_request_duration_seconds_count"
        }
    )


def own_seconds(page: str, route: str) -> float:
    return sum(
        s.value
        for s in samples(page)
        if s.name == "wab_http_request_duration_seconds_sum" and s.labels["route"] == route
    )


def read_page(client: TestClient) -> str:
    """The page, through the same client the requests went through, on the metrics port."""
    answer = client.get(PAGE, headers=KEYED)
    assert answer.status_code == 200, answer.text
    return answer.text
