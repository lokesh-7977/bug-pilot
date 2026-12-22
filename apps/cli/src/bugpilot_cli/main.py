"""bugpilot: run tests and read results from a terminal or a CI job.

Exit codes: 0 passed, 1 problems found, 2 the command cannot work as written, 3 no answer, because
the run did not finish or BugPilot could not be reached.
"""
import argparse
import json
import os
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

from bugpilot_cli import github, source
from bugpilot_cli.client import Client, Problem, Unavailable

PASSED, FAILED, MISUSE, NO_ANSWER = 0, 1, 2, 3
CODES = {"passed": PASSED, "failed": FAILED, "incomplete": NO_ANSWER}


def say(text: str = "") -> None:
    """Progress goes to stderr, so that stdout stays clean for other programs."""
    print(text, file=sys.stderr, flush=True)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="bugpilot", description="Test a web app and get an answer that a CI job understands.",
        epilog="Set BUGPILOT_URL and BUGPILOT_TOKEN. Exit codes: 0 passed, 1 problems found, "
               "2 wrong use, 3 no answer.")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("eval", help="evaluate, compare, export or gate benchmark results")

    gate = argparse.ArgumentParser(add_help=False)
    rules = gate.add_argument_group("what counts as a failure")
    rules.add_argument("--fail-on", default="high", metavar="SEVERITY",
                       choices=["critical", "high", "medium", "low", "informational", "none"],
                       help="fail on verified findings of this severity or worse (default: high)")
    rules.add_argument("--max-failed", type=int, default=0, metavar="N",
                       help="failed tests to accept (default: 0)")
    rules.add_argument("--allow-blocked", action="store_true",
                       help="accept tests that gave no answer")
    rules.add_argument("--no-flaky", action="store_true", help="fail on unstable tests")
    files = gate.add_argument_group("reports")
    files.add_argument("--junit", type=Path, metavar="FILE")
    files.add_argument("--json", type=Path, metavar="FILE", dest="json_file")
    files.add_argument("--markdown", type=Path, metavar="FILE")
    files.add_argument("--github", action="store_true",
                       help="in GitHub Actions: add annotations, a summary and a check")
    files.add_argument("--github-comment", action="store_true",
                       help="also keep one comment in the pull request up to date")

    wait = argparse.ArgumentParser(add_help=False)
    wait.add_argument("--no-wait", action="store_true", help="print the run id and stop")
    wait.add_argument("--timeout", type=int, default=1800, metavar="SECONDS",
                      help="stop waiting after this time (default: 1800)")

    commands.add_parser("projects", help="list projects")
    importer = commands.add_parser("import-tests", help="import JSON CaseInput records as drafts")
    importer.add_argument("project")
    importer.add_argument("file", type=Path)
    item = commands.add_parser("test", parents=[wait, gate], help="run saved tests")
    item.add_argument("--changed-since", metavar="REV", help="match path: tags against Git changes")
    item.add_argument("project", help="name, address or id")
    item.add_argument("--suite", help="name or id. Without it, every approved test runs")
    item.add_argument("--test", action="append", default=[], metavar="ID",
                      help="run only this test. Can be repeated")
    item.add_argument("--environment", help="name or id")
    item.add_argument("--allow-writes", action="store_true",
                      help="let tests send made-up data")
    item.add_argument("--allow-destructive", action="store_true",
                      help="let tests delete or pay for things. Never in production")
    item.add_argument("--concurrency", type=int, default=2, choices=[1, 2, 3, 4])
    item.add_argument("--revision", default=os.environ.get("GITHUB_SHA")
                      or os.environ.get("CI_COMMIT_SHA") or "", help="commit that is tested")
    item.add_argument("--branch", default=os.environ.get("GITHUB_HEAD_REF")
                      or os.environ.get("GITHUB_REF_NAME")
                      or os.environ.get("CI_COMMIT_REF_NAME") or "")

    item = commands.add_parser("scan", parents=[wait, gate],
                               help="open the pages and check them, without sending forms")
    item.add_argument("project", help="name, address or id")
    item.add_argument("--goal", default="Check the pages")

    item = commands.add_parser("report", parents=[gate], help="judge a run that has ended")
    item.add_argument("run", help="id of the run")

    item = commands.add_parser("findings", help="list open findings")
    item.add_argument("project", help="name, address or id")
    item.add_argument("--all", action="store_true", help="include closed ones")

    item = commands.add_parser("fix", help="print what is needed to fix a finding, as JSON")
    item.add_argument("finding", help="id of the finding")
    item.add_argument("--prompt", action="store_true", help="print a prompt for a coding agent")

    item = commands.add_parser("verify", parents=[wait, gate],
                               help="repeat the test of a finding after a fix")
    item.add_argument("finding", help="id of the finding")
    item.add_argument("--environment", help="id")
    item.add_argument("--allow-writes", action="store_true")

    item = commands.add_parser("source", help="find pages and endpoints in source code")
    item.add_argument("project", help="name, address or id")
    item.add_argument("folder", type=Path, nargs="?", default=Path("."),
                      help="default: the current one. Only source files are sent, and not stored")

    item = commands.add_parser("coverage", help="show what is tested and what is not")
    item.add_argument("project", help="name, address or id")

    commands.add_parser("mcp", help="serve coding agents over MCP on stdin and stdout")
    return root


def finish(client: Client, run_id: str, args: argparse.Namespace) -> int:
    """Write the reports and turn the verdict into an exit code."""
    verdict = client.get(
        f"/runs/{run_id}/gate", fail_on=args.fail_on, max_failed=args.max_failed,
        allow_blocked=args.allow_blocked, allow_flaky=not args.no_flaky)
    result = {**client.get(f"/runs/{run_id}/export/json"), "gate": verdict}
    markdown = client.get(f"/runs/{run_id}/export/markdown")
    for path, content in (
        (args.json_file, json.dumps(result, indent=2, ensure_ascii=False)),
        (args.markdown, markdown),
        (args.junit, client.get(f"/runs/{run_id}/export/junit") if args.junit else ""),
    ):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    web = client.get("/capabilities").get("web_url") or client.url
    link = f"{web.rstrip('/')}/runs/{run_id}"
    if args.github or args.github_comment:
        for line in github.annotations(verdict):
            print(line)
        text = github.report(markdown, verdict, link)
        for problem in github.publish(text, verdict, link, args.github_comment):
            say(problem)
    tests = result.get("tests")
    if tests:
        say(", ".join(f"{tests.get(name, 0)} {name}" for name in
                      ("passed", "failed", "blocked", "inconclusive", "skipped")))
    say({"passed": "Passed", "failed": "Problems found",
         "incomplete": "No answer"}[verdict["result"]])
    for reason in verdict["reasons"]:
        say(f"  {reason}")
    say(link)
    return CODES[verdict["result"]]


def follow(client: Client, run_id: str, args: argparse.Namespace) -> int:
    if args.no_wait:
        print(run_id)
        return PASSED
    say(f"Run {run_id}")
    last = ""

    def tell(summary: dict) -> None:
        nonlocal last
        if summary["status"] != last:
            last = summary["status"]
            say(last.replace("_", " ").capitalize())
        if last == "paused":
            raise Problem("Someone paused this run. Resume it in the dashboard")

    try:
        client.wait(run_id, args.timeout, tell)
    except TimeoutError:
        say(f"The run did not end within {args.timeout} seconds. It is being stopped")
        client.post(f"/runs/{run_id}/cancel")
        return NO_ANSWER
    except KeyboardInterrupt:
        say("Stopping the run")
        client.post(f"/runs/{run_id}/cancel")
        return NO_ANSWER
    return finish(client, run_id, args)


def affected(tests: list[dict], paths: list[str]) -> list[str]:
    selected = []
    for test in tests:
        patterns = [tag[5:] for tag in test["tags"] if tag.startswith("path:")]
        if paths and (not patterns or any(fnmatchcase(p, g) for p in paths for g in patterns)):
            selected.append(test["id"])
    return selected


def changed_paths(revision: str) -> list[str]:
    try:
        base = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", revision+"^{commit}"],
            stderr=subprocess.DEVNULL).decode().strip()
        raw = subprocess.check_output(
            ["git", "diff", "--no-renames", "--name-only", "-z", base, "--"])
        raw += subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard", "-z"])
        return [os.fsdecode(name) for name in raw.split(b"\0") if name]
    except (OSError, subprocess.CalledProcessError) as exc:
        raise Problem("Run inside a Git checkout with a valid base revision") from exc


def run(args: argparse.Namespace, client: Client) -> int:
    if args.command == "import-tests":
        project = client.project(args.project)["id"]
        try:
            records = json.loads(args.file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise Problem("Cannot read the JSON file") from exc
        if not isinstance(records, list) or not records or not all(
            isinstance(r, dict) and "title" in r and "spec" in r for r in records
        ):
            raise Problem("Expected an array of CaseInput records")
        for record in records:
            result = client.post(f"/projects/{project}/tests", {**record, "status": "draft"})
            print(result["id"], flush=True)
        return PASSED
    if args.command == "projects":
        for item in client.get("/projects"):
            print(f"{item['id']}  {item['name']}  {item['url']}")
        return PASSED
    if args.command == "test":
        project = client.project(args.project)["id"]
        if args.changed_since:
            if args.suite or args.test:
                raise Problem("Choose Git changes, a suite or explicit IDs")
            args.test = affected(client.get(f"/projects/{project}/tests", status="approved"),
                                 changed_paths(args.changed_since))
            if not args.test:
                say("No affected approved tests")
                return NO_ANSWER
            if len(args.test) > 200:
                raise Problem("More than 200 affected tests. Split the selection into suites")
        body = {
            "project_id": project, "case_ids": args.test, "trigger": "api",
            "suite_id": client.suite(project, args.suite)["id"] if args.suite else None,
            "environment_id": client.environment(project, args.environment)["id"]
            if args.environment else None,
            "objective": f"Suite {args.suite}" if args.suite else "Saved tests",
            "allow_writes": args.allow_writes, "allow_destructive": args.allow_destructive,
            "concurrency": args.concurrency, "revision": args.revision, "branch": args.branch,
        }
        return follow(client, client.post("/test-runs", body)["run_id"], args)
    if args.command == "scan":
        body = {"project_id": client.project(args.project)["id"], "objective": args.goal}
        return follow(client, client.post("/runs", body)["id"], args)
    if args.command == "report":
        return finish(client, args.run, args)
    if args.command == "findings":
        for item in client.get("/findings", project_id=client.project(args.project)["id"],
                               open_only=not args.all):
            print(f"{item['id']}  {item['severity']:<13} {item['status']:<12} {item['title']}")
        return PASSED
    if args.command == "source":
        project = client.project(args.project)["id"]
        archive, count = source.pack(args.folder)
        say(f"Sending {count} source files")
        found = client.call(
            "POST", f"/projects/{project}/source", data={"revision": source.revision(args.folder)},
            files={"file": (f"{args.folder.resolve().name or 'source'}.zip", archive)})["analysis"]
        for item in found["routes"]:
            print(f"{item['method'] or 'PAGE':<7} {item['path']}  {item['file']}:{item['line']}")
        say(f"{len(found['routes'])} pages and endpoints in {found['files']} files")
        return PASSED
    if args.command == "coverage":
        known = client.get(f"/projects/{client.project(args.project)['id']}/map")
        for name in ("pages", "forms", "endpoints", "requirements"):
            share = known[name]
            print(f"{name:<13} " + (
                f"{share['tested']} of {share['total']} tested, {share['passing']} passing, "
                f"{share['failing']} failing" if share["total"] else "unknown"))
        return PASSED
    if args.command == "fix":
        found = client.get(f"/findings/{args.finding}/fix-context")
        print(found["prompt"] if args.prompt else json.dumps(found, indent=2, ensure_ascii=False))
        return PASSED
    started = client.post(f"/findings/{args.finding}/verify", {
        "environment_id": args.environment, "allow_writes": args.allow_writes})
    return follow(client, started["run_id"], args)


def main(arguments: list[str] | None = None) -> int:
    argv = sys.argv[1:] if arguments is None else arguments
    if argv[:1] == ["eval"]:
        if argv[1:2] and argv[1] in {"start", "status", "cancel", "history"}:
            remote = argparse.ArgumentParser(prog="bugpilot eval "+argv[1])
            remote.add_argument("project")
            if argv[1] in {"status","cancel"}:
                remote.add_argument("job")
            if argv[1] == "start":
                remote.add_argument("--dataset", default="development",
                                    choices=["development","validation","holdout","adversarial","all","rag"])
            request = remote.parse_args(argv[2:])
            try:
                client = Client()
                project = client.project(request.project)["id"]
                path = f"/projects/{project}/v1/evaluations"
                if argv[1] == "start":
                    result = client.post(path+"?dataset="+request.dataset)
                elif argv[1] == "history":
                    result = client.get(path)
                else:
                    if len(request.job)!=32 or not all(c in "0123456789abcdef" for c in request.job):
                        raise Problem("Invalid evaluation ID")
                    path += "/"+request.job
                    result = client.post(path+"/cancel") if argv[1]=="cancel" else client.get(path)
                print(json.dumps(result))
                return PASSED
            except Problem as exc:
                say(str(exc))
                return NO_ANSWER
        from bugpilot_evals.runner import cli

        return cli(argv[1:])
    args = parser().parse_args(arguments)
    try:
        client = Client()
        if args.command == "mcp":
            from bugpilot_cli.mcp_server import serve

            serve(client)
            return PASSED
        return run(args, client)
    except Unavailable as exc:
        say(str(exc))
        return NO_ANSWER
    except Problem as exc:
        say(str(exc))
        return MISUSE


def entry() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        # Windows consoles default to a code page that cannot show every page title.
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    raise SystemExit(main())


if __name__ == "__main__":
    entry()
