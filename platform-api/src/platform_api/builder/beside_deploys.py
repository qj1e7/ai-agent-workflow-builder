"""Deploy to live for a new version of a workflow in use: a change's (ADR 0058, decision 5) or a
fix's (ADR 0055), which ADR 0061 sends through Deploy to live like any other (DEPLOY-GATE-PLAN
DG6).

The version in use keeps running throughout. The move writes the new version over the workflow's
draft in the platform's n8n, beside the version in use, and starts the one real test run of it,
which writes nothing (`Builder.try_beside`). Once that passed, the turn on publishes the draft
the test run tried as the new version in use, in the name of the person who pressed
(`Builder.put_tried_live`). A workflow an Operator paused stays paused, with the new version
ready for its resume. Each step acts only while the version the new one was made from is still
in use, else the deploy stops and nothing changes."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol, cast

from platform_api.builder.deploys import (
    NOT_AS_PRESSED,
    Deploy,
    Deploys,
    Live,
    Moved,
    Stop,
    ended_beside,
)
from platform_api.builder.lifecycle import is_paused, lifecycle_of
from platform_api.builder.versions import run_digest
from platform_api.db import Database
from platform_api.orchestration import DeployAsk, TryAgain, workflow_digest
from platform_api.shared import Principal, UserId

NEWER_CAME_FIRST: Final = "The workflow has a newer version since, so this one didn’t go live."
NOT_TRIED: Final = "n8n didn’t take it, so it wasn’t tried. Press Deploy to live to try again."


@dataclass(frozen=True)
class Trying:
    """The test run of a new version beside the one in use, and n8n's draft that holds it."""

    run_id: str
    draft: str


@dataclass(frozen=True)
class WentLive:
    """The new version went in as the workflow's version in use. A workflow an Operator paused
    stays paused, so it runs once someone resumes it."""

    paused: bool
    version: int
    n8n_version_id: str


@dataclass(frozen=True)
class Beside:
    """A new version of a workflow in use, as its change or fix keeps it."""

    use_case_id: str
    document: dict[str, Any]
    digest: str
    """What its deploy approval binds."""
    stopped_version: int
    """The version in use it was made from."""
    authors: frozenset[UserId]
    """Its parties, who join its runs (ADR 0026)."""
    made: Literal["fixed", "changed", "repository_renamed"]
    back_to: int | None = None
    """The earlier version it is, word for word, so it goes in use as a roll back to it."""


class Subject(Protocol):
    """A change's side or a fix's: the new version each keeps under its own id."""

    def owns(self, drafted_id: str) -> bool: ...

    async def beside(self, deploy: Deploy) -> Beside | None:
        """The new version the deploy is for, with the person who pressed among its authors.
        None once it ended, or is gone."""
        ...

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop: ...

    async def went_live(self, subject_id: str, went: WentLive) -> None:
        """Its own record of the version it became."""
        ...


class Tries(Protocol):
    """The builder's test run of a new version beside the one in use, and putting it in use.
    n8n not answering is TryAgain, and a newer version of the workflow first is a Stop with
    NEWER_CAME_FIRST."""

    async def try_beside(
        self,
        use_case_id: str,
        document: dict[str, Any],
        by: Principal,
        stopped_version: int,
        key: str | None = None,
    ) -> Trying | Stop | TryAgain: ...

    async def put_live(
        self,
        use_case_id: str,
        trying: Trying,
        document: dict[str, Any],
        by: UserId,
        authors: frozenset[UserId],
        stopped_version: int,
        made: Literal["fixed", "changed", "repository_renamed"] = "fixed",
        back_to: int | None = None,
    ) -> WentLive | Stop | TryAgain: ...

    async def put_back_in_use(self, use_case_id: str, tried: str, deploy_id: str) -> None:
        """Writes the version in use back over n8n's draft, while the draft is still `tried`,
        the version a deploy moved there and that never went live. Nothing when it isn't, or
        when n8n doesn't answer, so the next round tries again."""
        ...


class BesideDeploys:
    """Deploys' target, and its turn on, for one subject's new versions."""

    def __init__(self, db: Database, subject: Subject, tries: Tries, deploys: Deploys) -> None:
        self._db = db
        self._subject = subject
        self._tries = tries
        deploys.serve(self, self)
        deploys.also_each_round(self.put_back_ended)

    def owns(self, deploy: Deploy) -> bool:
        return deploy.subject_id is not None and self._subject.owns(deploy.subject_id)

    async def ask(self, deploy: Deploy) -> DeployAsk | Stop:
        return await self._subject.ask(deploy)

    async def document(self, deploy: Deploy) -> Mapping[str, Any] | None:
        beside = await self._subject.beside(deploy)
        return None if beside is None else beside.document

    async def newest(self, deploy: Deploy) -> bool | None:
        """A change's or a fix's version is no new workflow's draft, so it is never test-run
        again: its next step is Fix it for me or a sandbox copy."""
        return None

    async def put_back_ended(self) -> None:
        """A change's or a fix's version doesn't stay in n8n's draft (ADR 0061, amended 6 Dec
        2026, m6). Once its deploy ended without going live, the version in use is put back as
        n8n's draft, so Test run on the live workflow runs the version in use again, never a
        version that isn't live."""
        async with self._db.connection("builder") as conn:
            ended = [deploy for deploy in await ended_beside(conn) if self.owns(deploy)]
        for deploy in ended:
            assert deploy.n8n_version_id is not None
            await self._tries.put_back_in_use(
                deploy.use_case_id, deploy.n8n_version_id, deploy.deploy_id
            )

    async def move(self, deploy: Deploy, by: Principal) -> Moved | Stop | TryAgain:
        """Into n8n's draft beside the version in use, with its test run started, keyed by the
        deploy so a retry finds the same run."""
        beside = await self._pressed(deploy)
        if isinstance(beside, Stop):
            return beside
        tried = await self._tries.try_beside(
            beside.use_case_id,
            beside.document,
            by,
            beside.stopped_version,
            f"deploy-test:{deploy.deploy_id}",
        )
        if isinstance(tried, Stop | TryAgain):
            return tried
        workflow_id = await self._workflow_id(beside.use_case_id)
        if workflow_id is None:
            return Stop(NEWER_CAME_FIRST)
        settings = beside.document.get("settings")
        return Moved(
            version=beside.stopped_version + 1,
            n8n_workflow_id=workflow_id,
            n8n_version_id=tried.draft,
            settings=dict(cast(Mapping[str, Any], settings))
            if isinstance(settings, Mapping)
            else {},
            document=beside.document,
            test_run_id=tried.run_id,
        )

    async def turn_on(self, deploy: Deploy, by: Principal) -> Live | Stop | TryAgain:
        """The tried draft published as the new version in use. One a cut-off try already put
        in use is taken as it is, so a retry never stops a deploy that went live."""
        assert deploy.test_run_id is not None and deploy.n8n_version_id is not None
        beside = await self._pressed(deploy)
        if isinstance(beside, Stop):
            return beside
        went = await self._in_use_since(deploy, beside)
        if went is None:
            put = await self._tries.put_live(
                beside.use_case_id,
                Trying(deploy.test_run_id, deploy.n8n_version_id),
                beside.document,
                by.user_id,
                beside.authors,
                beside.stopped_version,
                beside.made,
                beside.back_to,
            )
            if isinstance(put, Stop | TryAgain):
                return put
            went = put
        assert deploy.subject_id is not None
        await self._subject.went_live(deploy.subject_id, went)
        return Live(went.version, went.n8n_version_id)

    async def _pressed(self, deploy: Deploy) -> Beside | Stop:
        """The new version the press named, while its subject still holds it, and only as it
        was pressed: a document that no longer has the pressed digest is never tried."""
        beside = await self._subject.beside(deploy)
        if beside is None or beside.digest != deploy.digest:
            return Stop(NEWER_CAME_FIRST)
        if workflow_digest(beside.document) != deploy.digest:
            return Stop(NOT_AS_PRESSED)
        return beside

    async def _in_use_since(self, deploy: Deploy, beside: Beside) -> WentLive | None:
        """The version in use, when it is this deploy's new version already."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT v.version, v.digest, v.n8n_version_id, u.paused_at, u.paused_by,"
                    " u.deleted_at, u.deleted_by, u.draft, u.changed_outside_at, u.changed_outside"
                    " FROM builder.use_cases u JOIN builder.use_case_versions v"
                    " ON v.use_case_id = u.use_case_id AND v.version = u.current_version"
                    " WHERE u.use_case_id = %s",
                    (beside.use_case_id,),
                )
            ).fetchone()
        if (
            row is None
            or row["version"] <= beside.stopped_version
            or row["digest"] != run_digest(beside.document)
            or row["n8n_version_id"] is None
        ):
            return None
        return WentLive(
            paused=is_paused(lifecycle_of(row)),
            version=int(row["version"]),
            n8n_version_id=row["n8n_version_id"],
        )

    async def _workflow_id(self, use_case_id: str) -> str | None:
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s",
                    (use_case_id,),
                )
            ).fetchone()
        return None if row is None else row["n8n_workflow_id"]
