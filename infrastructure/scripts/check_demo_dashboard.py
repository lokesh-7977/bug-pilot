"""Local-only browser acceptance check. Copying saves a prompt version on Demo.

Signs in with BUGPILOT_EMAIL and BUGPILOT_PASSWORD, or asks for them. Neither is stored or shown."""

import os
import sys
from getpass import getpass

import httpx
from playwright.sync_api import sync_playwright

WEB = os.getenv("BUGPILOT_WEB_URL", "http://127.0.0.1:3000")
API = os.getenv("BUGPILOT_API_URL", "http://127.0.0.1:8000")
stage = "Demo selection"


def check():
    global stage
    email = os.getenv("BUGPILOT_EMAIL") or input("Email address: ")
    password = os.getenv("BUGPILOT_PASSWORD") or getpass("Password: ")
    with httpx.Client(base_url=API, trust_env=False) as api:
        signed_in = api.post("/sign-in", json={"email": email, "password": password})
        api.headers["Authorization"] = "Bearer " + signed_in.raise_for_status().json()["token"]
        (demo,) = [
            p
            for p in api.get("/projects").raise_for_status().json()
            if p["name"] == "Demo" and p["url"].rstrip("/") == "http://localhost:3001"
        ]
        project = demo["id"]
        findings = api.get("/findings", params={"project_id": project}).raise_for_status().json()
        finding = findings[0]
        recorded = next((f for f in findings if api.get(f"/findings/{f['id']}").raise_for_status()
                         .json()["data"].get("video_file")), None)
        jobs = api.get(f"/projects/{project}/v1/evaluations").raise_for_status().json()
        latest = next((job["report"] for job in jobs if job["report"]), None)
        case_id = latest["cases"][0]["id"] if latest else None
    stage = "Chromium"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(
            permissions=["clipboard-read", "clipboard-write"],
            viewport={"width": 1600, "height": 1000},
        )
        context.route(
            "**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(WEB + "/") else route.abort()
            ),
        )
        page = context.new_page()
        page.on(
            "response",
            lambda r: print("HTTP", r.status, r.request.resource_type) if r.status >= 400 else None,
        )
        page.on("pageerror", lambda exc: print("Page error", type(exc).__name__))
        page.set_default_timeout(20000)
        stage = "sign in"
        page.goto(WEB + "/sign-in")
        page.wait_for_load_state("networkidle")
        page.locator('input[name="email"]').fill(email)
        page.locator('input[name="password"]').fill(password)
        stage = "sign in submit"
        page.get_by_role("button", name="Sign in", exact=True).click()
        stage = "sign in redirect"
        page.locator('input[name="password"]').wait_for(state="detached")
        stage = "product"
        page.goto(f"{WEB}/projects/{project}?tab=product")
        search = page.get_by_label("What to look up")
        search.fill("form")
        with page.expect_response(lambda r: "/knowledge/search?" in r.url) as response:
            page.get_by_role("button", name="Search", exact=True).click()
        assert response.value.ok and response.value.json()["results"]
        page.locator("ol li").first.wait_for()
        print("Product search passed", flush=True)
        stage = "screens"
        page.goto(f"{WEB}/projects/{project}?tab=screens")
        page.get_by_role("button", name="Table", exact=True).click()
        page.get_by_role("columnheader", name="Runs that opened it").wait_for()
        page.locator("table tbody tr").first.wait_for()
        stage = "evaluations"
        page.goto(f"{WEB}/projects/{project}?tab=evaluations")
        page.get_by_label("Dataset").wait_for()
        if case_id:
            page.get_by_text("Case results", exact=True).first.click()
            page.get_by_role("cell", name=case_id, exact=True).first.wait_for()
        print("Screens and evaluations passed", flush=True)
        stage = "workflow"
        page.goto(f"{WEB}/runs/{finding['last_run_id']}?view=workflows")
        page.get_by_text("Page quality checks", exact=False).first.wait_for()
        page.get_by_role("columnheader", name="What happened").first.wait_for(state="attached")
        assert page.locator("table tbody tr").count() > 0
        print("Workflow report passed", flush=True)
        stage = "prompt"
        page.goto(f"{WEB}/findings/{finding['id']}#fix")
        prompt = page.locator("#fix textarea")
        prompt.wait_for()
        stage = "clipboard"
        page.locator("#fix").get_by_role("button", name="Copy prompt", exact=True).click()
        page.get_by_text("Copied", exact=True).first.wait_for()
        copied = page.evaluate("navigator.clipboard.readText()")
        assert copied.replace("\r\n", "\n") == prompt.input_value() != ""
        print("Clipboard matches prompt", flush=True)
        stage = "video"
        if recorded:
            page.goto(f"{WEB}/findings/{recorded['id']}")
            page.wait_for_function("document.querySelector('video')?.readyState >= 1")
            assert page.evaluate("document.querySelector('video').videoWidth") > 0
            print("Video of a defect plays", flush=True)
        else:
            print("No finding of Demo has a video yet. Run a test of the whole website first")
        browser.close()


if __name__ == "__main__":
    try:
        check()
    except Exception as exc:
        print(stage, type(exc).__name__, file=sys.stderr)
        sys.exit(1)
