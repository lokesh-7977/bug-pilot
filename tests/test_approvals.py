from datetime import UTC, datetime, timedelta

import httpx
import pytest
from bugpilot_core.approvals import decide, proposal
from bugpilot_core.config import Settings
from bugpilot_core.database import Approval, Base, Project, Run, Store
from bugpilot_core.github import execute_issue


@pytest.fixture
def case(tmp_path, database_url):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    finding = {"id": "finding-1", "title": "Invalid email accepted", "status": "verified",
               "expected": "Reject invalid email", "actual": "Accepted the synthetic input",
               "source": "Observed input type=email", "evidence": [{"screenshot": "a.png"},
                                                                        {"screenshot": "b.png"}]}
    with store.session.begin() as session:
        session.add(Project(id="project", name="Demo", url="http://localhost:3001"))
        session.add(Run(id="run", project_id="project", request={"objective": "Test"},
                        status="completed", report={"findings": [finding]}))
    settings = Settings(github_token="test-token", github_repositories="acme/demo")
    yield store, settings
    store.engine.dispose()


def test_approval_requires_verified_finding_and_repository_allowlist(case):
    store, settings = case
    with pytest.raises(ValueError, match="allowlist"):
        proposal(store, settings, "run", "finding-1", "attacker/demo")
    with pytest.raises(ValueError, match="verified"):
        proposal(store, settings, "run", "missing", "acme/demo")
    item = proposal(store, settings, "run", "finding-1", "acme/demo")
    assert item.status == "proposed"
    assert item.payload["repository"] == "acme/demo"
    assert item.payload["marker"] in item.payload["body"]
    assert proposal(store, settings, "run", "finding-1", "acme/demo").id == item.id


def test_approval_binds_digest_and_decision_is_one_way(case):
    store, settings = case
    item = proposal(store, settings, "run", "finding-1", "acme/demo")
    with pytest.raises(ValueError, match="changed"):
        decide(store, item.id, "wrong", True)
    assert decide(store, item.id, item.digest, True).status == "approved"
    with pytest.raises(ValueError, match="expired or has already"):
        decide(store, item.id, item.digest, False)


@pytest.mark.asyncio
async def test_issue_requires_explicit_approval_and_is_idempotent(case):
    store, settings = case
    item = proposal(store, settings, "run", "finding-1", "acme/demo")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(201, json={"number": 15,
            "html_url": "https://github.com/acme/demo/issues/15"})

    transport = httpx.MockTransport(handler)
    with pytest.raises(ValueError, match="approved"):
        await execute_issue(store, settings, item.id, transport=transport)
    approve = decide(store, item.id, item.digest, True)
    result = await execute_issue(store, settings, approve.id, transport=transport)
    repeated = await execute_issue(store, settings, approve.id, transport=transport)
    assert result == repeated
    assert result["status"] == "succeeded"
    assert result["number"] == 15
    assert len(calls) == 1
    assert calls[0].method == "POST"


@pytest.mark.asyncio
async def test_ambiguous_issue_creation_reconciles_with_get_only(case):
    store, settings = case
    item = proposal(store, settings, "run", "finding-1", "acme/demo")
    decide(store, item.id, item.digest, True)
    attempts = 0

    def ambiguous(request):
        nonlocal attempts
        attempts += 1
        if request.method == "POST":
            raise httpx.ReadTimeout("write may have reached GitHub")
        return httpx.Response(200, json=[{"number": 15, "html_url": "https://github.com/acme/demo/issues/15",
                                         "body": item.payload["body"]}])

    transport = httpx.MockTransport(ambiguous)
    result = await execute_issue(store, settings, item.id, transport=transport)
    assert result["status"] == "uncertain"
    assert result["error"] == "ReadTimeout"
    reconciled = await execute_issue(store, settings, item.id, transport=transport, reconcile=True)
    assert reconciled["status"] == "succeeded"
    assert reconciled["number"] == 15
    assert attempts == 2


def test_expired_approval_cannot_be_executed(case):
    store, settings = case
    item = proposal(store, settings, "run", "finding-1", "acme/demo")
    with store.session.begin() as session:
        current = session.get(Approval, item.id)
        current.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ValueError, match="expired"):
        decide(store, item.id, item.digest, True)
