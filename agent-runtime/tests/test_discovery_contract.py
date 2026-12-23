import pytest
from pydantic import ValidationError

from agent_runtime.contract import Answered, PlannerFacts, QuestionAnswer, answer_result_adapter


def test_discovery_absent_from_old_requests_and_answers():
    assert "discovery" not in PlannerFacts().model_dump()
    answer = Answered(answer=QuestionAnswer(text="No changes.", looked_at=[]))
    assert "discovery" not in answer.model_dump()


def test_only_the_plan_crosses_the_discovery_boundary():
    plan = {"kind": "release", "request": "Watch Kubernetes", "subject": "Kubernetes"}
    context = {"plan": plan, "zone": "Asia/Singapore", "field": "outcome"}
    facts = PlannerFacts.model_validate({"discovery": context})
    assert facts.discovery is not None and facts.discovery.plan is not None
    assert facts.discovery.plan.outcome is None and facts.discovery.plan.ask is None
    reply = {
        "status": "answered",
        "answer": {"kind": "question", "text": "So far, just a plan.", "looked_at": []},
        "discovery": {"plan": plan},
    }
    result = answer_result_adapter.validate_python(reply)
    assert isinstance(result, Answered) and result.discovery is not None
    assert result.discovery.plan == facts.discovery.plan
    with pytest.raises(ValidationError):
        answer_result_adapter.validate_python({**reply, "discovery": {"plan": plan, "ready": True}})
    with pytest.raises(ValidationError):
        PlannerFacts.model_validate({"discovery": {**context, "review_id": "unknown"}})
    for invalid in ({"action": "create"}, {"at": "25:11"}, {"ambiguous_time": "13"}):
        with pytest.raises(ValidationError):
            PlannerFacts.model_validate({"discovery": {**context, "plan": {**plan, **invalid}}})
