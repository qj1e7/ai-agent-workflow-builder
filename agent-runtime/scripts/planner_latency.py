"""Times the Planner's reading of a task against the real model gateway, made the way the runtime
makes it: the same system prompt and TaskRead schema, the same forced tool call, the runtime's own
model client with its address guard, and its one retry (`ask_model`).

Run it where the runtime runs, so the call takes the runtime's network path and certificates:

    scripts/planner-latency.sh --count 20 > planner-latency.csv

or from agent-runtime with uv:

    uv run python scripts/planner_latency.py --count 20 > planner-latency.csv

It reads the gateway's address from AGENT_MODEL_BASE_URL and the key from AGENT_MODEL_API_KEY, and
never prints the key or a word of the prompts or answers. AGENT_MODEL_PRIVATE_HOSTS lists a host
inside a private network, as it does for the runtime.

Each sample sends the next of the fixed sample tasks below. The CSV on stdout has one row for each
HTTP request: when it started, how long the name took to look up, how long the gateway took to
send its headers and then the whole answer, the status, what came of it (`answered`, or the kind
of failure, as `call_failures` names them), how many requests the sample made, and the tokens
the gateway reports. A summary goes to stderr.

By default each task ends with a sample number, because the gateway can answer a repeated prompt
from its store; --same-text sends the fixed words alone. --timeout is how long a call waits: 60
seconds by default, so a slow answer is measured instead of cut off; --timeout 8 cuts it where the
runtime does. --shape tiny sends one short question with no schema, to tell the gateway's own
time apart from the time the model takes to read and write a TaskRead."""

import argparse
import csv
import json
import os
import statistics
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import TextIO
from urllib.parse import urlsplit

import httpx2

from agent_runtime.addresses import AddressPolicy, resolve
from agent_runtime.answers import ANSWER_SYSTEM, ANSWER_TIMEOUT_SECONDS, TaskRead
from agent_runtime.call_failures import failure_of, failure_of_status
from agent_runtime.contract import ModelAccess, ModelProblem
from agent_runtime.drafting import ask_model
from agent_runtime.guarded import GuardedModels
from agent_runtime.model_access import chat_for

SAMPLES: tuple[tuple[str, str], ...] = (
    (
        "jira_list",
        "Every Friday at 9am, list the bugs in KAN with no update for 10 days in one new Jira "
        "ticket in KAN",
    ),
    ("watch", "Watch LangGraph for new releases and tell me every Monday at 9am"),
    ("question", "Which of my workflows stopped this week?"),
    ("schedule", "Make my stale bug list run on Mondays at 10am instead"),
    ("small_talk", "what's the weather today?"),
)
"""The fixed sample tasks, in the order they are sent. None names a person or a real ticket."""
TINY = "Reply with the one word OK."
COLUMNS: tuple[str, ...] = (
    "sample",
    "task",
    "shape",
    "request",
    "started_utc",
    "dns_s",
    "headers_s",
    "total_s",
    "status",
    "outcome",
    "requests",
    "prompt_tokens",
    "completion_tokens",
    "reasoning_tokens",
    "request_bytes",
    "response_bytes",
    "request_id",
)


@dataclass
class Row:
    sample: int
    task: str
    shape: str
    request: int
    started_utc: str
    dns_s: str = ""
    headers_s: str = ""
    total_s: str = ""
    status: str = ""
    outcome: str = ""
    requests: int = 0
    prompt_tokens: str = ""
    completion_tokens: str = ""
    reasoning_tokens: str = ""
    request_bytes: int = 0
    response_bytes: int = 0
    request_id: str = ""


@dataclass
class Sample:
    """The HTTP requests of one sample, as the transport saw them."""

    number: int
    task: str
    shape: str
    rows: list[Row] = field(default_factory=list[Row])
    dns: list[float] = field(default_factory=list[float])


class Watch:
    """What the transport and the name lookups saw for the sample being sent."""

    def __init__(self) -> None:
        self.now: Sample | None = None

    def looked_up(self, host: str) -> list[str]:
        started = time.perf_counter()
        try:
            return resolve(host)
        finally:
            if self.now is not None:
                self.now.dns.append(time.perf_counter() - started)


class _Body(httpx2.SyncByteStream):
    def __init__(
        self,
        inner: httpx2.SyncByteStream,
        done: Callable[[bytes], None],
        failed: Callable[[Exception], None],
    ) -> None:
        self._inner = inner
        self._done = done
        self._failed = failed

    def __iter__(self) -> Iterator[bytes]:
        chunks: list[bytes] = []
        try:
            for chunk in self._inner:
                chunks.append(chunk)
                yield chunk
        except Exception as error:
            self._failed(error)
            raise
        self._done(b"".join(chunks))

    def close(self) -> None:
        self._inner.close()


class TimedTransport(httpx2.BaseTransport):
    """The real transport, with the time to the headers and to the last byte of each request."""

    def __init__(self, watch: Watch, inner: httpx2.BaseTransport | None = None) -> None:
        self._watch = watch
        self._inner = inner or httpx2.HTTPTransport()

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        sample = self._watch.now
        if sample is None:
            return self._inner.handle_request(request)
        row = Row(
            sample=sample.number,
            task=sample.task,
            shape=sample.shape,
            request=len(sample.rows) + 1,
            started_utc=datetime.now(UTC).isoformat(timespec="milliseconds"),
            request_bytes=len(request.content),
        )
        if sample.dns:
            row.dns_s = f"{sample.dns[-1]:.3f}"
        sample.rows.append(row)
        started = time.perf_counter()

        def failed(error: Exception) -> None:
            row.total_s = f"{time.perf_counter() - started:.3f}"
            row.outcome = failure_of(error)

        def done(body: bytes) -> None:
            row.total_s = f"{time.perf_counter() - started:.3f}"
            row.response_bytes = len(body)
            _tokens(row, body)

        try:
            response = self._inner.handle_request(request)
        except Exception as error:
            failed(error)
            raise
        row.headers_s = f"{time.perf_counter() - started:.3f}"
        row.status = str(response.status_code)
        row.request_id = _request_id(response.headers)
        assert isinstance(response.stream, httpx2.SyncByteStream)
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            stream=_Body(response.stream, done, failed),
            extensions=response.extensions,
        )

    def close(self) -> None:
        self._inner.close()


def _request_id(headers: httpx2.Headers) -> str:
    """The gateway's own id for the request, which helps its owners find it. Only a short token
    of letters, digits and dashes is kept."""
    for name in ("x-request-id", "request-id", "x-litellm-call-id", "apim-request-id"):
        said = headers.get(name, "")
        if said and len(said) <= 80 and all(c.isalnum() or c in "-_" for c in said):
            return said
    return ""


def _tokens(row: Row, body: bytes) -> None:
    """The token counts the gateway reports. Nothing else is read from the answer."""
    try:
        usage = json.loads(body).get("usage") or {}
    except ValueError, AttributeError:
        return
    if not isinstance(usage, dict):
        return
    for name, key in (
        ("prompt_tokens", "prompt_tokens"),
        ("completion_tokens", "completion_tokens"),
    ):
        if isinstance(usage.get(key), int):
            setattr(row, name, str(usage[key]))
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict) and isinstance(details.get("reasoning_tokens"), int):
        row.reasoning_tokens = str(details["reasoning_tokens"])


def _settle(sample: Sample, answered: bool) -> None:
    """Each request's outcome: the kind of failure the transport met, the kind its status says,
    or, for a 200, whether the sample's answer could be used."""
    for row in sample.rows:
        row.requests = len(sample.rows)
        if row.outcome:
            continue
        status = int(row.status or 0)
        if status >= 400:
            row.outcome = failure_of_status(status)
        elif answered and row is sample.rows[-1]:
            row.outcome = "answered"
        else:
            row.outcome = "unusable_answer"


def run(
    base_url: str,
    api_key: str,
    model: str,
    count: int,
    timeout: float,
    *,
    shape: str = "taskread",
    same_text: bool = False,
    gap: float = 2.0,
    style: str = "openai",
    private_hosts: Iterable[str] = (),
    sleep: Callable[[float], None] = time.sleep,
) -> list[Sample]:
    watch = Watch()
    policy = AddressPolicy(listed_hosts=frozenset(private_hosts), resolver=watch.looked_up)
    models = GuardedModels(policy, inner=TimedTransport(watch))
    access = ModelAccess.model_validate(
        {"style": style, "base_url": base_url, "model": model, "api_key": api_key}
    )
    chat = chat_for(access, policy, models)
    run_id = uuid.uuid4().hex[:6]
    samples: list[Sample] = []
    for number in range(1, count + 1):
        name, task = SAMPLES[(number - 1) % len(SAMPLES)]
        if shape == "tiny":
            name, task = "tiny", TINY
        said = task if same_text else f"{task}\n\nSample {number} of run {run_id}."
        sample = Sample(number, name, shape)
        watch.now = sample
        refused = ""
        if shape == "tiny":
            try:
                chat(timeout).invoke(said)
                answered = True
            except Exception as error:
                answered, refused = False, failure_of(error)
        else:
            result = ask_model(
                chat, ANSWER_SYSTEM, f"The request:\n{said}", TaskRead, timeout, retry_once=True
            )
            answered = not isinstance(result, ModelProblem)
            refused = "" if answered else str(getattr(result, "reason", ""))
        watch.now = None
        _settle(sample, answered)
        if not sample.rows:
            # Refused before any request left, as by the address guard.
            started = datetime.now(UTC).isoformat(timespec="milliseconds")
            sample.rows.append(Row(number, name, shape, 0, started, outcome=refused))
        samples.append(sample)
        if number < count:
            sleep(gap)
    return samples


def write_csv(samples: Sequence[Sample], out: TextIO) -> None:
    writer = csv.DictWriter(out, fieldnames=COLUMNS)
    writer.writeheader()
    for sample in samples:
        for row in sample.rows:
            writer.writerow(asdict(row))


def summary(samples: Sequence[Sample]) -> list[str]:
    """The lines for stderr: how many samples, how long they took, and how many the runtime's own
    limits would have cut."""
    took = [
        float(r.total_s or r.headers_s or 0)
        for s in samples
        for r in s.rows
        if r.total_s or r.headers_s
    ]
    lines = [f"{len(samples)} samples, {sum(len(s.rows) for s in samples)} HTTP requests."]
    outcomes: dict[str, int] = {}
    for sample in samples:
        last = sample.rows[-1].outcome if sample.rows else "none"
        outcomes[last] = outcomes.get(last, 0) + 1
    lines.append(
        "Samples by outcome: " + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items()))
    )
    if took:
        ordered = sorted(took)
        p90 = ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]
        lines.append(
            f"Seconds per request: median {statistics.median(took):.2f}, 90th {p90:.2f}, "
            f"most {max(took):.2f}."
        )
        for limit in (ANSWER_TIMEOUT_SECONDS, 12.0):
            over = sum(1 for t in took if t > limit)
            lines.append(f"Requests over {limit:g} s: {over} of {len(took)}.")
    written = [
        (int(r.completion_tokens), float(r.total_s))
        for s in samples
        for r in s.rows
        if r.completion_tokens and r.total_s
    ]
    if written:
        tokens = statistics.median(t for t, _ in written)
        lines.append(f"Median tokens written per answer: {tokens:g}.")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="planner_latency", description=(__doc__ or "").split("\n\n")[0]
    )
    parser.add_argument("--count", type=int, default=10, help="How many samples. 10 by default.")
    parser.add_argument("--model", default="claude-sonnet-5-5")
    parser.add_argument("--style", choices=("openai", "anthropic"), default="openai")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--shape", choices=("taskread", "tiny"), default="taskread")
    parser.add_argument("--same-text", action="store_true")
    parser.add_argument("--gap", type=float, default=2.0, help="Seconds between samples.")
    parser.add_argument("--out", default=None, help="Write the CSV here instead of stdout.")
    args = parser.parse_args(argv)
    base_url = os.environ.get("AGENT_MODEL_BASE_URL", "").strip()
    api_key = os.environ.get("AGENT_MODEL_API_KEY", "").strip()
    if not base_url or not api_key:
        print("Set AGENT_MODEL_BASE_URL and AGENT_MODEL_API_KEY first.", file=sys.stderr)
        return 2
    hosts = [h.strip().lower() for h in os.environ.get("AGENT_MODEL_PRIVATE_HOSTS", "").split(",")]
    host = urlsplit(base_url).hostname or "?"
    print(
        f"Timing {args.count} {args.shape} calls to {host} as {args.model}, "
        f"waiting at most {args.timeout:g} s each.",
        file=sys.stderr,
    )
    samples = run(
        base_url,
        api_key,
        args.model,
        args.count,
        args.timeout,
        shape=args.shape,
        same_text=args.same_text,
        gap=args.gap,
        style=args.style,
        private_hosts=[h for h in hosts if h],
    )
    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as out:
            write_csv(samples, out)
    else:
        write_csv(samples, sys.stdout)
    for line in summary(samples):
        print(line, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
