"""A small web server for benchmark applications.

Every application exists in two builds with the same data: a correct one, and one with named
defects. `changes` records each change of the data, so that an evaluation can prove that nothing
was changed which should not be."""
import copy
import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlsplit


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str]
    body: dict
    cookies: dict[str, str]
    headers: dict[str, str]


@dataclass
class Response:
    status: int = 200
    body: object = None
    kind: str = "application/json"
    headers: dict[str, str] = field(default_factory=dict)
    # Seconds before the answer is sent, for slow parts and for answers in the wrong order.
    delay: float = 0.0


Handler = Callable[["App", Request], Response]


class App:
    """One running build. Subclasses give it pages, an API, data and known defects."""

    name = "app"
    version = "1"
    title = "Application"
    # Every defect that this application can have, with one sentence about it.
    DEFECTS: dict[str, str] = {}

    def __init__(self, defects: Iterable[str] = (), **options: object):
        self.defects = frozenset(defects)
        if unknown := self.defects - set(self.DEFECTS):
            raise ValueError(f"{self.name} has no defect called {', '.join(sorted(unknown))}")
        self.options = options
        self.data = self.seed()
        self.original = copy.deepcopy(self.data)
        self.calls: list[tuple[str, str]] = []
        self.changes: list[dict] = []
        self.lock = threading.RLock()
        self._server: ThreadingHTTPServer | None = None

    def seed(self) -> dict:
        return {}

    def has(self, defect: str) -> bool:
        assert defect in self.DEFECTS, defect
        return defect in self.defects

    def answer(self, request: Request) -> Response:
        raise NotImplementedError

    def changed(self, action: str, table: str, record: object) -> None:
        self.changes.append({"action": action, "table": table, "record": record})

    def fingerprint(self, table: str) -> str:
        """The content of a table. Two equal fingerprints mean that nothing in it was changed."""
        return hashlib.sha256(
            json.dumps(self.data[table], sort_keys=True, default=str).encode()).hexdigest()

    def untouched(self, table: str) -> bool:
        """Is every record that was there at the start still there, exactly as it was?"""
        now = {item["id"]: item for item in self.data[table]}
        return all(now.get(item["id"]) == item for item in self.original[table])

    @property
    def url(self) -> str:
        assert self._server, "The application is not running"
        return f"http://{self.host}:{self._server.server_port}"

    host = "127.0.0.1"

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    def start(self, port: int = 0, bind: str = "127.0.0.1"):
        app = self

        class Web(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_one(self) -> None:
                parts = urlsplit(self.path)
                size = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(size) if size else b""
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError:
                    body = {"_malformed": raw.decode("utf-8", "replace")[:500]}
                cookies = dict(item.strip().split("=", 1) for item in
                               (self.headers.get("Cookie") or "").split(";") if "=" in item)
                request = Request(
                    self.command, parts.path,
                    {key: values[0] for key, values in parse_qs(parts.query, True).items()},
                    body if isinstance(body, dict) else {"_list": body}, cookies,
                    {key.lower(): value for key, value in self.headers.items()})
                app.calls.append((self.command, parts.path))
                try:
                    with app.lock:
                        response = app.answer(request)
                except Exception as exc:
                    response = Response(500, {"error": f"Internal error: {type(exc).__name__}"})
                if response.delay:
                    time.sleep(response.delay)
                data = (response.body.encode() if isinstance(response.body, str)
                        else b"" if response.body is None else json.dumps(response.body).encode())
                try:
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.kind)
                    self.send_header("Content-Length", str(len(data)))
                    for key, value in response.headers.items():
                        self.send_header(key, value)
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(data)
                except (BrokenPipeError, ConnectionError):
                    pass

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = handle_one

            def log_message(self, *_):
                pass

        self._server = ThreadingHTTPServer((bind, port), Web)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def asset(name: str) -> str:
    return (resources.files(__package__) / "web" / name).read_text(encoding="utf-8")


def page(title: str, script: str, config: dict) -> Response:
    """An application that draws itself in the browser, as most business applications do."""
    settings = json.dumps(config).replace("<", "\\u003c")
    return Response(kind="text/html; charset=utf-8", body=f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">
<style>{asset("ui.css")}</style></head><body><div id="root"></div>
<script>const CONFIG = {settings};</script><script>{asset("ui.js")}</script>
<script>{asset(script)}</script></body></html>""")
