import time
from collections.abc import Callable, Mapping

from agent_runtime.contract import TaskOutput, TaskRequest, WatchlistInputs
from agent_runtime.events import Draft
from agent_runtime.release_source import (
    CHECKER,
    DEFAULT_RETRY,
    ReleasesFor,
    ReleaseSource,
    RetryPolicy,
)
from agent_runtime.summary import ModelSummarizer, Recorder, Summarizer
from agent_runtime.vulnerabilities import AdvisoryReader
from agent_runtime.watchlist import NothingChecked, WatchlistChecker

__all__ = ["CHECKER", "VersionChecker"]


class VersionChecker:
    def __init__(
        self,
        releases_for: ReleasesFor,
        summarizer: Summarizer,
        sleep: Callable[[float], None],
        retry: RetryPolicy = DEFAULT_RETRY,
        registries: Mapping[str, ReleaseSource] | None = None,
        advisories: AdvisoryReader | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._releases_for = releases_for
        self._summarizer = summarizer
        self._sleep = sleep
        self._retry = retry
        self._registries = registries
        self._advisories = advisories
        self._clock = clock

    def with_summarizer(self, summarizer: Summarizer) -> VersionChecker:
        return VersionChecker(
            self._releases_for,
            summarizer,
            self._sleep,
            self._retry,
            registries=self._registries,
            advisories=self._advisories,
            clock=self._clock,
        )

    @property
    def asks_a_model(self) -> bool:
        return isinstance(self._summarizer, ModelSummarizer)

    def recorded(self, record: Recorder) -> VersionChecker:
        summarizer = self._summarizer
        if not isinstance(summarizer, ModelSummarizer):
            return self
        return self.with_summarizer(summarizer.recorded(record))

    def check_watchlist(
        self, request: TaskRequest, inputs: WatchlistInputs, emit: Callable[[Draft], None]
    ) -> TaskOutput | NothingChecked:
        """Each task reads GitHub through its own source, for its own run."""
        watchlist = WatchlistChecker(
            self._releases_for(request, None),
            self._summarizer,
            self._sleep,
            self._retry,
            registries=self._registries,
            advisories=self._advisories,
            clock=self._clock,
        )
        return watchlist.check(inputs, emit)
