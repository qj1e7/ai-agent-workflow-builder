from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from platform_api.auth import DEV_PEOPLE
from platform_api.orchestration import people as rules
from platform_api.orchestration.confirmations import (
    Confirmation,
    ConfirmationDecision,
    ConfirmationId,
    ConfirmationKind,
    DecideRefusal,
    DecideRefused,
    decide,
    digest_of,
    why_not,
)
from platform_api.orchestration.people import Added, Changed, PeopleRefusal, Person, Refused
from platform_api.shared import Principal, Role, UserId

NOW = datetime(2026, 11, 3, 2, 14, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)


def person(
    id: str,
    operator: bool = False,
    approver: bool = False,
    removed: bool = False,
    admin: bool = False,
) -> Person:
    return Person(
        id=UserId(id),
        email=f"{id}@example.test",
        display=id.capitalize(),
        is_operator=operator,
        is_approver=approver,
        added_by=rules.DEPLOY,
        added_at=NOW,
        removed_at=NOW if removed else None,
        is_admin=admin,
    )


ALICE = person("alice", operator=True, approver=True)
BOB = person("bob", approver=True)
CAROL = person("carol", operator=True)
DAVE = person("dave", operator=True)
ERIN = person("erin", approver=True)
GONE = Person(
    id=UserId("gone"),
    email="gone@example.test",
    display="Gone",
    is_operator=False,
    is_approver=False,
    added_by=rules.DEPLOY,
    added_at=NOW,
    entra_oid="oid-gone",
    bound_at=NOW,
    removed_at=NOW,
)
TEAM = [ALICE, BOB, CAROL, DAVE, GONE]

next_id = iter(f"per_{n}" for n in range(1, 100))


def new_id() -> UserId:
    return UserId(next(next_id))


def refused(outcome: object) -> PeopleRefusal:
    assert isinstance(outcome, Refused), outcome
    return outcome.reason


def changed(outcome: object) -> Changed:
    assert isinstance(outcome, Changed), outcome
    return outcome


def test_the_dev_seed_is_alice_bob_and_carol_with_their_roles():
    seeded = rules.seed_people(DEV_PEOPLE, NOW)
    assert [(p.id, p.is_operator, p.is_approver, p.is_admin, p.email) for p in seeded] == [
        ("alice", True, True, True, "alice@example.test"),
        ("bob", False, True, True, "bob@example.test"),
        ("carol", True, False, False, "carol@example.test"),
    ]
    assert all(p.added_by == rules.DEPLOY and p.added_at == NOW for p in seeded)
    assert rules.seed_summary(seeded) == (
        "The deploy put Alice (alice@example.test, Operator, Approver and Admin), "
        "Bob (bob@example.test, Approver and Admin) and Carol (carol@example.test, Operator) "
        "on the list."
    )


def test_the_dev_seed_keeps_an_operator_who_is_no_admin():
    seeded = rules.seed_people(DEV_PEOPLE, NOW)
    assert [p.id for p in seeded if p.is_operator and not p.is_admin] == ["carol"]
    assert len(rules.admins(seeded)) == rules.MIN_ADMINS


@pytest.mark.parametrize(
    ("flags", "roles"),
    [
        ((True, False, False), {Role.OPERATOR}),
        ((False, True, False), {Role.APPROVER}),
        ((False, False, True), {Role.ADMIN}),
        ((True, True, True), {Role.OPERATOR, Role.APPROVER, Role.ADMIN}),
        ((False, False, False), set[Role]()),
    ],
)
def test_the_three_flags_give_the_roles(flags: tuple[bool, bool, bool], roles: set[Role]):
    assert rules.roles_from(*flags) == roles
    assert rules.roles_from(flags[0], flags[1]) == roles - {Role.ADMIN}
    operator, approver, admin = flags
    assert person("x", operator, approver, admin=admin).roles == roles


@pytest.mark.parametrize(
    ("roles", "words"),
    [
        ({Role.OPERATOR}, "Operator"),
        ({Role.APPROVER}, "Approver"),
        ({Role.ADMIN}, "Admin"),
        ({Role.OPERATOR, Role.APPROVER}, "Operator and Approver"),
        ({Role.ADMIN, Role.OPERATOR}, "Operator and Admin"),
        ({Role.ADMIN, Role.APPROVER}, "Approver and Admin"),
        ({Role.ADMIN, Role.APPROVER, Role.OPERATOR}, "Operator, Approver and Admin"),
    ],
)
def test_role_words_name_every_mix_in_one_order(roles: set[Role], words: str):
    assert rules.role_words(roles) == words


def test_the_first_people_may_overlap_and_get_names_from_their_emails():
    seeded = rules.first_people(
        "Jo.Tan@ncs.example", ["jo.tan@ncs.example", "mei_lin@ncs.example"], NOW, new_id
    )
    assert [(p.email, p.display, p.is_operator, p.is_approver) for p in seeded] == [
        ("Jo.Tan@ncs.example", "Jo Tan", True, True),
        ("mei_lin@ncs.example", "Mei Lin", False, True),
    ]
    assert len({p.id for p in seeded}) == 2


class TestFirstAdmins:
    def test_a_named_person_on_the_list_becomes_an_admin(self):
        made = rules.first_admins(
            TEAM, ("ALICE@example.test", " carol@example.test "), LATER, new_id
        )
        assert made is not None
        assert [(p.id, p.roles) for p in made.people] == [
            ("alice", frozenset({Role.OPERATOR, Role.APPROVER, Role.ADMIN})),
            ("carol", frozenset({Role.OPERATOR, Role.ADMIN})),
        ]
        assert made.people[0] == replace(ALICE, is_admin=True)
        assert made.summary == (
            "The deploy made Alice (alice@example.test) and Carol (carol@example.test) Admins."
        )

    def test_a_named_person_not_on_the_list_is_added_as_an_admin_alone(self):
        made = rules.first_admins(TEAM, ("alice@example.test", "Jo.Tan@ncs.example"), LATER, new_id)
        assert made is not None
        jo = made.people[1]
        assert (jo.email, jo.display, jo.roles, jo.added_by, jo.added_at) == (
            "Jo.Tan@ncs.example",
            "Jo Tan",
            frozenset({Role.ADMIN}),
            rules.DEPLOY,
            LATER,
        )
        assert jo.id.startswith("per_") and jo.id not in {p.id for p in TEAM}
        assert made.summary == (
            "The deploy made Alice (alice@example.test) and Jo Tan (Jo.Tan@ncs.example) Admins, "
            "and added Jo Tan to the list."
        )

    def test_a_removed_person_comes_back_under_the_same_id_as_an_admin_alone(self):
        made = rules.first_admins(TEAM, ("GONE@example.test", "bob@example.test"), LATER, new_id)
        assert made is not None
        back = made.people[0]
        assert (back.id, back.email, back.display, back.roles) == (
            "gone",
            "GONE@example.test",
            "Gone",
            frozenset({Role.ADMIN}),
        )
        assert (back.removed_at, back.entra_oid, back.bound_at) == (None, None, None)
        assert (back.added_by, back.added_at, back.n8n_access) == (rules.DEPLOY, LATER, False)
        assert made.summary == (
            "The deploy made Gone (GONE@example.test) and Bob (bob@example.test) Admins, "
            "and added Gone to the list."
        )

    def test_nothing_changes_while_someone_on_the_list_holds_admin(self):
        team = [*TEAM, person("fay", admin=True)]
        assert (
            rules.first_admins(team, ("bob@example.test", "x@ncs.example"), LATER, new_id) is None
        )
        once_admin = replace(person("hal", admin=True), removed_at=NOW)
        made = rules.first_admins(
            [*TEAM, once_admin], ("bob@example.test", "carol@example.test"), LATER, new_id
        )
        assert made is not None

    def test_the_dev_seed_gives_its_admins_back_to_a_list_seeded_before_the_role(self):
        made = rules.dev_admins([*TEAM, person("erin", approver=True)], DEV_PEOPLE)
        assert made is not None
        assert made.people == [replace(ALICE, is_admin=True), replace(BOB, is_admin=True)]
        assert made.summary == (
            "The deploy made Alice (alice@example.test) and Bob (bob@example.test) Admins."
        )
        assert rules.dev_admins([*TEAM, person("fay", admin=True)], DEV_PEOPLE) is None
        assert rules.dev_admins([CAROL, DAVE], DEV_PEOPLE) is None
        assert rules.dev_admins([replace(ALICE, removed_at=NOW), BOB], DEV_PEOPLE) == (
            rules.MadeAdmins(
                [replace(BOB, is_admin=True)], "The deploy made Bob (bob@example.test) an Admin."
            )
        )


class TestAddPerson:
    def test_an_operator_adds_an_operator_at_once(self):
        outcome = rules.add_person(
            ALICE, TEAM, " Erin@example.test ", "Erin", True, False, NOW, new_id
        )
        assert isinstance(outcome, Added)
        assert (outcome.person.email, outcome.person.is_operator, outcome.person.is_approver) == (
            "Erin@example.test",
            True,
            False,
        )
        assert (outcome.person.added_by, outcome.ask_approver) == ("alice", False)
        assert outcome.summary == "Alice added Erin (Erin@example.test) as an Operator."

    def test_ticking_approver_asks_instead_of_granting(self):
        outcome = rules.add_person(
            ALICE, TEAM, "erin@example.test", "Erin", False, True, NOW, new_id
        )
        assert isinstance(outcome, Added)
        assert (outcome.person.is_approver, outcome.ask_approver) == (False, True)
        assert outcome.summary == (
            "Alice added Erin (erin@example.test), asked to make Erin an Approver. "
            "Another Approver must confirm."
        )

    def test_both_roles_grant_operator_and_ask_for_approver(self):
        outcome = rules.add_person(
            ALICE, TEAM, "erin@example.test", "Erin", True, True, NOW, new_id
        )
        assert isinstance(outcome, Added)
        assert (outcome.person.is_operator, outcome.ask_approver) == (True, True)
        assert "as an Operator and asked to make Erin an Approver" in outcome.summary

    def test_only_an_operator_adds(self):
        outcome = rules.add_person(BOB, TEAM, "erin@example.test", "Erin", True, False, NOW, new_id)
        assert refused(outcome) is PeopleRefusal.NOT_AN_OPERATOR

    @pytest.mark.parametrize("email", ["erin", "erin@", "@example.test", "erin @example.test", ""])
    def test_an_email_is_required(self, email: str):
        outcome = rules.add_person(ALICE, TEAM, email, "Erin", True, False, NOW, new_id)
        assert refused(outcome) is PeopleRefusal.BAD_EMAIL

    def test_a_name_and_at_least_one_role_are_required(self):
        no_role = rules.add_person(
            ALICE, TEAM, "erin@example.test", "Erin", False, False, NOW, new_id
        )
        no_name = rules.add_person(ALICE, TEAM, "erin@example.test", "  ", True, False, NOW, new_id)
        assert (refused(no_role), refused(no_name)) == (
            PeopleRefusal.NO_ROLE,
            PeopleRefusal.NO_ROLE,
        )

    def test_an_email_already_on_the_list_is_refused_ignoring_case(self):
        outcome = rules.add_person(
            ALICE, TEAM, "BOB@example.test", "Bobby", True, False, NOW, new_id
        )
        assert refused(outcome) is PeopleRefusal.ALREADY_ON_THE_LIST

    def test_a_removed_person_comes_back_under_the_same_id(self):
        outcome = rules.add_person(
            ALICE, TEAM, "gone@example.test", "Gone", True, False, LATER, new_id
        )
        assert isinstance(outcome, Added)
        assert (outcome.person.id, outcome.person.removed_at, outcome.person.is_operator) == (
            "gone",
            None,
            True,
        )
        assert outcome.person.added_at == LATER

    def test_a_removed_person_comes_back_unbound_and_signs_in_afresh(self):
        outcome = rules.add_person(
            ALICE, TEAM, "gone@example.test", "Gone", True, False, LATER, new_id
        )
        assert isinstance(outcome, Added)
        assert (outcome.person.entra_oid, outcome.person.bound_at) == (None, None)


class TestOperatorRole:
    def test_an_operator_grants_it_at_once(self):
        outcome = changed(rules.set_operator(ALICE, TEAM, BOB, True))
        assert outcome.person.is_operator is True
        assert outcome.summary == "Alice made Bob an Operator."

    def test_an_operator_removes_it_at_once(self):
        outcome = changed(rules.set_operator(CAROL, TEAM, ALICE, False))
        assert (outcome.person.is_operator, outcome.person.is_approver) == (False, True)
        assert outcome.summary == "Carol removed Alice’s Operator role."

    def test_nobody_removes_their_own_operator_role(self):
        assert (
            refused(rules.set_operator(ALICE, TEAM, ALICE, False))
            is PeopleRefusal.OWN_OPERATOR_ROLE
        )

    def test_two_operators_cannot_strip_each_other_at_the_same_moment(self):
        fay = person("fay", operator=True, approver=True)
        team = [ALICE, BOB, fay]
        first = changed(rules.set_operator(ALICE, team, fay, False))
        after = [ALICE, BOB, first.person]
        assert rules.operators(after) == [ALICE]
        assert refused(rules.set_operator(first.person, after, ALICE, False)) is (
            PeopleRefusal.NOT_AN_OPERATOR
        )

    def test_everyone_keeps_at_least_one_role(self):
        assert refused(rules.set_operator(ALICE, TEAM, CAROL, False)) is PeopleRefusal.NO_ROLE

    def test_an_operator_who_is_an_admin_may_lose_the_operator_role(self):
        fay = person("fay", operator=True, admin=True)
        outcome = changed(rules.set_operator(ALICE, [*TEAM, fay], fay, False))
        assert outcome.person.roles == frozenset({Role.ADMIN})
        assert outcome.summary == "Alice removed Fay’s Operator role."

    def test_granting_a_role_someone_has_changes_nothing(self):
        assert changed(rules.set_operator(ALICE, TEAM, CAROL, True)).summary is None
        assert changed(rules.set_operator(ALICE, TEAM, BOB, False)).summary is None

    def test_only_an_operator_changes_it(self):
        assert refused(rules.set_operator(BOB, TEAM, CAROL, False)) is PeopleRefusal.NOT_AN_OPERATOR
        assert refused(rules.set_operator(GONE, TEAM, CAROL, True)) is PeopleRefusal.NOT_AN_OPERATOR


class TestApproverRole:
    def test_asking_opens_a_confirmation(self):
        outcome = changed(rules.ask_approver(ALICE, TEAM, DAVE, pending=()))
        assert outcome.person.is_approver is False
        assert outcome.summary == (
            "Alice asked to make Dave an Approver. Another Approver must confirm."
        )

    def test_asking_twice_or_for_an_approver_is_refused(self):
        assert refused(rules.ask_approver(ALICE, TEAM, DAVE, pending=[DAVE.id])) is (
            PeopleRefusal.ALREADY_ASKED
        )
        assert refused(rules.ask_approver(ALICE, TEAM, BOB, pending=())) is (
            PeopleRefusal.ALREADY_AN_APPROVER
        )
        assert refused(rules.ask_approver(BOB, TEAM, DAVE, pending=())) is (
            PeopleRefusal.NOT_AN_OPERATOR
        )

    def test_removing_keeps_two_confirmed_approvers(self):
        assert refused(rules.remove_approver(CAROL, TEAM, BOB, pending=())) is (
            PeopleRefusal.TWO_APPROVERS
        )
        three = [*TEAM, ERIN]
        outcome = changed(rules.remove_approver(CAROL, three, ALICE, pending=()))
        assert outcome.person.roles == frozenset({Role.OPERATOR})
        assert outcome.summary == "Carol removed Alice’s Approver role."

    def test_a_pending_approver_does_not_count_towards_the_floor(self):
        three = [ALICE, BOB, CAROL, person("erin")]
        assert refused(rules.remove_approver(CAROL, three, BOB, pending=[UserId("erin")])) is (
            PeopleRefusal.TWO_APPROVERS
        )

    def test_removing_while_a_confirmation_waits_is_refused(self):
        assert refused(rules.remove_approver(ALICE, TEAM, DAVE, pending=[DAVE.id])) is (
            PeopleRefusal.CONFIRMATION_WAITING
        )

    def test_an_approver_only_person_cannot_lose_their_only_role(self):
        team = [ALICE, BOB, CAROL, ERIN]
        assert refused(rules.remove_approver(CAROL, team, BOB, pending=())) is PeopleRefusal.NO_ROLE
        assert changed(rules.remove_approver(CAROL, team, ALICE, pending=())).person.roles == (
            frozenset({Role.OPERATOR})
        )

    def test_an_approver_who_is_an_admin_may_lose_the_approver_role(self):
        fay = person("fay", approver=True, admin=True)
        outcome = changed(rules.remove_approver(CAROL, [*TEAM, fay], fay, pending=()))
        assert outcome.person.roles == frozenset({Role.ADMIN})
        assert outcome.summary == "Carol removed Fay’s Approver role."

    def test_removing_what_nobody_has_changes_nothing(self):
        assert changed(rules.remove_approver(ALICE, TEAM, CAROL, pending=())).summary is None

    def test_a_confirmed_grant_sets_the_flag(self):
        assert rules.grant_approver(DAVE) == (replace(DAVE, is_approver=True), "")


class TestN8nAccess:
    def test_an_operator_gives_an_operator_n8n_access_and_ends_it(self):
        given = changed(rules.set_n8n_access(ALICE, DAVE, True))
        assert (given.person.n8n_access, given.summary) == (True, "Alice gave Dave n8n access.")
        ended = changed(rules.set_n8n_access(CAROL, given.person, False))
        assert (ended.person.n8n_access, ended.summary) == (
            False,
            "Carol removed Dave’s n8n access.",
        )

    def test_only_an_operator_who_is_no_approver_may_hold_it(self):
        for who in (ALICE, BOB):
            assert refused(rules.set_n8n_access(CAROL, who, True)) is (
                PeopleRefusal.N8N_OPERATORS_ONLY
            )

    def test_only_an_operator_changes_it(self):
        assert refused(rules.set_n8n_access(BOB, DAVE, True)) is PeopleRefusal.NOT_AN_OPERATOR
        assert refused(rules.set_n8n_access(GONE, DAVE, True)) is PeopleRefusal.NOT_AN_OPERATOR

    def test_setting_it_as_it_is_changes_nothing(self):
        assert changed(rules.set_n8n_access(ALICE, DAVE, False)).summary is None

    def test_gaining_the_approver_role_ends_it_and_says_so(self):
        holder = replace(DAVE, n8n_access=True)
        approver, ended = rules.grant_approver(holder)
        assert (approver.is_approver, approver.n8n_access) == (True, False)
        assert ended == " Dave’s n8n access ended, because Approvers can’t have it."

    def test_losing_the_operator_role_ends_it(self):
        holder = replace(ALICE, n8n_access=True)
        outcome = changed(rules.set_operator(CAROL, [holder, BOB, CAROL], holder, False))
        assert outcome.person.n8n_access is False
        assert outcome.summary == (
            "Carol removed Alice’s Operator role. Alice’s n8n access ended, because only "
            "Operators can have it."
        )

    def test_leaving_the_list_ends_it_and_coming_back_does_not_restore_it(self):
        holder = replace(DAVE, n8n_access=True)
        gone = changed(rules.remove_person(ALICE, [ALICE, BOB, CAROL, holder], holder, LATER))
        assert gone.person.n8n_access is False
        back = rules.add_person(
            ALICE, [gone.person], DAVE.email, "Dave", True, False, LATER, new_id
        )
        assert isinstance(back, Added) and back.person.n8n_access is False

    def test_the_principal_carries_it(self):
        assert replace(DAVE, n8n_access=True).principal.n8n_access is True


class TestRemovePerson:
    def test_an_operator_removes_someone_softly(self):
        outcome = changed(rules.remove_person(ALICE, TEAM, DAVE, LATER))
        assert (outcome.person.removed_at, outcome.person.roles) == (LATER, frozenset())
        assert outcome.summary == "Alice removed Dave from the list."

    def test_a_removed_admin_holds_no_role_and_comes_back_without_it(self):
        fay, gus, hal = (person(n, admin=True) for n in ("fay", "gus", "hal"))
        gone = changed(rules.remove_person(ALICE, [*TEAM, fay, gus, hal], fay, LATER)).person
        assert (gone.is_admin, gone.roles, gone.on_list) == (False, frozenset(), False)
        back = rules.add_person(ALICE, [gone], fay.email, "Fay", True, False, LATER, new_id)
        assert isinstance(back, Added) and back.person.roles == frozenset({Role.OPERATOR})

    def test_at_least_two_people_stay_admins(self):
        fay, gus = person("fay", admin=True), person("gus", operator=True, admin=True)
        team = [*TEAM, fay, gus]
        assert refused(rules.remove_person(ALICE, team, fay, LATER)) is PeopleRefusal.TWO_ADMINS
        assert refused(rules.remove_person(ALICE, team, gus, LATER)) is PeopleRefusal.TWO_ADMINS
        assert rules.REFUSAL_MESSAGES[PeopleRefusal.TWO_ADMINS] == (
            "At least two people must stay Admins."
        )
        hal = person("hal", admin=True)
        assert changed(rules.remove_person(ALICE, [*team, hal], fay, LATER)).person.on_list is False
        assert changed(rules.remove_person(ALICE, team, DAVE, LATER)).person.on_list is False

    def test_a_removed_admin_does_not_count_towards_the_floor(self):
        fay, gus = person("fay", admin=True), person("gus", admin=True)
        gone = replace(person("hal"), removed_at=NOW)
        assert refused(rules.remove_person(ALICE, [*TEAM, fay, gus, gone], fay, LATER)) is (
            PeopleRefusal.TWO_ADMINS
        )

    def test_removing_someone_lets_go_of_their_sign_in(self):
        bound = replace(DAVE, entra_oid="oid-dave", bound_at=NOW)
        outcome = changed(rules.remove_person(ALICE, [ALICE, BOB, CAROL, bound], bound, LATER))
        assert (outcome.person.entra_oid, outcome.person.bound_at) == (None, None)

    def test_nobody_removes_themselves(self):
        assert refused(rules.remove_person(ALICE, TEAM, ALICE, LATER)) is PeopleRefusal.YOURSELF

    def test_the_two_approver_floor_holds(self):
        assert refused(rules.remove_person(CAROL, TEAM, BOB, LATER)) is PeopleRefusal.TWO_APPROVERS
        assert (
            refused(rules.remove_person(CAROL, TEAM, ALICE, LATER)) is PeopleRefusal.TWO_APPROVERS
        )
        three = [*TEAM, ERIN]
        assert changed(rules.remove_person(CAROL, three, BOB, LATER)).person.removed_at == LATER

    def test_an_operator_who_is_not_the_last_can_go(self):
        team = [ALICE, BOB, DAVE]
        assert changed(rules.remove_person(ALICE, team, DAVE, LATER)).person.on_list is False

    def test_only_an_operator_removes(self):
        assert refused(rules.remove_person(BOB, TEAM, DAVE, LATER)) is PeopleRefusal.NOT_AN_OPERATOR

    def test_someone_left_with_no_role_leaves_the_list(self):
        dropped = rules.drop_if_roleless(person("erin"), (), LATER)
        assert dropped is not None
        assert (dropped.person.removed_at, dropped.summary) == (
            LATER,
            "Erin was removed from the list, because Erin has no other role.",
        )
        assert rules.drop_if_roleless(person("erin"), [UserId("erin")], LATER) is None
        assert rules.drop_if_roleless(CAROL, (), LATER) is None
        assert rules.drop_if_roleless(GONE, (), LATER) is None
        assert rules.drop_if_roleless(person("fay", admin=True), (), LATER) is None


ASKED_CHANGE = {"person_id": "dave", "role": "approver", "added_at": NOW.isoformat()}
ASKED = Confirmation(
    id=ConfirmationId("cfm_1"),
    kind=ConfirmationKind.APPROVER,
    about=DAVE.id,
    change=ASKED_CHANGE,
    digest=digest_of(ConfirmationKind.APPROVER, DAVE.id, ALICE.id, NOW, ASKED_CHANGE),
    asked_by=ALICE.id,
    asked_at=NOW,
)


class TestDecideConfirmation:
    def test_another_approver_confirms_once(self):
        decided = decide(ASKED, BOB.principal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        assert isinstance(decided, Confirmation)
        assert (decided.decided_by, decided.decision, decided.decided_at) == (
            "bob",
            ConfirmationDecision.CONFIRMED,
            LATER,
        )
        again = decide(decided, ERIN.principal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        assert isinstance(again, DecideRefused)
        assert again.reason is DecideRefusal.ALREADY_DECIDED

    def test_the_asker_and_the_person_it_is_about_cannot_decide(self):
        asker = decide(ASKED, ALICE.principal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        about = decide(ASKED, DAVE.principal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        assert isinstance(asker, DecideRefused) and asker.reason is DecideRefusal.YOU_ASKED
        assert isinstance(about, DecideRefused) and about.reason is DecideRefusal.NOT_AN_APPROVER
        dave_approver = Principal(DAVE.id, frozenset({Role.APPROVER}), "Dave")
        about = decide(ASKED, dave_approver, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        assert isinstance(about, DecideRefused) and about.reason is DecideRefusal.ABOUT_YOU

    def test_only_an_approver_decides(self):
        outcome = decide(ASKED, CAROL.principal, ConfirmationDecision.NOT_NOW, ASKED.digest, LATER)
        assert isinstance(outcome, DecideRefused)
        assert outcome.reason is DecideRefusal.NOT_AN_APPROVER

    def test_a_changed_digest_is_refused(self):
        outcome = decide(
            ASKED, BOB.principal, ConfirmationDecision.CONFIRMED, "sha256:" + "0" * 64, LATER
        )
        assert isinstance(outcome, DecideRefused)
        assert outcome.reason is DecideRefusal.DIGEST_CHANGED

    def test_a_removed_person_is_not_made_an_approver(self):
        outcome = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            about_on_list=False,
        )
        assert isinstance(outcome, DecideRefused)
        assert outcome.reason is DecideRefusal.PERSON_REMOVED

    def test_a_request_about_a_re_added_person_does_not_match(self):
        outcome = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            about_added_at=LATER,
        )
        assert isinstance(outcome, DecideRefused)
        assert outcome.reason is DecideRefusal.PERSON_REMOVED
        fine = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            about_added_at=NOW,
        )
        assert isinstance(fine, Confirmation)

    def test_a_request_whose_asker_is_no_longer_an_operator_cannot_be_confirmed(self):
        outcome = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            asker_is_operator=False,
        )
        assert isinstance(outcome, DecideRefused)
        assert outcome.reason is DecideRefusal.ASKER_GONE
        assert why_not(ASKED, BOB.principal, asker_is_operator=False) is DecideRefusal.ASKER_GONE

    def test_not_now_still_closes_a_request_whose_asker_is_gone(self):
        outcome = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.NOT_NOW,
            ASKED.digest,
            LATER,
            asker_is_operator=False,
        )
        assert isinstance(outcome, Confirmation)
        assert outcome.decision is ConfirmationDecision.NOT_NOW
        carol = decide(
            ASKED,
            CAROL.principal,
            ConfirmationDecision.NOT_NOW,
            ASKED.digest,
            LATER,
            asker_is_operator=False,
        )
        assert isinstance(carol, DecideRefused) and carol.reason is DecideRefusal.NOT_AN_APPROVER

    def test_why_not_matches_the_decision(self):
        assert why_not(ASKED, BOB.principal) is None
        assert why_not(ASKED, ALICE.principal) is DecideRefusal.YOU_ASKED
        assert why_not(ASKED, CAROL.principal) is DecideRefusal.NOT_AN_APPROVER

    def test_the_digest_names_this_request_only(self):
        other = digest_of(ConfirmationKind.APPROVER, DAVE.id, ALICE.id, LATER, dict(ASKED.change))
        assert other != ASKED.digest
        assert ASKED.digest.startswith("sha256:")
