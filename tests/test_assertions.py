import pytest
from bugpilot_core.assertions import explicit_acceptance, judge_submission


@pytest.mark.parametrize(
    "message", ["Not accepted", "Registration unsuccessful", "No account created"]
)
def test_negative_status_is_not_acceptance(message):
    assert not explicit_acceptance(message)


def test_explicit_acceptance():
    assert explicit_acceptance("Account created successfully")
    assert not explicit_acceptance("Request submitted")


@pytest.mark.parametrize(("status", "accepted"), [(201, True), (500, False), (None, False)])
def test_a_submitted_message_needs_an_answer_of_the_server(status, accepted):
    writes = [{"status": status}] if status else []
    after = {"statuses": ["Request submitted"], "alerts": [], "validity": [], "writes": writes,
             "form_open": True}
    assert judge_submission(after, {"statuses": [], "alerts": []})[0] is accepted
