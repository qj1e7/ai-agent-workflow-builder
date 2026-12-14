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
from platform_api.orchestration.people import (
    Added,
    Asked,
    Changed,
    PeopleRefusal,
    Person,
    Refused,
)
from platform_api.shared import Role, UserId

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


# Alice and Bob are the two Admins (ADR 0069), and Carol is an Operator who is no Admin.
ALICE = person("alice", operator=True, approver=True, admin=True)
BOB = person("bob", approver=True, admin=True)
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
NO_ADMINS = [replace(p, is_admin=False) for p in TEAM]
"""The team as it was before the Admin role, for FIRST_ADMINS and the dev seed."""
NO_ALICE, NO_BOB = NO_ADMINS[0], NO_ADMINS[1]
HAL = person("hal", admin=True)
"""A third Admin, so one may leave."""

next_id = iter(f"per_{n}" for n in range(1, 100))


def new_id() -> UserId:
    return UserId(next(next_id))


def refused(outcome: object) -> PeopleRefusal:
    assert isinstance(outcome, Refused), outcome
    return outcome.reason


def changed(outcome: object) -> Changed:
    assert isinstance(outcome, Changed), outcome
    return outcome


def asked(outcome: object) -> Asked:
    assert isinstance(outcome, Asked), outcome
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
            NO_ADMINS, ("ALICE@example.test", " carol@example.test "), LATER, new_id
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
        made = rules.first_admins(
            NO_ADMINS, ("alice@example.test", "Jo.Tan@ncs.example"), LATER, new_id
        )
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
        made = rules.first_admins(
            NO_ADMINS, ("GONE@example.test", "bob@example.test"), LATER, new_id
        )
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
        team = [*NO_ADMINS, person("fay", admin=True)]
        assert (
            rules.first_admins(team, ("bob@example.test", "x@ncs.example"), LATER, new_id) is None
        )
        once_admin = replace(person("hal", admin=True), removed_at=NOW)
        made = rules.first_admins(
            [*NO_ADMINS, once_admin], ("bob@example.test", "carol@example.test"), LATER, new_id
        )
        assert made is not None

    def test_the_dev_seed_gives_its_admins_back_to_a_list_seeded_before_the_role(self):
        made = rules.dev_admins([*NO_ADMINS, person("erin", approver=True)], DEV_PEOPLE)
        assert made is not None
        assert made.people == [replace(ALICE, is_admin=True), replace(BOB, is_admin=True)]
        assert made.summary == (
            "The deploy made Alice (alice@example.test) and Bob (bob@example.test) Admins."
        )
        assert rules.dev_admins([*NO_ADMINS, person("fay", admin=True)], DEV_PEOPLE) is None
        assert rules.dev_admins([CAROL, DAVE], DEV_PEOPLE) is None
        assert rules.dev_admins([replace(NO_ALICE, removed_at=NOW), NO_BOB], DEV_PEOPLE) == (
            rules.MadeAdmins(
                [replace(BOB, is_admin=True)], "The deploy made Bob (bob@example.test) an Admin."
            )
        )


class TestAddPerson:
    def test_an_admin_adds_an_operator_at_once(self):
        outcome = rules.add_person(
            ALICE, TEAM, " Erin@example.test ", "Erin", True, False, NOW, new_id
        )
        assert isinstance(outcome, Added)
        assert (outcome.person.email, outcome.person.is_operator, outcome.person.is_approver) == (
            "Erin@example.test",
            True,
            False,
        )
        assert (outcome.person.added_by, outcome.ask) == ("alice", ())
        assert outcome.summary == "Alice added Erin (Erin@example.test) as an Operator."

    def test_ticking_approver_or_admin_asks_a_second_admin_instead_of_granting(self):
        outcome = rules.add_person(
            ALICE, TEAM, "erin@example.test", "Erin", False, True, NOW, new_id, admin=True
        )
        assert isinstance(outcome, Added)
        assert outcome.person.roles == frozenset()
        assert outcome.ask == (Role.APPROVER, Role.ADMIN)
        assert outcome.summary == "Alice added Erin (erin@example.test)."

    def test_admin_alone_is_a_role_to_pick(self):
        outcome = rules.add_person(
            ALICE, TEAM, "erin@example.test", "Erin", False, False, NOW, new_id, admin=True
        )
        assert isinstance(outcome, Added) and outcome.ask == (Role.ADMIN,)

    def test_the_line_asking_for_a_role_names_the_second_admin(self):
        erin = person("erin")
        assert rules.asked_words(ALICE, erin, Role.APPROVER, True) == (
            "Alice asked to make Erin an Approver. Another Admin must confirm."
        )
        assert rules.asked_words(ALICE, erin, Role.ADMIN, True) == (
            "Alice asked to make Erin an Admin. Another Admin must confirm."
        )

    def test_only_an_admin_adds(self):
        for who in (CAROL, GONE, replace(ALICE, is_admin=False)):
            outcome = rules.add_person(
                who, TEAM, "erin@example.test", "Erin", True, False, NOW, new_id
            )
            assert refused(outcome) is PeopleRefusal.NOT_AN_ADMIN
        assert rules.REFUSAL_MESSAGES[PeopleRefusal.NOT_AN_ADMIN] == (
            "Only an Admin can change Settings."
        )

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

    def test_a_removed_person_comes_back_under_the_same_id_unbound(self):
        outcome = rules.add_person(
            ALICE, TEAM, "gone@example.test", "Gone", True, False, LATER, new_id
        )
        assert isinstance(outcome, Added)
        back = outcome.person
        assert (back.id, back.removed_at, back.is_operator, back.added_at) == (
            "gone",
            None,
            True,
            LATER,
        )
        assert (back.entra_oid, back.bound_at) == (None, None)


class TestOperatorRole:
    def test_an_admin_gives_someone_else_it_at_once(self):
        outcome = changed(rules.set_operator(ALICE, TEAM, BOB, True))
        assert outcome.person.is_operator is True
        assert outcome.summary == "Alice made Bob an Operator."

    def test_an_admin_ends_someone_elses_at_once(self):
        outcome = changed(rules.set_operator(BOB, TEAM, ALICE, False))
        assert outcome.person.roles == frozenset({Role.APPROVER, Role.ADMIN})
        assert outcome.summary == "Bob removed Alice’s Operator role."

    def test_a_change_to_your_own_operator_role_waits_for_a_second_admin(self):
        ends = asked(rules.set_operator(ALICE, [*TEAM, ERIN], ALICE, False))
        assert (ends.person, ends.role, ends.on) == (ALICE, Role.OPERATOR, False)
        assert (
            ends.summary == "Alice asked to give up the Operator role. Another Admin must confirm."
        )
        gives = asked(rules.set_operator(BOB, TEAM, BOB, True))
        assert (gives.role, gives.on) == (Role.OPERATOR, True)
        assert gives.summary == "Bob asked to become an Operator. Another Admin must confirm."

    def test_asking_again_while_your_own_change_waits_is_refused(self):
        pending = frozenset({(Role.OPERATOR, BOB.id)})
        assert refused(rules.set_operator(BOB, TEAM, BOB, True, pending)) is (
            PeopleRefusal.ALREADY_ASKED
        )
        assert refused(rules.set_operator(ALICE, TEAM, BOB, True, pending)) is (
            PeopleRefusal.CONFIRMATION_WAITING
        )

    def test_at_least_one_operator_stays(self):
        team = [ALICE, BOB, person("fay", approver=True, admin=True)]
        assert refused(rules.set_operator(BOB, team, ALICE, False)) is PeopleRefusal.LAST_OPERATOR
        assert refused(rules.set_operator(ALICE, team, ALICE, False)) is (
            PeopleRefusal.LAST_OPERATOR
        )

    def test_everyone_keeps_at_least_one_role(self):
        assert refused(rules.set_operator(ALICE, TEAM, CAROL, False)) is PeopleRefusal.NO_ROLE

    def test_granting_a_role_someone_has_changes_nothing(self):
        assert changed(rules.set_operator(ALICE, TEAM, CAROL, True)).summary is None
        assert changed(rules.set_operator(ALICE, TEAM, BOB, False)).summary is None

    def test_only_an_admin_changes_it(self):
        assert refused(rules.set_operator(CAROL, TEAM, DAVE, False)) is PeopleRefusal.NOT_AN_ADMIN
        assert refused(rules.set_operator(GONE, TEAM, BOB, True)) is PeopleRefusal.NOT_AN_ADMIN


class TestApproverRole:
    def test_asking_waits_for_a_second_admin(self):
        outcome = asked(rules.ask_approver(ALICE, TEAM, DAVE, pending=frozenset()))
        assert (outcome.person, outcome.role, outcome.on) == (DAVE, Role.APPROVER, True)
        assert (
            outcome.summary == "Alice asked to make Dave an Approver. Another Admin must confirm."
        )

    def test_asking_twice_or_for_an_approver_is_refused(self):
        pending = frozenset({(Role.APPROVER, DAVE.id)})
        assert refused(rules.ask_approver(ALICE, TEAM, DAVE, pending)) is (
            PeopleRefusal.ALREADY_ASKED
        )
        assert refused(rules.ask_approver(ALICE, TEAM, BOB, frozenset())) is (
            PeopleRefusal.ALREADY_AN_APPROVER
        )
        assert refused(rules.ask_approver(CAROL, TEAM, DAVE, frozenset())) is (
            PeopleRefusal.NOT_AN_ADMIN
        )

    def test_a_waiting_admin_request_does_not_block_an_approver_request(self):
        pending = frozenset({(Role.ADMIN, DAVE.id)})
        assert asked(rules.ask_approver(ALICE, TEAM, DAVE, pending)).role is Role.APPROVER

    def test_ending_someone_elses_keeps_two_approvers(self):
        assert refused(rules.remove_approver(ALICE, TEAM, BOB, frozenset())) is (
            PeopleRefusal.TWO_APPROVERS
        )
        outcome = changed(rules.remove_approver(BOB, [*TEAM, ERIN], ALICE, frozenset()))
        assert outcome.person.roles == frozenset({Role.OPERATOR, Role.ADMIN})
        assert outcome.summary == "Bob removed Alice’s Approver role."

    def test_ending_your_own_waits_for_a_second_admin(self):
        outcome = asked(rules.remove_approver(ALICE, [*TEAM, ERIN], ALICE, frozenset()))
        assert (outcome.role, outcome.on) == (Role.APPROVER, False)
        assert outcome.summary == (
            "Alice asked to give up the Approver role. Another Admin must confirm."
        )
        assert refused(rules.remove_approver(ALICE, TEAM, ALICE, frozenset())) is (
            PeopleRefusal.TWO_APPROVERS
        )

    def test_a_pending_approver_does_not_count_towards_the_floor(self):
        team = [ALICE, BOB, CAROL, person("erin")]
        pending = frozenset({(Role.APPROVER, UserId("erin"))})
        assert refused(rules.remove_approver(ALICE, team, BOB, pending)) is (
            PeopleRefusal.TWO_APPROVERS
        )

    def test_ending_while_a_confirmation_waits_is_refused(self):
        pending = frozenset({(Role.APPROVER, DAVE.id)})
        assert refused(rules.remove_approver(ALICE, TEAM, DAVE, pending)) is (
            PeopleRefusal.CONFIRMATION_WAITING
        )

    def test_an_approver_only_person_cannot_lose_their_only_role(self):
        team = [ALICE, BOB, CAROL, ERIN]
        assert refused(rules.remove_approver(ALICE, team, ERIN, frozenset())) is (
            PeopleRefusal.NO_ROLE
        )

    def test_removing_what_nobody_has_changes_nothing(self):
        assert changed(rules.remove_approver(ALICE, TEAM, CAROL, frozenset())).summary is None

    def test_a_confirmed_grant_sets_the_flag(self):
        assert rules.grant_approver(DAVE) == (replace(DAVE, is_approver=True), "")


class TestAdminRole:
    def test_asking_waits_for_a_second_admin(self):
        outcome = asked(rules.ask_admin(ALICE, TEAM, CAROL, frozenset()))
        assert (outcome.person, outcome.role, outcome.on) == (CAROL, Role.ADMIN, True)
        assert outcome.summary == "Alice asked to make Carol an Admin. Another Admin must confirm."

    def test_asking_twice_for_an_admin_or_as_a_non_admin_is_refused(self):
        pending = frozenset({(Role.ADMIN, CAROL.id)})
        assert refused(rules.ask_admin(ALICE, TEAM, CAROL, pending)) is PeopleRefusal.ALREADY_ASKED
        assert refused(rules.ask_admin(ALICE, TEAM, BOB, frozenset())) is (
            PeopleRefusal.ALREADY_AN_ADMIN
        )
        assert refused(rules.ask_admin(CAROL, TEAM, DAVE, frozenset())) is (
            PeopleRefusal.NOT_AN_ADMIN
        )

    def test_ending_someone_elses_happens_at_once_and_keeps_two_admins(self):
        assert refused(rules.remove_admin(ALICE, TEAM, BOB, frozenset())) is (
            PeopleRefusal.TWO_ADMINS
        )
        outcome = changed(rules.remove_admin(ALICE, [*TEAM, HAL], BOB, frozenset()))
        assert outcome.person.roles == frozenset({Role.APPROVER})
        assert outcome.summary == "Alice removed Bob’s Admin role."

    def test_ending_your_own_waits_for_a_second_admin(self):
        outcome = asked(rules.remove_admin(ALICE, [*TEAM, HAL], ALICE, frozenset()))
        assert (outcome.role, outcome.on) == (Role.ADMIN, False)
        assert (
            outcome.summary == "Alice asked to give up the Admin role. Another Admin must confirm."
        )
        assert refused(rules.remove_admin(ALICE, TEAM, ALICE, frozenset())) is (
            PeopleRefusal.TWO_ADMINS
        )

    def test_an_admin_only_person_keeps_their_only_role(self):
        assert refused(rules.remove_admin(ALICE, [*TEAM, HAL], HAL, frozenset())) is (
            PeopleRefusal.NO_ROLE
        )

    def test_a_pending_admin_does_not_count_towards_the_floor(self):
        pending = frozenset({(Role.ADMIN, CAROL.id)})
        assert refused(rules.remove_admin(ALICE, TEAM, BOB, pending)) is PeopleRefusal.TWO_ADMINS

    @pytest.mark.parametrize(
        ("role", "on", "roles", "words"),
        [
            (Role.OPERATOR, True, {Role.OPERATOR}, ""),
            (Role.APPROVER, True, {Role.OPERATOR, Role.APPROVER}, ""),
            (Role.ADMIN, True, {Role.OPERATOR, Role.ADMIN}, ""),
            (Role.ADMIN, False, set[Role](), ""),
        ],
    )
    def test_with_role_gives_or_ends_one_role(
        self, role: Role, on: bool, roles: set[Role], words: str
    ):
        start = DAVE if on else person("fay", admin=True)
        assert (rules.with_role(start, role, on)[0].roles, rules.with_role(start, role, on)[1]) == (
            frozenset(roles),
            words,
        )

    def test_ending_the_operator_role_ends_n8n_access_and_says_so(self):
        holder = replace(DAVE, n8n_access=True)
        changed_person, words = rules.with_role(holder, Role.OPERATOR, False)
        assert changed_person.n8n_access is False
        assert words == " Dave’s n8n access ended, because only Operators can have it."


class TestN8nAccess:
    def test_an_admin_gives_an_operator_n8n_access_and_ends_it(self):
        given = changed(rules.set_n8n_access(ALICE, DAVE, True))
        assert (given.person.n8n_access, given.summary) == (True, "Alice gave Dave n8n access.")
        ended = changed(rules.set_n8n_access(BOB, given.person, False))
        assert (ended.person.n8n_access, ended.summary) == (
            False,
            "Bob removed Dave’s n8n access.",
        )

    def test_only_an_operator_who_is_no_approver_may_hold_it(self):
        for who in (ALICE, BOB):
            assert refused(rules.set_n8n_access(BOB, who, True)) is (
                PeopleRefusal.N8N_OPERATORS_ONLY
            )

    def test_only_an_admin_changes_it(self):
        assert refused(rules.set_n8n_access(CAROL, DAVE, True)) is PeopleRefusal.NOT_AN_ADMIN
        assert refused(rules.set_n8n_access(GONE, DAVE, True)) is PeopleRefusal.NOT_AN_ADMIN

    def test_setting_it_as_it_is_changes_nothing(self):
        assert changed(rules.set_n8n_access(ALICE, DAVE, False)).summary is None

    def test_gaining_the_approver_role_ends_it_and_says_so(self):
        holder = replace(DAVE, n8n_access=True)
        approver, ended = rules.grant_approver(holder)
        assert (approver.is_approver, approver.n8n_access) == (True, False)
        assert ended == " Dave’s n8n access ended, because Approvers can’t have it."

    def test_losing_the_operator_role_ends_it(self):
        holder = replace(CAROL, n8n_access=True, is_approver=True)
        outcome = changed(rules.set_operator(BOB, [ALICE, BOB, holder], holder, False))
        assert outcome.person.n8n_access is False
        assert outcome.summary == (
            "Bob removed Carol’s Operator role. Carol’s n8n access ended, because only "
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
    def test_an_admin_removes_someone_softly(self):
        outcome = changed(rules.remove_person(ALICE, TEAM, DAVE, LATER))
        assert (outcome.person.removed_at, outcome.person.roles) == (LATER, frozenset())
        assert outcome.summary == "Alice removed Dave from the list."

    def test_a_removed_admin_holds_no_role_and_comes_back_without_it(self):
        gone = changed(rules.remove_person(ALICE, [*TEAM, HAL], HAL, LATER)).person
        assert (gone.is_admin, gone.roles, gone.on_list) == (False, frozenset(), False)
        back = rules.add_person(ALICE, [gone], HAL.email, "Hal", True, False, LATER, new_id)
        assert isinstance(back, Added) and back.person.roles == frozenset({Role.OPERATOR})

    def test_at_least_two_people_stay_admins(self):
        assert refused(rules.remove_person(ALICE, [*TEAM, ERIN], BOB, LATER)) is (
            PeopleRefusal.TWO_ADMINS
        )
        assert rules.REFUSAL_MESSAGES[PeopleRefusal.TWO_ADMINS] == (
            "At least two people must stay Admins."
        )
        assert changed(
            rules.remove_person(ALICE, [*TEAM, ERIN, HAL], BOB, LATER)
        ).person.on_list is (False)

    def test_a_removed_admin_does_not_count_towards_the_floor(self):
        gone = replace(person("hal", admin=True), removed_at=NOW)
        assert refused(rules.remove_person(ALICE, [*TEAM, ERIN, gone], BOB, LATER)) is (
            PeopleRefusal.TWO_ADMINS
        )

    def test_removing_someone_lets_go_of_their_sign_in(self):
        bound = replace(DAVE, entra_oid="oid-dave", bound_at=NOW)
        outcome = changed(rules.remove_person(ALICE, [ALICE, BOB, CAROL, bound], bound, LATER))
        assert (outcome.person.entra_oid, outcome.person.bound_at) == (None, None)

    def test_nobody_removes_themselves(self):
        assert refused(rules.remove_person(ALICE, TEAM, ALICE, LATER)) is PeopleRefusal.YOURSELF

    def test_the_two_approver_floor_holds(self):
        assert refused(rules.remove_person(ALICE, [*TEAM, HAL], BOB, LATER)) is (
            PeopleRefusal.TWO_APPROVERS
        )
        assert changed(
            rules.remove_person(ALICE, [*TEAM, ERIN, HAL], BOB, LATER)
        ).person.removed_at == (LATER)

    def test_the_last_operator_stays(self):
        team = [replace(ALICE, is_operator=False), BOB, CAROL]
        assert refused(rules.remove_person(BOB, team, CAROL, LATER)) is PeopleRefusal.LAST_OPERATOR
        assert changed(rules.remove_person(BOB, TEAM, CAROL, LATER)).person.on_list is False

    def test_only_an_admin_removes(self):
        assert refused(rules.remove_person(CAROL, TEAM, DAVE, LATER)) is PeopleRefusal.NOT_AN_ADMIN

    def test_someone_left_with_no_role_leaves_the_list(self):
        dropped = rules.drop_if_roleless(person("erin"), frozenset(), LATER)
        assert dropped is not None
        assert (dropped.person.removed_at, dropped.summary) == (
            LATER,
            "Erin was removed from the list, because Erin has no other role.",
        )
        waiting = frozenset({(Role.ADMIN, UserId("erin"))})
        assert rules.drop_if_roleless(person("erin"), waiting, LATER) is None
        assert rules.drop_if_roleless(CAROL, frozenset(), LATER) is None
        assert rules.drop_if_roleless(GONE, frozenset(), LATER) is None
        assert rules.drop_if_roleless(person("fay", admin=True), frozenset(), LATER) is None


ASKED_CHANGE = {"person_id": "dave", "role": "approver", "on": True, "added_at": NOW.isoformat()}
ASKED = Confirmation(
    id=ConfirmationId("cfm_1"),
    kind=ConfirmationKind.APPROVER,
    about=DAVE.id,
    change=ASKED_CHANGE,
    digest=digest_of(ConfirmationKind.APPROVER, DAVE.id, ALICE.id, NOW, ASKED_CHANGE),
    asked_by=ALICE.id,
    asked_at=NOW,
)
OFF_CHANGE = {"on": False}
OFF_ASKED = Confirmation(
    id=ConfirmationId("cfm_2"),
    kind=ConfirmationKind.APPROVAL_OFF,
    about=None,
    change=OFF_CHANGE,
    digest=digest_of(ConfirmationKind.APPROVAL_OFF, None, BOB.id, NOW, OFF_CHANGE),
    asked_by=BOB.id,
    asked_at=NOW,
)


def decided(outcome: object) -> Confirmation:
    assert isinstance(outcome, Confirmation), outcome
    return outcome


def refused_decision(outcome: object) -> DecideRefusal:
    assert isinstance(outcome, DecideRefused), outcome
    return outcome.reason


class TestDecideConfirmation:
    def test_a_second_admin_confirms_once(self):
        done = decided(
            decide(ASKED, BOB.principal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        )
        assert (done.decided_by, done.decision, done.decided_at) == (
            "bob",
            ConfirmationDecision.CONFIRMED,
            LATER,
        )
        hal = HAL.principal
        again = decide(done, hal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        assert refused_decision(again) is DecideRefusal.ALREADY_DECIDED

    def test_the_asker_never_decides(self):
        mine = decide(ASKED, ALICE.principal, ConfirmationDecision.CONFIRMED, ASKED.digest, LATER)
        assert refused_decision(mine) is DecideRefusal.YOU_ASKED
        not_now = decide(ASKED, ALICE.principal, ConfirmationDecision.NOT_NOW, ASKED.digest, LATER)
        assert refused_decision(not_now) is DecideRefusal.YOU_ASKED

    def test_the_person_it_is_about_may_confirm_when_someone_else_asked(self):
        about_bob = replace(ASKED, about=BOB.id)
        assert why_not(about_bob, BOB.principal, LATER) is None

    def test_only_an_admin_decides_and_an_approver_no_longer_may(self):
        erin = ERIN.principal
        carol = CAROL.principal
        for who in (erin, carol):
            outcome = decide(ASKED, who, ConfirmationDecision.NOT_NOW, ASKED.digest, LATER)
            assert refused_decision(outcome) is DecideRefusal.NOT_AN_ADMIN
        assert (
            DecideRefused(DecideRefusal.NOT_AN_ADMIN).message == "Only an Admin can confirm this."
        )

    def test_a_changed_digest_is_refused(self):
        outcome = decide(
            ASKED, BOB.principal, ConfirmationDecision.CONFIRMED, "sha256:" + "0" * 64, LATER
        )
        assert refused_decision(outcome) is DecideRefusal.DIGEST_CHANGED

    def test_a_removed_or_re_added_person_is_not_given_the_role(self):
        gone = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            about_on_list=False,
        )
        assert refused_decision(gone) is DecideRefusal.PERSON_REMOVED
        again = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            about_added_at=LATER,
        )
        assert refused_decision(again) is DecideRefusal.PERSON_REMOVED
        decided(
            decide(
                ASKED,
                BOB.principal,
                ConfirmationDecision.CONFIRMED,
                ASKED.digest,
                LATER,
                about_added_at=NOW,
            )
        )

    def test_an_asker_who_is_no_longer_an_admin_cannot_have_it_confirmed(self):
        outcome = decide(
            ASKED,
            BOB.principal,
            ConfirmationDecision.CONFIRMED,
            ASKED.digest,
            LATER,
            asker_is_admin=False,
        )
        assert refused_decision(outcome) is DecideRefusal.ASKER_GONE
        assert why_not(ASKED, BOB.principal, LATER, asker_is_admin=False) is (
            DecideRefusal.ASKER_GONE
        )
        assert DecideRefused(DecideRefusal.ASKER_GONE).message == (
            "The person who asked is no longer an Admin. Say not now, and an Admin can ask again."
        )

    def test_not_now_still_closes_a_request_whose_asker_is_gone(self):
        outcome = decided(
            decide(
                ASKED,
                BOB.principal,
                ConfirmationDecision.NOT_NOW,
                ASKED.digest,
                LATER,
                asker_is_admin=False,
            )
        )
        assert outcome.decision is ConfirmationDecision.NOT_NOW

    def test_a_request_to_turn_approval_off_ends_after_24_hours(self):
        just_in_time = NOW + timedelta(hours=23, minutes=59)
        assert why_not(OFF_ASKED, ALICE.principal, just_in_time) is None
        ended = NOW + timedelta(hours=24)
        assert OFF_ASKED.ends_at == ended
        assert why_not(OFF_ASKED, ALICE.principal, ended) is DecideRefusal.ENDED
        outcome = decide(
            OFF_ASKED, ALICE.principal, ConfirmationDecision.CONFIRMED, OFF_ASKED.digest, ended
        )
        assert refused_decision(outcome) is DecideRefusal.ENDED
        assert ASKED.ends_at is None and not ASKED.ended(NOW + timedelta(days=30))

    def test_a_rule_a_decision_breaks_is_named(self):
        broken = DecideRefused(DecideRefusal.BREAKS_A_RULE, PeopleRefusal.TWO_ADMINS)
        assert broken.message == "At least two people must stay Admins."

    def test_a_request_from_before_the_flag_gives_the_role(self):
        old = replace(ASKED, change={"person_id": "dave", "role": "approver"})
        assert (old.role, old.gives) == (Role.APPROVER, True)
        assert (OFF_ASKED.role, replace(ASKED, change={**ASKED_CHANGE, "on": False}).gives) == (
            None,
            False,
        )

    def test_why_not_matches_the_decision(self):
        assert why_not(ASKED, BOB.principal, LATER) is None
        assert why_not(ASKED, ALICE.principal, LATER) is DecideRefusal.YOU_ASKED
        assert why_not(ASKED, CAROL.principal, LATER) is DecideRefusal.NOT_AN_ADMIN

    def test_the_digest_names_this_request_only(self):
        other = digest_of(ConfirmationKind.APPROVER, DAVE.id, ALICE.id, LATER, dict(ASKED.change))
        assert other != ASKED.digest
        assert ASKED.digest.startswith("sha256:")
