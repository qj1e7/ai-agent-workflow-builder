"""Drafts' copies and Operators' accounts in the sandbox n8n (ADR 0058, decisions 1 to 3, and points
1 to 3 and 7 of "Decided on 2 Dec 2026"). The simulation gateway holds both, since platform-api
never reaches the sandbox n8n itself.

A draft's copy is built for editing, not for a run. It keeps every block n8n loads, since a block
the class file turns off is only stored there, names no key and hides a key typed into a block as
a simulation's copy does (`sandbox_form`, P2). A value shaped like a key refuses the copy
(`keys_in`), and Done puts back what the copy hid (`hidden_back`). It gets no pinned output, as a
version's pins may be what a real run read. Nothing here activates or runs it.
n8n accepting the copy, and the copy read back matching the revision in sandbox form, are its
first checks.

The builder's revision stays the record (decision 2). The gateway keeps which copy holds each
revision in its memory, as it keeps its simulated runs, by the copy's owner and the revision's
digest. Two drafted workflows with the same plan and settings share a digest, so the owner keeps
their copies apart: the caller names it, such as `drafted:<drafted_id>`, and the gateway acts only
on that owner's copies. The sandbox
n8n's database is in memory too, so after it restarts the gateway finds each copy and account it
made gone, and makes it again from the revision the next time the builder asks. After the gateway
restarts, it knows no copy. The builder keeps each copy's id with its revision and sends it with
its next ask, and the gateway takes that copy back when the sandbox n8n still holds it as the
revision is, rather than make a second one. It finds each account it made again by its email,
since only the gateway's owner makes accounts there.

A person edits a copy in their own space (decision 3). When they press Done, the builder keeps
what they made as a new revision, and that copy becomes the new revision's: the gateway changes it
in place to the new revision, wherever it sits, so one drafted workflow keeps one copy. The
builder reads and removes a copy by the id it kept, which still works after the gateway restarts.
"""

import asyncio
import json
import logging
import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any, Final, NewType, cast

from platform_api.orchestration.key_shapes import HIDDEN, KEY_SHAPE
from platform_api.orchestration.mock_setup import (
    KEPT_ON_A_BLOCK,
    KEPT_SETTINGS,
    kept_of,
    keys_left,
)
from platform_api.orchestration.n8n import (
    ChangedInN8n,
    N8nApi,
    N8nError,
    N8nUser,
    home_project,
    personal_spaces,
)
from platform_api.orchestration.version_digest import STICKY_NOTE, workflow_digest

log = logging.getLogger(__name__)

NOT_KEPT: Final = "The sandbox n8n did not keep the draft as it was sent."
OWNER_PATTERN: Final = r"^[a-z]{1,16}:[A-Za-z0-9_-]{1,64}$"
"""An owner key: a kind and an id, such as `drafted:<drafted_id>` or `change:<change_id>`. It is
one segment of a route's path, so it holds no slash, question mark or percent sign."""
OWNER_CHARS: Final = 81
PARTS: Final = ("name", "connections", "settings")
EMAIL_PATTERN: Final = r"^[A-Za-z0-9._+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$"
"""An email that names one account in the path of n8n's user API, with nothing that could reach
another of n8n's routes, such as a slash, a question mark or a percent sign."""


def sandbox_form(document: Mapping[str, Any]) -> dict[str, Any]:
    """A workflow as a draft's copy in the sandbox n8n keeps it: its name, every block as a
    simulation's copy keeps it (`kept_of`: what n8n runs it by, no key reference, and every key the
    scrubber finds hidden), its links, and of its settings only those a simulation copy keeps
    (P2). The platform's other settings and the pinned output stay with the revision. Done puts
    back what it took out with `hidden_back`, and the platform's keys with attach_keys, before it
    makes a new revision's digest (ADR 0058, point 2). The document is left as it is."""
    return _form(document, kept_of)


def _form(
    document: Mapping[str, Any], block: Callable[[Mapping[str, Any]], dict[str, Any]]
) -> dict[str, Any]:
    settings = cast(Mapping[str, Any], document.get("settings") or {})
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    name = document.get("name")
    return {
        "name": KEY_SHAPE.sub(HIDDEN, name) if isinstance(name, str) else name,
        "nodes": [block(node) for node in nodes],
        "connections": deepcopy(cast(Mapping[str, Any], document.get("connections") or {})),
        "settings": {key: settings[key] for key in KEPT_SETTINGS if key in settings},
    }


def keys_in(document: Mapping[str, Any]) -> tuple[str, ...]:
    """Why the workflow's copy may not go to the sandbox n8n, in DG12's words, or nothing. A value
    shaped like a key is refused rather than hidden, since Done would keep the hidden mark in its
    place: the person puts it on Settings, Systems. What the scrubber hides by a key's name is
    read again whole, as for a simulation's copy, so a key it left refuses the copy too."""
    as_written = {**_form(document, _sent), "name": document.get("name")}
    left = keys_left(as_written, names=False) or keys_left(sandbox_form(document))
    return tuple(dict.fromkeys(block.why for block in left))


def _sent(node: Mapping[str, Any]) -> dict[str, Any]:
    return {field: node[field] for field in KEPT_ON_A_BLOCK if field in node}


def hidden_back(copy: Mapping[str, Any], version: Mapping[str, Any]) -> dict[str, Any]:
    """The copy as a person left it in the sandbox n8n, with what its sandbox form took out of
    `version` put back: each value it hid, where the copy still holds it as the form showed it,
    and each field of a block the form never sent, such as a note. A block is the version's when
    it has the same id, or name when it has none, and type. No key reference is put back:
    attach_keys puts the platform's keys on. Neither document is changed."""
    was = {
        _block_of(node): node for node in cast(list[Mapping[str, Any]], version.get("nodes") or [])
    }
    nodes: list[Any] = []
    for node in cast(list[Mapping[str, Any]], copy.get("nodes") or []):
        base = was.get(_block_of(node))
        if base is None:
            nodes.append(deepcopy(dict(node)))
            continue
        before = {f: v for f, v in base.items() if f != "credentials"}
        back = cast(dict[str, Any], deepcopy(_put_back(node, kept_of(before), before)))
        nodes.append({**{f: deepcopy(v) for f, v in before.items() if f not in back}, **back})
    return {**deepcopy(dict(copy)), "nodes": nodes}


def _block_of(node: Mapping[str, Any]) -> tuple[str, str]:
    found = node.get("id") or node.get("name")
    return str(found), str(node.get("type"))


def _put_back(now: object, shown: object, was: object) -> object:
    """`now` with `was` wherever it still holds what the form `shown` made of it."""
    if now == shown:
        return deepcopy(was)
    match now, shown, was:
        case Mapping(), Mapping(), Mapping():
            a = cast(Mapping[str, object], now)
            b = cast(Mapping[str, object], shown)
            c = cast(Mapping[str, object], was)
            return {k: _put_back(v, b[k], c[k]) if k in b and k in c else v for k, v in a.items()}
        case list(), list(), list():
            a, b, c = cast(list[object], now), cast(list[object], shown), cast(list[object], was)
            if len(a) == len(b) == len(c):
                return [_put_back(v, b[i], c[i]) for i, v in enumerate(a)]
            return [c[b.index(v)] if v in b else v for v in a]
        case _:
            return now


def sandbox_digest(document: Mapping[str, Any]) -> str:
    """The digest of a workflow in sandbox form, which a copy is checked by."""
    return workflow_digest(sandbox_form(document))


CopyOwner = NewType("CopyOwner", str)
"""Whose copy it is, as the caller names it. The gateway reads nothing into it: it only keeps
each owner's copies apart from every other owner's. Made by `copy_owner`, so a bare digest or id
is never taken for one."""


def copy_owner(kind: str, key: str) -> CopyOwner:
    """The owner key for `kind` and `key`. ValueError when either holds a character the key may
    not, or is too long."""
    text = f"{kind}:{key}"
    if re.fullmatch(OWNER_PATTERN, text) is None:
        raise ValueError("an owner key is a kind and an id, in letters, digits, _ and -")
    return CopyOwner(text)


@dataclass(frozen=True)
class DraftCopy:
    """Where the sandbox n8n holds one revision's copy."""

    owner: CopyOwner
    digest: str
    """The revision's digest (version_digest.py), as the builder keeps it."""
    workflow_id: str
    """The copy's id in the sandbox n8n."""
    person: str | None = None
    """The Operator, by email, whose own space holds it. None while the gateway's own space
    holds it, as when it was made."""


@dataclass(frozen=True)
class CopyMade:
    copy: DraftCopy
    made: bool
    """False when the sandbox n8n held the revision's copy already."""


@dataclass(frozen=True)
class DraftRefused:
    """The sandbox n8n refused the draft, or kept something other than what was sent, so no copy
    is left. The findings are n8n's words, for the drafter (decision 1)."""

    findings: tuple[str, ...]


@dataclass(frozen=True)
class HeldCopy:
    """A copy as the sandbox n8n holds it now, which a person may have changed."""

    copy: DraftCopy
    version_id: str
    document: dict[str, Any]


@dataclass(frozen=True)
class NoAccount:
    """The sandbox n8n holds no account for the person, so nothing moved."""


@dataclass(frozen=True)
class SandboxAccount:
    """An Operator's member account in the sandbox n8n."""

    email: str
    n8n_user_id: str
    set_password_url: str | None = field(default=None, repr=False)
    """While the account waits for its password, n8n's link where the person sets it. It is a
    secret until used, so it is never logged or kept here. platform-api seals it before it keeps
    it (sandbox_staff.py). It holds n8n's own address, which no browser
    reaches until the sandbox editor opens to people (ADR 0058, decision 3)."""


@dataclass(frozen=True)
class NotMade:
    """n8n made no account for this email, as when it is the owner's."""


def _same(a: str | None, b: str) -> bool:
    return a is not None and a.strip().lower() == b.strip().lower()


class SandboxAccounts:
    """Each Operator's member account in the sandbox n8n, keyed by email, made when needed
    (point 7). The gateway keeps n8n's id for each account it made, and checks it with n8n before
    it trusts it. n8n keeps each email in lower case, so the gateway asks for it so."""

    def __init__(self, n8n: N8nApi, owner_email: str) -> None:
        self._n8n = n8n
        self._owner = owner_email.strip().lower()
        self._made: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def ensure(self, email: str) -> SandboxAccount | NotMade:
        """The person's account, made when n8n holds none. While it waits for its password, n8n
        is asked for its link again, so the person always gets one that works."""
        login = self._login(email)
        if login is None:
            return NotMade()
        async with self._lock:
            held = await self._held(login)
            if held is not None and not held.pending:
                return SandboxAccount(login, held.id)
            invited = await self._n8n.invite(login)
            if invited is None:
                return NotMade()
            self._made[login] = invited.user_id
            return SandboxAccount(login, invited.user_id, invited.link)

    async def find(self, email: str) -> str | None:
        """n8n's id for the person's account, or None when n8n holds none."""
        login = self._login(email)
        if login is None:
            return None
        async with self._lock:
            held = await self._held(login)
            return None if held is None else held.id

    async def end(self, email: str) -> bool:
        """Ends the person's account. What their own space holds moves to the gateway's own, so
        no copy is lost with it. False when there was none."""
        login = self._login(email)
        if login is None:
            return False
        async with self._lock:
            held = await self._held(login)
            self._made.pop(login, None)
            if held is None:
                return False
            await self._n8n.delete_user(held.id, await self._n8n.personal_project())
            log.info("ended a sandbox account")
            return True

    def _login(self, email: str) -> str | None:
        """The email as n8n keeps it, or None for the owner's, which no Operator may hold, and
        for one that could reach another of n8n's routes."""
        login = email.strip().lower()
        if re.fullmatch(EMAIL_PATTERN, login) is None or login == self._owner:
            return None
        return login

    async def _held(self, login: str) -> N8nUser | None:
        """The account n8n holds for this email now, found by the id the gateway kept, else by
        the email, as after the gateway restarts. Never the owner's."""
        made = self._made.get(login)
        user = None if made is None else await self._n8n.user(made)
        if user is None or not _same(user.email, login):
            user = await self._n8n.user(login)
        if user is None or not _same(user.email, login):
            return None
        if user.id == await self._n8n.platform_user():
            return None
        self._made[login] = user.id
        return user


type CopyKey = tuple[CopyOwner, str]
"""A copy's owner and its revision's digest."""


class DraftCopies:
    """Each draft's copy in the sandbox n8n, by its owner and its revision's digest. Each call
    acts only on the owner's own copies, so one owner's Edit, Done, move or removal never touches
    a copy another owner holds, even of the same digest."""

    def __init__(self, n8n: N8nApi, accounts: SandboxAccounts) -> None:
        self._n8n = n8n
        self._accounts = accounts
        self._copies: dict[CopyKey, DraftCopy] = {}
        self._lock = asyncio.Lock()

    async def make(
        self,
        owner: CopyOwner,
        digest: str,
        version: Mapping[str, Any],
        kept: str | None = None,
        *,
        adopt: bool = False,
    ) -> CopyMade | DraftRefused:
        """The revision's copy for this owner, made when the sandbox n8n holds none. It is read
        back and compared in sandbox form, and a copy n8n did not keep as sent is removed again.
        `kept` is the copy's id as the builder kept it, which the gateway takes back after it
        restarts.

        With `adopt`, the copy named by `kept` becomes this revision's copy, changed in place to
        this version wherever it sits, as when a person pressed Done on it or opens it again. A new
        one is made only when the sandbox n8n no longer holds it, someone saved it again while it
        was being changed, or it is another owner's."""
        key = (owner, digest)
        async with self._lock:
            if adopt and kept is not None:
                taken = await self._take_over(owner, digest, version, kept)
                if taken is not None:
                    return taken
            known = self._copies.get(key)
            if known is not None:
                if await self._n8n.workflow(known.workflow_id) is not None:
                    return CopyMade(known, made=False)
                del self._copies[key]
                log.info("the sandbox n8n no longer holds the copy of %s", digest[:12])
            elif kept is not None and (adopted := await self._adopt(owner, digest, version, kept)):
                return CopyMade(adopted, made=False)
            if refused := keys_in(version):
                return DraftRefused(refused)
            sent = sandbox_form(version)
            try:
                made = await self._n8n.create(sent)
            except N8nError as error:
                if error.status != 400:
                    raise
                return DraftRefused((_n8n_words(error),))
            try:
                held = await self._n8n.workflow(made.id)
            except Exception:
                await self._remove(made.id)
                raise
            if held is None or sandbox_digest(held.document) != sandbox_digest(sent):
                await self._remove(made.id)
                return DraftRefused(_not_kept(sent, None if held is None else held.document))
            copy = DraftCopy(owner, digest, made.id)
            self._copies[key] = copy
            return CopyMade(copy, made=True)

    async def _adopt(
        self, owner: CopyOwner, digest: str, version: Mapping[str, Any], workflow_id: str
    ) -> DraftCopy | None:
        """The copy the builder kept, when the sandbox n8n still holds it as the revision is and
        no other copy the gateway knows is that workflow. A person may have moved it into their
        own space, which `move` finds out from n8n."""
        if any(copy.workflow_id == workflow_id for copy in self._copies.values()):
            return None
        held = await self._n8n.workflow(workflow_id)
        if held is None or sandbox_digest(held.document) != sandbox_digest(version):
            return None
        copy = DraftCopy(owner, digest, workflow_id)
        self._copies[owner, digest] = copy
        log.info("took back the sandbox copy of %s", digest[:12])
        return copy

    async def _take_over(
        self, owner: CopyOwner, digest: str, version: Mapping[str, Any], workflow_id: str
    ) -> CopyMade | DraftRefused | None:
        """The owner's copy named, changed in place to this version when it holds anything else,
        and known from now on as this revision's alone. None when it is another owner's, n8n no
        longer holds it, or it changed while it was written."""
        if self._anothers(owner, workflow_id):
            return None
        held = await self._n8n.workflow(workflow_id)
        if held is None:
            return None
        if refused := keys_in(version):
            return DraftRefused(refused)
        sent = sandbox_form(version)
        if sandbox_digest(held.document) != sandbox_digest(sent):
            try:
                written = await self._n8n.write(
                    workflow_id, held.version_id, lambda _: sent, publish=False
                )
            except N8nError as error:
                if error.status != 400:
                    raise
                return DraftRefused((_n8n_words(error),))
            if isinstance(written, ChangedInN8n):
                return None
        before = [k for k, copy in self._copies.items() if copy.workflow_id == workflow_id]
        person = next((self._copies[k].person for k in before), None)
        for k in before:
            del self._copies[k]
        copy = DraftCopy(owner, digest, workflow_id, person)
        self._copies[owner, digest] = copy
        log.info("a copy kept in the sandbox now holds %s", digest[:12])
        return CopyMade(copy, made=False)

    async def read(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> HeldCopy | None:
        """None when the owner has no copy, as after the sandbox n8n restarts. With
        `workflow_id`, the copy the builder kept for the revision, read even after the gateway
        restarts, and never one another owner's copy is."""
        async with self._lock:
            if workflow_id is not None:
                if self._anothers(owner, workflow_id):
                    return None
                held = await self._n8n.workflow(workflow_id)
                if held is None:
                    return None
                person = next(
                    (c.person for c in self._copies.values() if c.workflow_id == workflow_id),
                    None,
                )
                copy = DraftCopy(owner, digest, workflow_id, person)
                return HeldCopy(copy, held.version_id, held.document)
            known = self._copies.get((owner, digest))
            if known is None:
                return None
            held = await self._n8n.workflow(known.workflow_id)
            if held is None:
                del self._copies[owner, digest]
                return None
            return HeldCopy(known, held.version_id, held.document)

    async def remove(self, owner: CopyOwner, digest: str, workflow_id: str | None = None) -> None:
        """Archives first, which takes it off should someone have published it, then deletes it.
        With `workflow_id`, the copy the builder kept, which the gateway may no longer know, and
        never one another owner's copy is. When n8n refuses, the gateway keeps the copy, so the
        next remove tries again."""
        async with self._lock:
            if workflow_id is None:
                known = self._copies.get((owner, digest))
                if known is None:
                    return
                workflow_id = known.workflow_id
            elif self._anothers(owner, workflow_id):
                return
            await self._n8n.archive(workflow_id)
            await self._n8n.delete_archived(workflow_id)
            for key, copy in list(self._copies.items()):
                if copy.workflow_id == workflow_id:
                    del self._copies[key]

    async def move(
        self, owner: CopyOwner, digest: str, email: str, workflow_id: str | None = None
    ) -> DraftCopy | NoAccount | None:
        """Moves the owner's copy into the person's own space, for them to edit. None when there
        is no copy, or, with `workflow_id`, when the copy of this digest is another workflow. n8n
        refuses to move a workflow to the project that holds it, so n8n is asked where it is
        first."""
        key = (owner, digest)
        async with self._lock:
            known = self._copies.get(key)
            if known is None or (workflow_id is not None and known.workflow_id != workflow_id):
                return None
            held = await self._n8n.draft(known.workflow_id)
            if held is None:
                del self._copies[key]
                return None
            member = await self._accounts.find(email)
            space = None if member is None else (await personal_spaces(self._n8n)).get(member)
            if space is None:
                return NoAccount()
            if home_project(held) != space:
                await self._n8n.transfer(known.workflow_id, space)
            moved = replace(known, person=email.strip().lower())
            self._copies[key] = moved
            return moved

    async def give_back(self, owner: CopyOwner, digest: str, workflow_id: str) -> bool:
        """Moves the copy the builder kept back to the gateway's own space, the same move as when
        an account ends, and only that workflow. False when n8n holds none with this id, or the
        gateway knows it as another owner's or another digest's copy."""
        async with self._lock:
            if any(
                copy.workflow_id == workflow_id and key != (owner, digest)
                for key, copy in self._copies.items()
            ):
                return False
            held = await self._n8n.draft(workflow_id)
            if held is None:
                return False
            home = await self._n8n.personal_project()
            if home_project(held) != home:
                await self._n8n.transfer(workflow_id, home)
            for key, copy in list(self._copies.items()):
                if copy.workflow_id == workflow_id:
                    self._copies[key] = replace(copy, person=None)
            return True

    def returned(self, email: str) -> None:
        """The person's account ended, and n8n moved their copies to the gateway's own space."""
        for key, copy in list(self._copies.items()):
            if copy.person is not None and _same(copy.person, email):
                self._copies[key] = replace(copy, person=None)

    def _anothers(self, owner: CopyOwner, workflow_id: str) -> bool:
        """Whether the gateway knows the workflow as another owner's copy. After the gateway
        restarts it knows none, and takes the builder's kept id as it did before."""
        return any(
            copy.workflow_id == workflow_id and copy.owner != owner
            for copy in self._copies.values()
        )

    async def _remove(self, workflow_id: str) -> None:
        try:
            await self._n8n.delete(workflow_id)
        except Exception:
            log.warning("could not remove a sandbox copy n8n did not keep as sent")


def _n8n_words(error: N8nError) -> str:
    """n8n's own message in its refusal, which N8nError holds after the status."""
    text = str(error)
    answer = text.partition(f"HTTP {error.status} ")[2]
    try:
        message = json.loads(answer).get("message")
    except ValueError, AttributeError:
        message = None
    return message if isinstance(message, str) and message else answer or text


def _not_kept(sent: Mapping[str, Any], held: Mapping[str, Any] | None) -> tuple[str, ...]:
    """What n8n kept other than what was sent, named as the digest reads it."""
    if held is None:
        return (NOT_KEPT,)
    ours, theirs = sandbox_form(sent), sandbox_form(held)
    a, b = _blocks(ours), _blocks(theirs)
    names = sorted(name for name in a.keys() | b.keys() if a.get(name) != b.get(name))
    changed = [f"the block “{name}”" for name in names] + [
        f"its {part}"
        for part in PARTS
        if workflow_digest({part: ours[part]}) != workflow_digest({part: theirs[part]})
    ]
    if not changed:
        return (NOT_KEPT,)
    return (f"{NOT_KEPT[:-1]}: it changed {', '.join(changed)}.",)


def _blocks(form: Mapping[str, Any]) -> dict[str, str]:
    """Each block's digest by its name: the digest of a workflow of that block alone."""
    nodes = cast(list[Mapping[str, Any]], form["nodes"])
    return {
        str(node.get("name")): workflow_digest({"nodes": [node]})
        for node in nodes
        if node.get("type") != STICKY_NOTE
    }
