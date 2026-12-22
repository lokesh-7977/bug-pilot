import json

import pytest
from bugpilot_cli.main import affected
from bugpilot_evals.runner import ROOT, cases, evaluate, gate, observe, score

# Its questions are kept out of git, so a fresh copy of the repository does not have them.
needs_holdout = pytest.mark.skipif(
    not (ROOT / "datasets/holdout/v1.jsonl").exists(), reason="The holdout questions are not here")


@needs_holdout
def test_missing_evidence_and_bad_ranking_fail():
    assert score(0, 0)["rate"] is None
    assert gate({}) == "failed"
    report = evaluate("all")
    assert report["gate"] == "passed"
    assert report["release"] == "blocked"
    for task in ("retrieval", "assertion", "scope"):
        assert gate({**report["metrics"], task: score(0, 10)}) == "failed"


@needs_holdout
def test_case_isolation():
    items = cases("all")
    assert len(items) >= 100
    assert len({item.id for item in items}) == len(items)
    assert not {item.app for item in cases("holdout")} & {item.app for item in cases("smoke")}


def test_degraded_evidence_fails_even_if_other_layers_pass():
    report = evaluate("smoke")
    for task in ("retrieval", "assertion"):
        items = [i for i in cases("smoke") if i.task == task]
        correct = 0
        for case in items:
            if task == "retrieval":
                data = {**case.input, "documents":[d for d in case.input["documents"]
                                                    if d["id"] != case.expected]}
                observed = observe(task, data)
            else:
                observed = observe(task, case.input)
                observed = {"accepted":"rejected","rejected":"accepted"}.get(observed, observed)
            correct += observed == case.expected
        assert gate({**report["metrics"], task:score(correct,len(items))}) == "failed"


def test_impact_keeps_unmapped_cases():
    tests = [{"id": "cart", "tags": ["path:shop/*"]}, {"id": "global", "tags": []}]
    assert affected(tests, ["shop/cart.ts"]) == ["cart", "global"]
    assert affected(tests, ["staff/search.ts"]) == ["global"]
    assert not affected(tests, [])


def test_the_search_evaluation_notices_a_bad_search(tmp_path, monkeypatch):
    """With a stand-in for the model, which is loaded only by `bugpilot eval run --dataset rag`."""
    from bugpilot_core import knowledge
    from bugpilot_evals import rag
    from bugpilot_evals.runner import checked_report
    from test_retrieval import Embedder

    monkeypatch.setattr(knowledge, "_embedder", lambda model: Embedder())
    report = evaluate("rag")
    assert {row["id"] for row in report["cases"]} == {key for key, *_ in rag.expected_rows()}
    assert report["metrics"]["isolated"]["rate"] == 1
    assert report["metrics"]["found_without_vectors"]["rate"] >= 0.7
    path = tmp_path / "rag.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert checked_report(path)["metrics"] == report["metrics"]
    path.write_text(json.dumps({**report, "cases": report["cases"][1:]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Missing"):
        checked_report(path)
    # A search that finds nothing is perfect at staying silent, and still fails.
    monkeypatch.setattr(knowledge, "retrieve", lambda *_, **__: knowledge.Retrieved([]))
    blind = evaluate("rag")
    assert blind["metrics"]["refused"]["rate"] == 1 and blind["gate"] == "failed"
