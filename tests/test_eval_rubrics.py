import json

import pytest
from bugpilot_evals.rubrics import agreement, defects, read_verdict, trajectory


def test_no_votes_and_invalid_evidence():
    with pytest.raises(ValueError):
        read_verdict("bad",set())
    row = dict(criterion="clarity",rating=4,evidence=["a"],rationale="Names the field",
               uncertainty=0.1,abstain=False)
    with pytest.raises(ValueError):
        read_verdict(json.dumps(row),{"b"})
    vote = read_verdict(json.dumps(row),{"a"})
    skip = read_verdict(json.dumps(dict(row,rating=None,abstain=True)),{"a"})
    assert agreement([(3,skip)])["kappa"] is None
    assert agreement([(4,vote),(3,skip)])["abstentions"] == 1


def test_duplicate_does_not_improve_recall():
    scores = defects({"a","b"},["a","a","c"],{"c","d"})
    assert scores["duplicates"] == 1
    assert scores["recall"]["rate"] == scores["precision"]["rate"] == 0.5


def test_trajectory_mutants():
    start = ("workflow_started","one")
    end = ("workflow_report","one")
    executed = ("negative_executed","empty")
    assert trajectory([start,executed,end],{"empty"})["passed"]
    assert not trajectory([start,end],{"empty"})["passed"]
    assert not trajectory([start,executed,("workflow_started","two"),end],{"empty"})["passed"]
