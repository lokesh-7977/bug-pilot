"""Portable deterministic case reports."""
import csv
import io
import json
from xml.etree import ElementTree as ET


def render(report: dict, kind: str) -> str:
    rows = report["cases"]
    if kind == "json":
        return json.dumps(report, indent=2)
    if kind == "csv":
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=["id","task","ms","passed"])
        writer.writeheader()
        writer.writerows(rows)
        return stream.getvalue()
    if kind == "junit":
        root = ET.Element("testsuite", name="BugPilot Eval", tests=str(len(rows)),
                          failures=str(sum(not row["passed"] for row in rows)))
        for row in rows:
            test = ET.SubElement(root,"testcase",name=row["id"],classname=row["task"],
                                 time=str(row["ms"]/1000))
            if not row["passed"]:
                ET.SubElement(test,"failure", message="Contract mismatch or timeout")
        return ET.tostring(root, encoding="unicode")
    if kind != "markdown":
        raise ValueError("Invalid report format")
    lines = ["# Evaluation results", "", f"Component gate {report['gate']}", "",
             "| Case | Component | Passed | ms |", "|---|---|---|---|"]
    lines.extend(f"| {r['id']} | {r['task']} | {r['passed']} | {r['ms']:.3f} |" for r in rows)
    return "\n".join(lines)+"\n"
