"""Navigation memory: what a place is, which ways may be repeated, and what becomes of old ones."""
import pytest
from bugpilot_api import main
from bugpilot_core import navigation_store
from bugpilot_core.agent import run_agent
from bugpilot_core.browser import BrowserRuntime, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, RunRequest
from bugpilot_core.database import Base, Project, Run, Store, WorkflowRecord
from bugpilot_core.navigation import START, NavigationMemory, Scope, place_from, route_of
from bugpilot_core.workflow_store import record
from bugpilot_evals.apps import Staff
from conftest import add_operator
from fastapi.testclient import TestClient

SITE = "http://shop.test"


def shown(path: str, **more) -> dict:
    return {"url": SITE + path, "title": "Shop", "controls": [["link", "Orders"], ["button", "New"]],
            **more}


def memory(*paths: str) -> tuple[NavigationMemory, dict[str, str]]:
    made = NavigationMemory()
    return made, {path: made.visit(place_from(shown(path)))[0].key for path in paths}


def test_a_place_is_more_than_its_address():
    plain = place_from(shown("/orders/17"))
    assert plain.route == "/orders/:id" == route_of(f"{SITE}/orders/a1b2c3d4e5f6a7b8?x=1")
    assert plain.key == place_from(shown("/orders/18?sort=name")).key
    others = [place_from(shown("/orders/17", dialogs=["Edit order"])),
              place_from(shown("/orders/17", tabs=["History"])),
              place_from(shown("/orders/17", step="2 Address")),
              place_from(shown("/orders/17?tab=log"))]
    assert len({plain.key, *(item.key for item in others)}) == 5


def test_counters_and_records_do_not_make_a_page_look_changed():
    known, _ = memory("/inbox")
    same = place_from(shown("/inbox", controls=[["link", "Orders"], ["button", "New"]]))
    assert known.visit(same)[1] is False
    known.visit(place_from(shown("/inbox", controls=[["link", "Inbox (3)"]])))
    assert known.visit(place_from(shown("/inbox", controls=[["link", "Inbox (4)"]])))[1] is False
    assert known.visit(place_from(shown("/inbox", controls=[["link", "Settings"]])))[1] is True


def test_only_ways_that_worked_and_change_nothing_are_used():
    known, at = memory("/", "/orders", "/orders/new")
    known.offer(at["/"], "open_link", expected=f"{SITE}/orders", name="Orders")
    assert known.path(at["/orders"], at["/"]) is None
    assert [move.name for move in known.path(at["/orders"], at["/"], untried=True) or []] == ["Orders"]
    known.took(at["/"], "open_link", at["/orders"], expected=f"{SITE}/orders", name="Orders")
    known.took(at["/orders"], "open_control", at["/orders/new"], role="button", name="Quick order",
               effect="write")
    assert len(known.path(at["/orders"], at["/"]) or []) == 1
    assert known.path(at["/orders/new"], at["/"]) is None
    known.took(at["/orders"], "open_link", at["/orders/new"], expected=f"{SITE}/orders/new", name="New")
    assert [move.name for move in known.path(at["/orders/new"], at["/"]) or []] == ["Orders", "New"]
    # A way that failed is not used again, and its expected goal was never called reached.
    failed = known.took(at["/orders"], "open_link", None, expected=f"{SITE}/orders/new",
                        reason="It led to /login")
    assert failed.status == "failed" and known.path(at["/orders/new"], at["/"]) is None


def test_a_reliable_way_is_preferred():
    known, at = memory("/", "/a", "/goal")
    for source, target, name in (("/", "/goal", "Shaky"), ("/", "/a", "One"), ("/a", "/goal", "Two")):
        known.took(at[source], "open_control", at[target], role="button", name=name)
    for _ in range(3):
        known.took(at["/"], "open_control", None, role="button", name="Shaky")
    known.took(at["/"], "open_control", at["/goal"], role="button", name="Shaky")
    assert [move.name for move in known.path(at["/goal"], at["/"]) or []] == ["One", "Two"]


def test_old_knowledge_is_stale_until_it_is_checked_again():
    known, at = memory("/", "/orders")
    known.took(at["/"], "open_control", at["/orders"], role="button", name="New")
    stored = known.changes()
    later = NavigationMemory.load(Scope(version="v2"), stored["places"], stored["moves"])
    assert {place.status for place in later.places.values()} == {"stale"}
    assert later.path(at["/orders"], at["/"]) is None
    same = NavigationMemory.load(Scope(), stored["places"], stored["moves"])
    assert same.path(at["/orders"], at["/"])
    # The button disappears from the page, so the way over it does too.
    same.visit(place_from(shown("/", controls=[["link", "Orders"]])))
    assert same.path(at["/orders"], at["/"]) is None
    assert {move.reason for move in same.moves.values()} == {"The control is no longer on the page"}


def test_pages_that_nobody_opened_come_first():
    known, at = memory("/", "/orders")
    known.offer(at["/"], "open_link", expected=f"{SITE}/reports")
    known.offer(at["/"], "open_link", expected="http://elsewhere.test/", status="excluded")
    stored = known.changes()
    later = NavigationMemory.load(Scope(), stored["places"], stored["moves"])
    assert later.unfinished()[0] == f"{SITE}/reports"
    assert later.visited_before(f"{SITE}/orders") and not later.visited_before(f"{SITE}/reports")
    assert all("elsewhere" not in url for url in later.unfinished())


# In a real browser

@pytest.fixture
def runtime(tmp_path):
    def make(url: str) -> BrowserRuntime:
        return BrowserRuntime(Settings(trusted_local_mode=True, allowed_origins=url), url,
                              Meter(Budget(max_tools=3000, max_seconds=240, max_pages=30)), tmp_path)
    return make


async def explore(browser: BrowserRuntime) -> None:
    browser.whole = True
    await browser.discover(30, plain_buttons=True, whole=True)
    while browser.looking:
        await browser.discover(30, plain_buttons=True, whole=True, resume=browser.looking)


async def test_a_second_run_walks_the_ways_of_the_first(runtime):
    with Staff([]) as app:
        async with runtime(app.url) as browser:
            await explore(browser)
            labels = {browser.memory.label(key) for key in browser.memory.places}
            assert "/departments › Locations › New location" in labels
            assert (await browser.travel(f"{app.url}/leave/new"))["by"] in {"steps", "address"}
            stored = browser.memory.changes()
        async with runtime(app.url) as browser:
            browser.memory = NavigationMemory.load(Scope(), stored["places"], stored["moves"])
            await browser.goto(f"{app.url}/dashboard")
            way = await browser.travel(f"{app.url}/leave/new")
            assert way["steps"] == ["Leave requests", "New request"]
            # Now somebody removes the page from the menu. The address still works.
            await browser.goto(f"{app.url}/dashboard")
            assert browser.page
            await browser.page.evaluate(
                "document.querySelectorAll('a[href$=\"/leave\"]').forEach(link => link.remove())")
            way = await browser.travel(f"{app.url}/leave/new")
            assert way["by"] == "address" and browser.page.url.endswith("/leave/new")
            assert "failed" in {move.status for move in browser.memory.moves.values()}
        assert all(app.untouched(table) for table in app.data)


async def test_a_run_reports_every_step(tmp_path):
    events = []
    with Staff([]) as app:
        await run_agent("nav", app.url, RunRequest(
            project_id="p", objective="Look around", whole_site=True, audits=["runtime"],
            authorize_synthetic_submissions=True, exclude_paths=["/employees", "/leave"],
            budget=Budget(max_tools=2000, max_seconds=180, max_pages=6, max_scenarios=8)),
            Settings(trusted_local_mode=True, allowed_origins=app.url, artifact_dir=tmp_path),
            lambda kind, body: events.append((kind, body)))
    navigation = [body for kind, body in events if kind == "navigation"]
    assert any(step["name"] == "Add department" and step["result"] == "reached"
               for body in navigation for step in body["trail"])
    assert any(body.get("travel") and body["travel"]["by"] != "nothing" for body in navigation)
    excluded = [move for body in navigation for move in body["moves"] if move["status"] == "excluded"]
    assert any(move["expected"].endswith("/employees") for move in excluded)


# Storage and API

def test_memory_is_stored_per_role_and_can_be_forgotten(database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        trusted_local_mode=True, allowed_origins=SITE))
    with store.session.begin() as session:
        session.add(Project(id="p", name="Shop", url=SITE))
        session.flush()
        session.add(Run(id="r", project_id="p", request={}))
    known = navigation_store.load(store, "p", signed_in=False)
    home = known.visit(place_from(shown("/")))[0].key
    orders = known.visit(place_from(shown("/orders")))[0].key
    known.took(START, "open_address", home, expected=SITE)
    known.took(home, "open_link", orders, expected=f"{SITE}/orders", name="Orders")
    known.offer(orders, "open_control", role="button", name="Delete all", status="excluded",
                reason="potentially destructive name")
    record(store, "r", "navigation", {**known.changes(), "workflow": "w1"})
    with store.session.begin() as session:
        session.add(WorkflowRecord(run_id="r", project_id="p", key="w1", position=1, kind="form",
                                   name="Create order", page_url=f"{SITE}/orders", status="completed",
                                   data={}))
    assert navigation_store.load(store, "p", signed_in=False).path(orders, home)
    assert not navigation_store.load(store, "p", signed_in=True).places
    with TestClient(main.app) as client:
        client.headers["Authorization"] = "Bearer " + "x" * 32
        seen = client.get("/projects/p/navigation").json()
        assert {item["route"]: item["tested"] for item in seen["places"]} == {
            "/": False, "/orders": True}
        assert seen["counts"]["moves_excluded"] == 1 and seen["counts"]["tested"] == 1
        steps = client.get("/projects/p/navigation/history").json()
        assert [(step["source"], step["target"], step["workflow"]) for step in steps] == [
            ("/", "/orders", "w1"), ("Start", "/", "w1")]
        assert client.delete("/projects/p/navigation").json() == {"entries": 5}
        assert client.get("/projects/p/navigation").json()["places"] == []
        assert len(client.get("/projects/p/navigation/history").json()) == 2
    store.engine.dispose()
