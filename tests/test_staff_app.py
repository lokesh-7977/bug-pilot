"""A whole employee application, once correct and once with planted bugs.

The correct build must give no finding, and the records that were there before must stay as they
were. The other build must give a finding for each planted bug, in a separate workflow each time."""
import pytest
from bugpilot_core.agent import run_agent
from bugpilot_core.browser import BrowserRuntime, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, RunRequest
from bugpilot_core.search import SearchTests, is_search
from bugpilot_evals.apps import Staff

RULES = [{"key": "REQ-1", "version": 1, "title": "Employee search", "text":
          "The search finds employees by name, also by a part of the name, and ignores upper and "
          "lower case. Leading and trailing spaces are ignored. An empty search shows all "
          "employees. When there are no results, a message is shown."}]


async def whole_test(app: Staff, tmp_path) -> tuple[dict, list[tuple[str, dict]]]:
    events: list[tuple[str, dict]] = []
    report = await run_agent(
        "staff", app.url,
        RunRequest(project_id="p", objective="Test everything", whole_site=True,
                   authorize_synthetic_submissions=True, audits=["runtime"],
                   budget=Budget(max_tools=6000, max_seconds=1200, max_pages=30, max_scenarios=200,
                                 max_candidate_findings=50)),
        Settings(trusted_local_mode=True, allowed_origins=app.url, artifact_dir=tmp_path),
        lambda kind, body: events.append((kind, body)), requirements=RULES)
    return report, events


async def test_the_correct_build_is_clean(tmp_path):
    with Staff([]) as app:
        report, events = await whole_test(app, tmp_path)
        assert report["status"] == "completed", (report["error"], report["stop"])
        assert [(item["status"], item["title"]) for item in report["findings"]] == []
        assert all(app.untouched(table) for table in app.data), app.changes
        # New records were really made, also in the dialog that opens inside another dialog.
        created = {item["table"] for item in app.changes if item["action"] == "create"}
        assert created == {"employees", "departments", "locations", "leave"}

    kinds = {(item["kind"], item["name"]) for item in report["workflows"]}
    assert {("search", "Search employees"), ("form", "Create employee"), ("form", "Save location"),
            ("quality", "Page quality checks")} <= kinds, kinds
    # Each workflow was closed with its report before the next one started.
    open_now: list[str] = []
    for kind, body in events:
        if kind == "workflow_started":
            assert not open_now, "Two workflows at once"
            open_now.append(body["workflow"]["id"])
        elif kind == "workflow_report" and body["workflow"]["id"] in open_now:
            open_now.remove(body["workflow"]["id"])
        elif kind in {"case", "finding"}:
            assert open_now
    assert not open_now
    states = {entry["status"] for entry in report["cases"]}
    assert "planned" not in states and "failed" not in states
    for item in report["workflows"]:
        assert item["status"] not in {"waiting", "running"} and item["cleanup"]
        assert len(item["coverage"]) == 12


async def test_planted_bugs_in_forms_are_found(tmp_path):
    planted = ["required-name", "email-format", "salary-limit", "long-text-crash", "not-saved",
               "broken-button", "date-order", "false-success"]
    with Staff(planted) as app:
        report, _ = await whole_test(app, tmp_path)
        assert all(app.untouched(table) for table in app.data), app.changes
    found = {item["title"]: item["status"] for item in report["findings"]}
    text = "\n".join(f"{status}: {title}" for title, status in found.items())
    for words in ("Full name", "Work email", "Monthly salary", "Server error 500", "cannot be found",
                  "the button Calculate totals", "before First day", "nothing could be saved"):
        assert any(words in title for title in found), f"{words} is missing in:\n{text}"


@pytest.mark.parametrize(("defect", "check"), [
    ("search-case", "case"), ("search-trim", "spaces"), ("search-clear", "clear"),
    ("search-race", "race"), ("search-empty-state", "nonsense"), ("search-quote", "apostrophe"),
    ("filter-ignored", "filter_1"), ("sort-wrong", "sort_3"), ("page-overlap", "pages"),
])
async def test_planted_bugs_in_the_search_are_found(tmp_path, defect, check):
    with Staff([defect]) as app:
        settings = Settings(trusted_local_mode=True, allowed_origins=app.url)
        meter = Meter(Budget(max_tools=1000, max_seconds=200))
        async with BrowserRuntime(settings, app.url, meter, tmp_path) as browser:
            browser.whole = True
            await browser.goto(f"{app.url}/employees")
            field = next(field for field, _ in await browser.free_fields()
                         if is_search(field.model_dump()))
            tests = SearchTests(browser, f"{app.url}/employees", [], field, RULES)
            assert await tests.prepare() == ""
            chosen = next(item for item in tests.checks if item.id == check)
            seen, finding, _ = await tests.run(chosen, check)
        assert seen.status == "failed" and finding, seen
        assert finding.status == "verified" and finding.verification["reproduced"]
        assert app.untouched("employees")
