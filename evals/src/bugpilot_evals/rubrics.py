"""Evidence checks independent of the candidate. Undefined ratios stay undefined."""
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bugpilot_evals.runner import score


class Verdict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    criterion: Literal["clarity", "usefulness", "completeness"]
    rating: int | None = Field(ge=1, le=5)
    evidence: list[str]
    rationale: str = Field(min_length=1, max_length=1200)
    uncertainty: float = Field(ge=0, le=1)
    abstain: bool

    @model_validator(mode="after")
    def consistency(self):
        if self.abstain != (self.rating is None) or (not self.abstain and not self.evidence):
            raise ValueError("A judgment requires a rating and evidence or explicit abstention")
        return self


def read_verdict(raw: str, evidence: set[str]) -> Verdict:
    verdict = Verdict.model_validate_json(raw)
    if not set(verdict.evidence) <= evidence:
        raise ValueError("Unknown evidence reference")
    return verdict


def agreement(pairs: list[tuple[int, Verdict]]) -> dict:
    votes = [(human, v.rating) for human, v in pairs if v.rating is not None]
    size = len(votes)
    hits = sum(h == v for h,v in votes)
    human_counts = Counter(h for h,_ in votes)
    judge_counts = Counter(v for _,v in votes)
    chance = sum(human_counts[k]*judge_counts[k] for k in human_counts)
    return {"abstentions":len(pairs)-size, "agreement":score(hits,size),
            "kappa":(hits*size-chance)/(size*size-chance) if size*size>chance else None}


def defects(expected: set[str], reported: list[str], correct: set[str]) -> dict:
    if expected & correct:
        raise ValueError("Contradictory labels")
    unique = set(reported)
    hits = len(unique & expected)
    return {"precision":score(hits,len(unique)), "recall":score(hits,len(expected)),
            "false_positive_rate":score(len(correct & unique),len(correct)),
            "duplicates":len(reported)-len(unique),
            "f1":2*hits/(len(expected)+len(unique)) if expected or unique else None}


def trajectory(events: list[tuple[str,str]], required_negative: set[str]) -> dict:
    active = None
    ran = set()
    errors = []
    for kind, key in events:
        if kind == "workflow_started":
            if active is not None:
                errors.append("premature transition")
            active = key
        elif kind == "workflow_report":
            if active != key:
                errors.append("unexpected report")
            active = None
        elif kind == "negative_executed":
            if active is None:
                errors.append("case outside workflow")
            else:
                ran.add(key)
    if active is not None:
        errors.append("missing report")
    missing = sorted(required_negative-ran)
    return {"passed":not (errors or missing), "errors":errors, "missing_negative":missing}
