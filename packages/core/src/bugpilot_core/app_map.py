"""What the application consists of, and which of it is tested.

The map is computed from what was observed in runs, from API specifications and from source code.
Each part says where it is known from. Only names and features that a person chose are stored.
"""
import re
from typing import Any, Literal
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.cases import SPEC, ApiSpec, BrowserSpec, BrowserStep, FormSpec, Target
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import (
    ApiContract,
    Case,
    Event,
    Execution,
    FindingRecord,
    Project,
    Requirement,
    Run,
    SourceSnapshot,
)
from bugpilot_core.environments import relative
from bugpilot_core.finding_store import OPEN, create_case
from bugpilot_core.openapi import base_path, operations

MAX_RUNS = 20
Kind = Literal["page", "form", "endpoint"]
# untested: no approved test. not_run: tests exist but have no result yet.
State = Literal["untested", "not_run", "passing", "failing", "unclear"]


class Place(StrictModel):
    """Where a part is known from."""
    source: Literal["observed", "specification", "code"]
    detail: str
    run_id: str | None = None


class LinkedTest(StrictModel):
    id: str
    title: str
    status: str
    # Of the latest execution. None when it never ran.
    result: str | None


class Item(StrictModel):
    key: str
    kind: Kind
    title: str
    path: str
    method: str = ""
    feature: str
    hidden: bool = False
    places: list[Place]
    tests: list[LinkedTest]
    state: State
    # Automated page checks ran here. They are not a test of what the page does.
    checked: bool = False
    open_findings: int = 0
    fields: list[str] = []


class Share(StrictModel):
    """Counts with their real total. No total means that nothing is known, not that all is well."""
    total: int
    tested: int
    passing: int
    failing: int


class ApplicationMap(StrictModel):
    items: list[Item]
    pages: Share
    forms: Share
    endpoints: Share
    requirements: Share
    # Accepted requirements without an approved test.
    untested_requirements: list[str]
    runs_read: int


def template(path: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}/]+\})", path.rstrip("/") or "/")
    return re.compile("".join("[^/]+" if part.startswith("{") else re.escape(part)
                              for part in parts) + "/?$")


def feature_of(path: str) -> str:
    """The first part of the address, which people can rename."""
    first = next((part for part in path.split("/")
                  if part and part not in {"api", "v1", "v2", "v3"} and part[0] != "{"), "")
    return first.replace("-", " ").replace("_", " ").capitalize() or "Start page"


class _Builder:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.templates: dict[str, list[tuple[re.Pattern[str], str]]] = {}

    def find(self, group: str, path: str) -> str:
        """The address with parameters that this address belongs to, or the address itself."""
        path = path.rstrip("/") or "/"
        if f"{group} {path}" in self.items:
            return path
        return next((known for pattern, known in self.templates.get(group, [])
                     if pattern.match(path)), path)

    def add(self, kind: Kind, group: str, path: str, place: Place, **values) -> dict[str, Any]:
        path = path.rstrip("/") or "/"
        if "{" not in path:
            path = self.find(group, path)
        key = f"{group} {path}"
        item = self.items.setdefault(key, {
            "key": key, "kind": kind, "path": path, "places": [], "title": "", "checked": False,
            "feature": feature_of(path), "method": "" if kind != "endpoint" else group,
        })
        if "{" in path and not any(known == path for _, known in self.templates.get(group, [])):
            self.templates.setdefault(group, []).append((template(path), path))
        if not any(known.source == place.source for known in item["places"]):
            item["places"].append(place)
        for name, value in values.items():
            if value and not item.get(name):
                item[name] = value
        return item


def _collect(session: Session, project: Project) -> tuple[_Builder, int]:
    built = _Builder()
    # Addresses with parameters first, so that /items/3 is recognised as /items/{id}.
    snapshot = session.scalar(select(SourceSnapshot).where(
        SourceSnapshot.project_id == project.id).order_by(SourceSnapshot.created_at.desc()).limit(1))
    latest: dict[str, ApiContract] = {}
    for contract in session.scalars(select(ApiContract).where(
            ApiContract.project_id == project.id).order_by(ApiContract.version)):
        latest[contract.name] = contract
    for contract in latest.values():
        prefix = base_path(contract.document)
        for item in operations(contract.document):
            built.add("endpoint", item["method"], prefix + item["path"], Place(
                source="specification", detail=f"{contract.name}, version {contract.version}"),
                title=item["summary"], feature=item["tag"])
    for route in snapshot.analysis["routes"] if snapshot else []:
        place = Place(source="code", detail=f"{route['file']}:{route['line']}")
        if route["kind"] == "page":
            built.add("page", "page", route["path"], place)
            continue
        methods = [route["method"]]
        if route["method"] == "ANY":
            # The code does not say which methods it accepts. Use those known from elsewhere.
            path = route["path"].rstrip("/") or "/"
            methods = [key.split(" ")[0] for key in built.items
                       if key.split(" ", 1)[1] == path and not key.startswith("page ")] or ["ANY"]
        for method in methods:
            built.add("endpoint", method, route["path"], place)

    runs = list(session.scalars(select(Run).where(
        Run.project_id == project.id).order_by(Run.created_at.desc()).limit(MAX_RUNS * 5)))
    runs = [run for run in runs if run.request.get("kind") is None][:MAX_RUNS]
    events: dict[str, dict] = {}
    for run_id, payload in session.execute(select(Event.run_id, Event.payload).where(
            Event.run_id.in_([run.id for run in runs]), Event.kind == "discovery")
            .order_by(Event.id)):
        events[run_id] = payload
    read = 0
    for run in runs:  # Newest first, so the latest title wins.
        payload = events.get(run.id)
        if not payload:
            continue
        read += 1
        place = Place(source="observed", detail="Seen in a run", run_id=run.id)
        checked = {relative(url).split("?")[0].rstrip("/") or "/"
                   for url in ((run.report or {}).get("audit") or {}).get("pages_audited", [])}
        for page in (payload.get("app_map") or {}).get("pages", []):
            if (page.get("status") or 200) >= 400:
                continue
            path = urlsplit(page["url"]).path or "/"
            built.add("page", "page", path, place, heading=next(iter(page.get("headings") or []), ""),
                      title=page.get("title", ""),
                      checked=(path.rstrip("/") or "/") in checked)
        for form in payload.get("forms", []):
            path = urlsplit(form.get("page_url") or "/").path or "/"
            owner = built.find("page", path)
            number = form.get("page_form_index")
            number = form["index"] if number is None else number
            key = f"form {owner} {number}"
            if key in built.items:
                continue
            built.items[key] = {
                "key": key, "kind": "form", "path": owner, "places": [place], "method": "",
                "title": f"Form “{form['submit_label']}”" if form.get("submit_label")
                else f"Form {number + 1}",
                "feature": feature_of(owner), "form_index": number, "checked": False,
                "fields": [field["label"] for field in form.get("fields", []) if field.get("label")],
            }
    return built, read


def _case_keys(built: _Builder, case: Case) -> set[str]:
    """The parts that a test uses. Looking at one thing on a page is not a test of its forms."""
    spec = SPEC.validate_python(case.spec)
    if isinstance(spec, ApiSpec):
        found = set()
        for request in spec.requests:
            path = re.sub(r"\{\{(\w+)\}\}", "x", request.path).split("?")[0]
            path = built.find(request.method, path)
            found |= {f"{request.method} {path}", f"ANY {built.find('ANY', path)}"}
        return found
    if isinstance(spec, BrowserSpec):
        opened = [spec.start, *(step.value for step in spec.steps if step.action == "open")]
        return {f"page {built.find('page', urlsplit(value).path or '/')}" for value in opened}
    page = built.find("page", urlsplit(spec.path).path or "/")
    if isinstance(spec, FormSpec):
        return {f"page {page}", f"form {page} {spec.form_index}"}
    return {f"page {page}"}


def _state(tests: list[LinkedTest]) -> State:
    active = [test for test in tests if test.status == "approved"]
    results = {test.result for test in active}
    if not active:
        return "untested"
    if "failed" in results:
        return "failing"
    if "passed" in results:
        return "passing"
    return "not_run" if results == {None} else "unclear"


def _share(states: list[State]) -> Share:
    return Share(total=len(states), tested=sum(state != "untested" for state in states),
                 passing=states.count("passing"), failing=states.count("failing"))


def build(session: Session, project: Project) -> ApplicationMap:
    built, read = _collect(session, project)
    latest: dict[str, str] = {}
    for case_id, status in session.execute(
            select(Execution.case_id, Execution.status).join(Case, Case.id == Execution.case_id)
            .where(Case.project_id == project.id).order_by(Execution.created_at)):
        latest[case_id] = status
    linked: dict[str, list[LinkedTest]] = {}
    by_requirement: dict[str, list[LinkedTest]] = {}
    for case in session.scalars(select(Case).where(
            Case.project_id == project.id, Case.status.in_(["approved", "draft"]))
            .order_by(Case.title)):
        test = LinkedTest(id=case.id, title=case.title, status=case.status,
                          result=latest.get(case.id))
        for key in _case_keys(built, case):
            linked.setdefault(key, []).append(test)
        for name in case.requirements:
            by_requirement.setdefault(name, []).append(test)
    findings: dict[str, int] = {}
    for data in session.scalars(select(FindingRecord.data).where(
            FindingRecord.project_id == project.id, FindingRecord.status.in_(OPEN))):
        page = built.find("page", urlsplit(data.get("page_url") or "/").path or "/")
        findings[page] = findings.get(page, 0) + 1

    edits = project.map_edits or {}
    items = []
    for key, raw in built.items.items():
        edit = edits.get(key, {})
        tests = linked.get(key, [])
        items.append(Item(
            key=key, kind=raw["kind"], path=raw["path"], method=raw["method"],
            title=raw["title"] or raw["path"], feature=edit.get("feature") or raw["feature"],
            hidden=bool(edit.get("hidden")), places=raw["places"], tests=tests,
            state=_state(tests), checked=raw["checked"], fields=raw.get("fields", []),
            open_findings=findings.get(raw["path"], 0) if raw["kind"] == "page" else 0,
        ))
    items.sort(key=lambda item: (item.feature.casefold(), item.path,
                                 ["page", "form", "endpoint"].index(item.kind), item.method))
    accepted = list(session.scalars(select(Requirement).where(
        Requirement.project_id == project.id, Requirement.status == "accepted")
        .order_by(Requirement.number)))
    states: list[State] = [_state(by_requirement.get(row.key, [])) for row in accepted]

    def share(kind: Kind) -> Share:
        return _share([item.state for item in items if item.kind == kind and not item.hidden])

    return ApplicationMap(
        items=items, pages=share("page"), forms=share("form"), endpoints=share("endpoint"),
        requirements=_share(states), runs_read=read,
        untested_requirements=[row.key for row, state in zip(accepted, states, strict=True)
                               if state == "untested"],
    )


def propose_page_tests(session: Session, project: Project, actor: str) -> list[Case]:
    """Draft a test for each observed page that has none. The expectation is what was seen, so a
    person has to confirm that it was right."""
    built, _ = _collect(session, project)
    known = {case.origin_ref for case in session.scalars(select(Case).where(
        Case.project_id == project.id, Case.origin == "plan"))}
    made = []
    for item in build(session, project).items:
        raw = built.items[item.key]
        if (item.kind != "page" or item.hidden or item.tests or "{" in item.path
                or item.key[:200] in known
                or not any(place.source == "observed" for place in item.places)):
            continue
        steps = []
        if raw.get("heading"):
            steps.append(BrowserStep(action="expect_visible", target=Target(
                role="heading", name=raw["heading"][:300])))
        elif raw.get("title"):
            steps.append(BrowserStep(action="expect_title", value=raw["title"][:4000]))
        steps.append(BrowserStep(action="expect_no_errors"))
        made.append(create_case(
            session, project.id, actor, BrowserSpec(start=item.path, steps=steps),
            title=f"{item.title} opens"[:200], feature=item.feature[:120], origin="plan",
            origin_ref=item.key[:200], tags=["smoke"], status="draft",
            status_reason="Check that this is what the page should show, then approve",
            note="Proposed from the application map",
        ))
    return made
