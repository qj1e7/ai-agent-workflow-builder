"""platform-api's metrics page, read as Prometheus reads it (ADR 0073)."""

from collections import Counter
from typing import Any

import httpx
from prometheus_client.parser import text_string_to_metric_families
from prometheus_client.samples import Sample

from tests.support import LOCAL_ENV

KEY = "-".join(("a", "made", "up", "metrics", "key")) * 2
KEYED = {"Authorization": f"Bearer {KEY}"}
PAGE = "http://platform-api:9464/metrics"
WITH_METRICS = {**LOCAL_ENV, "WAB_METRICS_KEY": KEY}

type Labels = tuple[str, str, str, str]
"""A request's method, route, status and cause."""


def samples(page: str) -> list[Sample]:
    return [sample for family in text_string_to_metric_families(page) for sample in family.samples]


def counted(page: str) -> Counter[Labels]:
    """How many requests the page counted, by their labels."""
    return Counter(
        {
            _labels(s.labels): int(s.value)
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


def _labels(labels: dict[str, str]) -> Labels:
    return labels["method"], labels["route"], labels["status"], labels["cause"]


def by(page: str, name: str, label: str) -> dict[str, float]:
    return {s.labels[label]: s.value for s in samples(page) if s.name == name}


def value(page: str, name: str) -> float:
    [found] = [s.value for s in samples(page) if s.name == name]
    return found


def read_page(client: Any) -> str:
    """The page, through the same client the requests went through, on the metrics port."""
    answer: httpx.Response = client.get(PAGE, headers=KEYED)
    assert answer.status_code == 200, answer.text
    return answer.text
