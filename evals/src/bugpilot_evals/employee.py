"""Signed-in acceptance trial using real browser navigation and search verification."""

import json
from pathlib import Path

from bugpilot_core.browser import BrowserRuntime, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget
from bugpilot_core.navigation import NavigationMemory, Scope
from bugpilot_core.product import Known, derive
from bugpilot_core.search import SearchTests, is_search

from bugpilot_evals.apps import Staff

RULE = {
    "key": "REQ-1",
    "title": "Employee search",
    "version": 1,
    "status": "accepted",
    "feature": "Employees",
    "source": "Staff specification",
    "line": 1,
    "text": "The search finds employees by name, including a part of the name. "
    "It ignores upper and lower case. When there are no results, a message is shown.",
}


async def employee_trial(directory: Path) -> dict:
    directory.mkdir(exist_ok=True, parents=True)
    with Staff(["search-case"], login=True) as app:
        settings = Settings.model_construct(trusted_local_mode=True, allowed_origins=app.url)
        scope = Scope(role="HR", version="1", environment="benchmark")
        meter = Meter(Budget(max_tools=1000, max_seconds=300))
        async with BrowserRuntime(settings, app.url, meter, directory) as browser:
            browser.whole = True
            browser.memory = NavigationMemory(scope)
            await browser.goto(app.url)
            page = browser.page
            assert page and browser.context
            user = next(key for key, data in app.USERS.items() if data[1] == "HR")
            await page.locator("[name=user]").fill(user)
            await page.locator("[name=password]").fill(app.USERS[user][2])
            await page.get_by_role("button", name="Sign in").click()
            await page.wait_for_url(app.url + "/dashboard")
            await page.get_by_role("heading", name="Dashboard").wait_for()
            browser.storage_state = await browser.context.storage_state()
            assert (await browser.context.request.get(app.url + "/api/salaries")).status == 200
            source = await browser.look()
            target = app.url + "/employees"
            await page.get_by_role("link", name="Employees", exact=True).click()
            await page.get_by_role("heading", name="Employees", exact=True).wait_for()
            employees = await browser.look()
            browser.memory.took(
                source.key,
                "open_link",
                employees.key,
                expected=target,
                role="link",
                name="Employees",
            )
            departments = app.url + "/departments"
            await page.get_by_role("link", name="Departments", exact=True).click()
            await page.get_by_role("heading", name="Departments", exact=True).wait_for()
            department = await browser.look()
            browser.memory.took(
                employees.key,
                "open_link",
                department.key,
                expected=departments,
                role="link",
                name="Departments",
            )
            await browser.goto(target)
            field = next(f for f, _ in await browser.free_fields() if is_search(f.model_dump()))
            checks = SearchTests(browser, target, [], field, [RULE])
            reason = await checks.prepare()
            if reason:
                raise ValueError(reason)
            observed = {}
            verified = []
            for key in ("exact", "partial", "nonsense", "case"):
                check = next(c for c in checks.checks if c.id == key)
                result, finding, _ = await checks.run(check, "staff-" + key)
                observed[key] = result.status
                if finding and finding.status == "verified" and finding.verification["reproduced"]:
                    verified.append(key)
                    (directory / "verified.json").write_text(
                        finding.model_dump_json(), encoding="utf8"
                    )
            saved = browser.memory.changes()
            (directory / "navigation.json").write_text(json.dumps(saved), encoding="utf8")
            state = browser.storage_state
        saved = json.loads((directory / "navigation.json").read_text(encoding="utf8"))
        async with BrowserRuntime(
            settings, app.url, meter, directory, storage_state=state
        ) as browser:
            browser.memory = NavigationMemory.load(scope, saved["places"], saved["moves"])
            await browser.goto(app.url + "/dashboard")
            way = await browser.travel(target)
            onward = await browser.travel(departments)
            app.version = "2"
            changed = scope.model_copy(update={"version": "2"})
            browser.memory = NavigationMemory.load(changed, saved["places"], saved["moves"])
            stale = browser.memory.places[employees.key].status == "stale"
            await browser.goto(app.url + "/dashboard")
            assert browser.page
            await browser.page.get_by_role("link", name="Staff directory").wait_for()
            await browser.travel(target)
            updated = await browser.look()
            revalidated = updated.version == "2" and updated.route == "/employees"
        async with BrowserRuntime(settings, app.url, meter, directory) as visitor:
            await visitor.goto(app.url)
            assert visitor.page and visitor.context
            assert (await visitor.context.request.get(app.url + "/api/salaries")).status == 401
            other = next(key for key, data in app.USERS.items() if data[1] != "HR")
            await visitor.page.locator("[name=user]").fill(other)
            await visitor.page.locator("[name=password]").fill(app.USERS[other][2])
            await visitor.page.get_by_role("button", name="Sign in").click()
            await visitor.page.wait_for_url(app.url + "/dashboard")
            isolated = (await visitor.context.request.get(app.url + "/api/salaries")).status == 403
        facts = derive(
            Known(
                requirements=[RULE],
                screens=[
                    {"route": p["route"], "role": scope.role, "tested": True}
                    for p in saved["places"]
                ],
            )
        )
        (directory / "facts.json").write_text(
            json.dumps([f.model_dump() for f in facts]), encoding="utf8"
        )
        passed = (
            observed
            == {"exact": "passed", "partial": "passed", "nonsense": "passed", "case": "failed"}
            and verified == ["case"]
            and way["steps"] == ["Employees"]
            and stale
            and revalidated
            and onward["steps"] == ["Departments"]
            and isolated
            and {"feature", "role", "rule"} <= {f.kind for f in facts}
            and app.data == app.original
        )
        return {
            "status": "passed" if passed else "failed",
            "checks": observed,
            "verified": verified,
            "steps": way["steps"],
            "stale": stale,
            "revalidated": revalidated,
            "facts": len(facts),
            "onward": onward["steps"],
            "role_isolation": isolated,
            "unchanged": app.data == app.original,
        }
