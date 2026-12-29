"""Paired replay checks both sides and only exports closed labels and measurements."""

import json

import pytest
from evals import turn_replay
from evals.providers import Target
from evals.turn_replay import cases, compare, replay

from agent_runtime.contract import Answered, FreeReplyAnswer
from tests.fakes import ScriptedChat


def test_synthetic_replay_runs_both_schemas_and_never_claims_a_final_draft():
    rows = cases("development")
    report = replay(rows)
    assert report["mode"] == "scripted"
    assert report["pairs"] == len(rows)
    assert report["regressions"] == 0
    assert report["disagreements"] == 0
    assert report["requires_human_review"] is True
    dumped = json.dumps(report)
    assert "Outlook" not in dumped
    assert "Friday" not in dumped
    assert not any(case.task in dumped for case in rows)
    entries = {row["id"]: row for row in report["results"]}
    assert entries["weekly"]["candidate"]["route"] == "draft_proxy"
    assert entries["weekly"]["candidate"]["proposal"]["kind"] == "recurring"
    assert entries["weekly"]["baseline"]["calls"] == entries["weekly"]["candidate"]["calls"] == 1
    assert entries["quick"]["candidate"]["calls"] == 0
    assert entries["quick"]["candidate"]["proposal"] is None
    for arm in ("baseline", "candidate"):
        assert entries["weekly-question"][arm]["route"] == "direct"
        assert entries["weekly-question"][arm]["calls"] == 0
        assert entries["weekly-question"][arm]["asks_for_a_task"] is False
        assert entries["standing-question"][arm]["calls"] == 1
        guarded = entries["guarded-write"][arm]
        assert guarded["calls"] == 0 and guarded["proposal"] is None
        assert guarded["answer_kind"] == "setup_card" and not guarded["asks_for_a_task"]
    assert entries["standing-question"]["candidate"]["proposal"]["kind"] == "question"
    assert entries["guard"]["candidate"]["route"] == "refused"
    assert entries["guard"]["candidate"]["calls"] == 0
    assert entries["correction"]["candidate"]["proposal"]["target"] == "schedule"
    assert entries["missing"]["candidate"]["proposal"]["target"] == "booking_system"
    assert entries["side-question"]["candidate"]["proposal"]["kind"] == "question"
    assert report["answer_kind_changes"] == 0
    assert report["candidate_issues"] == 0
    assert report["totals"]["baseline"] == report["totals"]["candidate"]
    assert report["totals"]["candidate"]["calls"] == len(rows) - 4
    assert entries["weekly"]["expected"] == {
        "route": "draft_proxy",
        "kind": "recurring",
        "target": None,
    }
    assert all(row["candidate"]["elapsed_ms"] >= 0 for row in report["results"])


def test_failures_and_retries_count_without_scoring_a_failed_read_as_a_prediction():
    report = replay(cases("faults"))
    entries = {row["id"]: row["candidate"] for row in report["results"]}
    assert entries["timeout"]["route"] == "too_slow"
    assert entries["timeout"]["calls"] == 1
    assert entries["timeout"]["proposal"] is None
    assert entries["unavailable"]["route"] == "unreachable"
    assert entries["unavailable"]["calls"] == 2
    assert entries["unavailable"]["retries"] == 1
    assert entries["unavailable"]["failures"] == ["connection_dropped"] * 2
    assert entries["recovered"]["route"] == "direct"
    assert entries["recovered"]["calls"] == 2
    assert entries["recovered"]["retries"] == 1
    assert entries["bad-proposal"]["calls"] == 1
    assert entries["bad-proposal"]["proposal"]["status"] == "invalid"
    assert entries["no-proposal"]["calls"] == 1
    assert entries["no-proposal"]["proposal"]["status"] == "missing"
    assert report["totals"]["candidate"] == {
        "calls": 7,
        "retries": 2,
        "fixed_fallbacks": 2,
        "routes": {"too_slow": 1, "unreachable": 1, "direct": 3},
        "failures": {"read_timeout": 1, "connection_dropped": 3},
    }
    assert report["regressions"] == 0
    assert report["disagreements"] == 0


def test_holdout_has_its_own_cases_and_runs_on_request():
    items = cases("holdout")
    assert {c.task for c in items}.isdisjoint({c.task for c in cases("development")})
    assert len(items) >= 3
    assert replay(items)["pairs"] == len(items)


def test_a_wrong_handoff_or_prediction_must_show_even_with_a_valid_read():
    case = next(c for c in cases("development") if c.id == "weekly")
    model = ScriptedChat(
        structured=[
            {"skips_the_yes": {"whose": "nobody"}, "schedule": "every Friday"},
            {
                "skips_the_yes": {"whose": "nobody"},
                "asks_about": "abilities",
                "proposal": {"kind": "question", "evidence": "boardroom"},
            },
        ]
    )
    pair = compare(case, lambda _: model)
    assert len(model.calls) == 2
    assert pair["baseline"]["route"] == "draft_proxy"
    assert pair["candidate"]["route"] == "direct"
    assert "wrong_route" in pair["candidate"]["issues"]
    assert "wrong_route" in pair["regressions"]
    assert pair["disagreement"]
    assert "boardroom" not in json.dumps(pair)


def test_a_change_on_the_same_route_is_still_visible():
    case = next(c for c in cases("development") if c.id == "correction")
    core = {"skips_the_yes": {"whose": "nobody"}}
    model = ScriptedChat(structured=[core | case.script, core | {"asks_about": "abilities"}])
    report = replay([case], lambda _: model)
    assert report["route_changes"] == 0
    assert report["answer_kind_changes"] == 1
    assert report["disagreements"] == 1
    assert report["model"] != "scripted"


def test_a_lost_restriction_and_approval_requirement_are_reported_without_details():
    guarded = next(c for c in cases("development") if c.id == "guarded-write")
    case = guarded.model_copy(update={"keep": ("Private direction",), "ask_before_writes": False})
    report = replay([case])
    assert report["candidate_issues"] == report["baseline_issues"] == 1
    assert set(report["results"][0]["candidate"]["issues"]) == {"approval", "lost_constraint"}
    assert "Private direction" not in json.dumps(report)


def test_an_empty_comparison_cannot_pass():
    with pytest.raises(ValueError):
        replay([])


def test_context_turns_preserve_the_plan_without_a_model_or_a_draft():
    rows = cases("context")
    report = replay(rows)
    assert {
        "report-question",
        "replace-day",
        "replace-time",
        "stale-time",
        "guarded-time",
        "manual-rules",
        "manual-trigger",
    } <= {case.id for case in rows}
    for pair in report["results"]:
        for arm in ("baseline", "candidate"):
            read = pair[arm]
            assert not read["issues"], (pair["id"], arm, read)
            assert read["route"] == "direct"
            assert read["calls"] == 0
            assert read["asks_for_a_task"] is False
    dumped = json.dumps(report)
    assert not any(c.task in dumped for c in rows)
    assert not any(word in dumped for word in ["Weekly review", "KAN", "Monday", "Teams"])


@pytest.mark.parametrize("contains", [[], [""], ["  "]])
def test_a_plan_reply_must_have_something_to_check(contains):
    with pytest.raises(ValueError):
        turn_replay.PlanReply.model_validate({"kind": "reply", "contains": contains})


def test_an_identical_direct_reply_on_both_sides_cannot_mask_a_missed_change(monkeypatch, capsys):
    wrong = Answered(answer=FreeReplyAnswer(text="No problem.", context="plan", form="answer"))
    monkeypatch.setattr(turn_replay, "answer_task", lambda *args, **kwargs: wrong)
    assert turn_replay.main(["--split", "context"], env={}) == 1
    dumped = capsys.readouterr().out
    assert "No problem." not in dumped
    report = json.loads(dumped)
    assert report["regressions"] == report["route_changes"] == 0
    assert report["candidate_issues"] == report["baseline_issues"] == report["pairs"]
    by_id = {row["id"]: row["candidate"]["issues"] for row in report["results"]}
    assert "expected_card" in by_id["replace-day"]
    assert "reply_content" in by_id["manual-rules"]


def test_a_schedule_edit_checks_the_whole_new_request_and_every_part_of_the_card(monkeypatch):
    guarded = next(c for c in cases("context") if c.id == "guarded-time")
    real_answer = turn_replay.answer_task

    def corrupt(*args, **kwargs):
        result = real_answer(*args, **kwargs)
        assert isinstance(result, Answered) and result.answer.kind == "setup_card"
        card = result.answer
        card.rows[0].state = "missing"
        card.rows[-1].text = "Another project"
        card.constraints = []
        card.ask_before_writes = False
        result.request = "Private request"
        result.changed = ["schedule", "destination"]
        result.asks_for_a_task = True
        return result

    monkeypatch.setattr(turn_replay, "answer_task", corrupt)
    pair = compare(guarded)
    for arm in ("baseline", "candidate"):
        assert set(pair[arm]["issues"]) == {
            "schedule",
            "other_fields",
            "constraints",
            "approval",
            "request",
            "changed_fields",
            "unexpected_task",
        }
    assert "Private request" not in json.dumps(pair)


def test_a_useful_side_answer_cannot_reset_or_replace_the_plan(monkeypatch):
    question = next(c for c in cases("context") if c.id == "report-question")
    wrong = Answered(
        answer=FreeReplyAnswer(text="It only reads tickets.", context="reset", form="answer"),
        request="Private request",
        changed=["schedule"],
    )
    monkeypatch.setattr(turn_replay, "answer_task", lambda *args, **kwargs: wrong)
    assert "plan_changed" in compare(question)["candidate"]["issues"]


def test_explicit_gateway_pair_uses_only_the_chosen_model_and_hides_the_inputs(monkeypatch, capsys):
    case = next(c for c in cases("development") if c.id == "weekly")
    monkeypatch.setattr(turn_replay, "cases", lambda _: [case])
    reply = {"skips_the_yes": {"whose": "nobody"}, **case.script}
    model = ScriptedChat(structured=[reply, reply])

    def build(target: Target, **kwargs):
        assert target.label == "gateway:synthetic"
        assert kwargs["max_retries"] == 0
        assert kwargs["timeout"] == 12
        return model

    monkeypatch.setattr(Target, "build", build)
    config = {
        "AGENT_MODEL_BASE_URL": "https://example.invalid",
        "AGENT_MODEL_API_KEY": "-".join(("offline", "fiction")),
    }
    env = {**config, "PLANNER_READ_TIMEOUT_SECONDS": "12"}
    assert turn_replay.main(["--gateway-model", "synthetic"], env=env) == 0
    captured = capsys.readouterr()
    reported = json.loads(captured.out)
    assert reported["model"] == "gateway:synthetic"
    assert reported["mode"] == "model"
    assert reported["read_timeout_seconds"] == 12
    assert len(model.calls) == 2
    assert model.calls[0][1] == model.calls[1][1]
    assert model.calls[0][0] != model.calls[1][0]
    for value in [*config.values(), "boardroom", "Friday"]:
        assert value not in captured.out + captured.err


@pytest.mark.parametrize("timeout", ["0", "nan", "26", "soon"])
def test_bad_read_limits_stop_the_comparison(timeout: str):
    with pytest.raises(SystemExit) as exit_info:
        turn_replay.main([], env={"PLANNER_READ_TIMEOUT_SECONDS": timeout})
    assert exit_info.value.code == 2


@pytest.mark.parametrize("flags", [[], ["--split", "faults"]])
def test_the_gateway_does_not_silently_switch_to_scripted_or_another_provider(flags):
    with pytest.raises(SystemExit) as exit_info:
        turn_replay.main(["--gateway-model", "synthetic", *flags], env={})
    assert exit_info.value.code == 2
