from bugpilot_cli.main import affected
from bugpilot_evals.runner import cases, evaluate, gate, observe, score


def test_missing_evidence_and_bad_ranking_fail():
    assert score(0, 0)["rate"] is None
    assert gate({}) == "failed"
    report = evaluate("all")
    assert report["gate"] == "passed"
    assert report["release"] == "blocked"
    for task in ("retrieval", "assertion", "scope"):
        assert gate({**report["metrics"], task: score(0, 10)}) == "failed"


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
