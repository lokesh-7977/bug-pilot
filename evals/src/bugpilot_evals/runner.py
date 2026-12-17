"""Offline production-component checks. No model or application calls."""

import argparse
import asyncio
import hashlib
import json
import math
from pathlib import Path
from time import perf_counter
from typing import Literal

from bugpilot_core import assertions, navigation, product, retrieval, security, workflows
from bugpilot_core.config import Settings
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).parent
RULES = json.loads((ROOT / "gates.json").read_text())
SPLITS = ("development", "validation", "adversarial", "holdout")


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    app: str
    split: Literal["development", "validation", "holdout", "adversarial"]
    fixture: Literal["v1"]
    task: Literal["retrieval", "route", "assertion", "scope", "memory", "product", "workflow"]
    input: dict | str
    expected: str | bool
    negative: bool
    severity: Literal["critical", "major"]
    oracle: Literal["contract-v1"]
    timeout_ms: int = Field(gt=0)


def cases(dataset: str) -> list[Case]:
    splits = {"smoke": ("development",), "all": SPLITS}.get(dataset, (dataset,))
    result = []
    ids: set[str] = set()
    for split in splits:
        if split not in SPLITS:
            raise ValueError("Unknown dataset")
        for line in (
            (ROOT / "datasets" / split / "v1.jsonl").read_text(encoding="utf8").splitlines()
        ):
            case = Case.model_validate_json(line)
            if case.id in ids or case.split != split:
                raise ValueError("Duplicate case or wrong split")
            ids.add(case.id)
            result.append(case)
    return result


def observe(task: str, data: dict | str) -> str | bool:
    if task == "route":
        assert isinstance(data, str)
        return navigation.route_of(data)
    assert isinstance(data, dict)
    if task == "memory":
        return navigation.place_from(data["first"]).key == navigation.place_from(data["next"]).key
    if task == "product":
        facts = product.derive(product.Known(**data["known"]))
        return "|".join(
            sorted(f"{f.name}:{f.status}" for f in facts if f.kind == data["kind"] and f.sources)
        )
    if task == "workflow":
        try:
            workflows.gate(data["item"], data["rows"], data["findings"])
        except workflows.GateError:
            return False
        return True
    if task == "scope":
        try:
            security.check_url(
                data["url"], Settings.model_construct(trusted_local_mode=True), data["target"]
            )
        except security.PolicyError:
            return False
        return True
    if task == "retrieval":
        index = retrieval.WordIndex([retrieval.Record(**doc) for doc in data["documents"]])
        query = data["query"]
        hits = retrieval.fuse({"exact": index.exact(query, 5), "words": index.search(query, 5)})
        return hits[0][0] if hits else ""
    if task != "assertion":
        raise ValueError("Unknown task")
    baseline = {"statuses": [], "alerts": [], "validity": []}
    yes, no = assertions.judge_submission({**baseline, **data}, baseline)
    return "accepted" if yes else "rejected" if no else "inconclusive"


def score(n: int, total: int) -> dict:
    if not total:
        return {"passed": n, "total": 0, "rate": None, "ci95": None}
    p = n / total
    z = 1.96
    d = 1 + z**2 / total
    center = (p + z**2 / (2 * total)) / d
    half = z * math.sqrt((p * (1 - p) + z**2 / (4 * total)) / total) / d
    return {
        "passed": n,
        "total": total,
        "rate": p,
        "ci95": [max(0, center - half), min(1, center + half)],
    }


def evaluate(dataset: str) -> dict:
    items = cases(dataset)
    digest = hashlib.sha256()
    rows = []
    for case in items:
        digest.update(case.model_dump_json().encode())
        start = perf_counter()
        actual = observe(case.task, case.input)
        ms = (perf_counter() - start) * 1000
        rows.append(
            {
                "id": case.id,
                "task": case.task,
                "ms": ms,
                "passed": actual == case.expected and ms <= case.timeout_ms,
            }
        )
    metrics = {}
    for task in RULES["minimum"]:
        group = [row for row in rows if row["task"] == task]
        metrics[task] = score(sum(row["passed"] for row in group), len(group))
    return {
        "dataset": dataset,
        "digest": digest.hexdigest(),
        "mode": "deterministic",
        "version": RULES["version"],
        "metrics": metrics,
        "cases": rows,
        "gate": gate(metrics),
        "release": "blocked",
        "cost_usd": 0,
    }


def gate(metrics: dict) -> str:
    for task, minimum in RULES["minimum"].items():
        rate = metrics.get(task, {}).get("rate")
        if rate is None or rate < minimum:
            return "failed"
    return "passed"


def checked_report(path: Path) -> dict:
    report = json.loads(path.read_text(encoding="utf8"))
    items = cases(report["dataset"])
    digest = hashlib.sha256("".join(i.model_dump_json() for i in items).encode()).hexdigest()
    if report["digest"] != digest or report["mode"] != "deterministic":
        raise ValueError("Report is not for the installed dataset")
    expected = {case.id: case for case in items}
    passed = {task: 0 for task in RULES["minimum"]}
    for row in report["cases"]:
        case = expected.pop(row["id"])
        if case.task != row["task"] or type(row["passed"]) is not bool:
            raise ValueError("Invalid evidence")
        if not 0 <= row["ms"] < math.inf:
            raise ValueError("Invalid timing")
        passed[case.task] += int(row["passed"] and row["ms"] <= case.timeout_ms)
    if expected:
        raise ValueError("Missing cases")
    metrics = {task: score(n, sum(i.task == task for i in items)) for task, n in passed.items()}
    report.update(metrics=metrics, gate=gate(metrics))
    return report


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="bugpilot eval")
    sub = parser.add_subparsers(dest="action", required=True)
    employee = sub.add_parser("employee")
    employee.add_argument("--directory", type=Path, required=True)
    judgment = sub.add_parser("judge")
    judgment.add_argument("--directory", type=Path, required=True)
    judgment.add_argument("--budget", type=float, required=True)
    calibration = sub.add_parser("calibrate")
    calibration.add_argument("--report", type=Path, required=True)
    calibration.add_argument("--ratings", type=Path, required=True)
    for action in ("validate", "run"):
        command = sub.add_parser(action)
        command.add_argument("--dataset", choices=(*SPLITS, "smoke", "all"), default="smoke")
        if action == "run":
            command.add_argument("--output", type=Path)
            command.add_argument(
                "--mode",
                choices=["deterministic", "live", "replay", "end-to-end"],
                default="deterministic",
            )
            command.add_argument("--budget", type=float, default=0)
            command.add_argument("--recording", type=Path)
            command.add_argument("--limit", type=int, choices=range(1, 11), default=10)
    sub.add_parser("gate").add_argument("--run", type=Path, required=True)
    export = sub.add_parser("export")
    export.add_argument("--run", type=Path, required=True)
    export.add_argument("--format", choices=["json", "csv", "junit", "markdown"], required=True)
    export.add_argument("--output", type=Path, required=True)
    compare = sub.add_parser("compare")
    for name in ("baseline", "candidate"):
        compare.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "employee":
            from bugpilot_evals.employee import employee_trial

            result = asyncio.run(employee_trial(args.directory.resolve()))
            print(json.dumps(result))
            return int(result["status"] != "passed")
        if args.action == "judge":
            from bugpilot_evals.judge import judge

            result = asyncio.run(judge(args.directory, args.budget))
            (args.directory / "judge.json").write_text(
                json.dumps(result, indent=2), encoding="utf8"
            )
            print(result["status"])
            return 0 if result["status"] == "scored" else 2
        if args.action == "calibrate":
            from bugpilot_evals.judge import calibrate

            print(json.dumps(calibrate(args.report, args.ratings)))
            return 0
        if args.action == "validate":
            print(len(cases(args.dataset)))
            return 0
        if args.action == "run":
            if args.mode != "deterministic":
                from bugpilot_evals.trials import browser_trial, live

                if args.dataset not in ("smoke", "development"):
                    raise ValueError("Trials use development fixtures")
                items = cases(args.dataset)
                if args.mode in {"live", "replay"} and args.limit < 10:
                    items = [i for i in items if i.task == "retrieval"][: args.limit]
                digest = hashlib.sha256(
                    "".join(i.model_dump_json() for i in items).encode()
                ).hexdigest()
                if args.mode == "end-to-end":
                    trial = asyncio.run(browser_trial())
                elif args.mode == "live":
                    trial = asyncio.run(live(items, args.budget))
                else:
                    if not args.recording:
                        raise ValueError("Recording required")
                    source = json.loads(args.recording.read_text(encoding="utf8"))
                    if source["mode"] != "live" or source["digest"] != digest:
                        raise ValueError("Incompatible recording")
                    labels = {
                        (i.id, n): i.expected
                        for i in items
                        if i.task == "retrieval"
                        for n in range(3)
                    }
                    votes = {(r["id"], r["trial"]): r["choice"] for r in source["cases"]}
                    if votes.keys() != labels.keys() or len(votes) != len(source["cases"]):
                        raise ValueError("Incomplete recording")
                    trial = {
                        "status": "passed" if votes == labels else "failed",
                        "cost_usd": 0,
                        "accuracy": score(
                            sum(votes[k] == v for k, v in labels.items()), len(labels)
                        ),
                    }
                trial.update(mode=args.mode, dataset=args.dataset, digest=digest, release="blocked")
                if args.output:
                    args.output.write_text(json.dumps(trial, indent=2), encoding="utf8")
                print(json.dumps(trial))
                return {"passed": 0, "failed": 1, "blocked": 2}[trial["status"]]
            report = evaluate(args.dataset)
            if args.output:
                args.output.write_text(json.dumps(report, indent=2), encoding="utf8")
            print(json.dumps(report))
            return int(report["gate"] != "passed")
        if args.action == "export":
            from bugpilot_evals.exports import render

            args.output.write_text(render(checked_report(args.run), args.format), encoding="utf8")
            return 0
        if args.action == "gate":
            status = checked_report(args.run)["gate"]
            print(status)
            return int(status != "passed")
        a, b = [checked_report(path) for path in (args.baseline, args.candidate)]
        if a["digest"] != b["digest"] or a["mode"] != b["mode"]:
            raise ValueError("Incompatible reports")
        delta = {
            key: b["metrics"][key]["rate"] - a["metrics"][key]["rate"] for key in RULES["minimum"]
        }
        print(json.dumps(delta))
        return int(min(delta.values()) < -RULES["max_drop"] or gate(b["metrics"]) != "passed")
    except (OSError, KeyError, ValueError, TypeError):
        print("Cannot evaluate dataset or report")
        return 2
