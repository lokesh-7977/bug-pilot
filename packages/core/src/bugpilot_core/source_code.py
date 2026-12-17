"""Find pages and API endpoints in source code. Only names and places are kept, never the code.

Python is parsed. For JavaScript and TypeScript the known patterns of common frameworks are matched,
so unusual code can be missed. What is found describes the implementation, not what is correct.
"""
import ast
import io
import json
import re
import tomllib
import warnings
import zipfile
from collections import Counter
from pathlib import PurePosixPath

MAX_ARCHIVE = 50_000_000
MAX_UNPACKED = 200_000_000
MAX_FILES = 30_000
MAX_FILE = 1_000_000
MAX_ROUTES = 2_000
SKIPPED = {
    "node_modules", ".git", ".venv", "venv", "dist", "build", ".next", ".output", "vendor",
    "__pycache__", "coverage", "target", ".turbo", "site-packages", ".svelte-kit",
}
SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte")
LANGUAGES = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".vue": "Vue",
    ".svelte": "Svelte", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rb": "Ruby",
    ".php": "PHP", ".cs": "C#", ".rs": "Rust",
}
FRAMEWORKS = {
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "starlette": "Starlette",
    "next": "Next.js", "react": "React", "react-router": "React Router",
    "react-router-dom": "React Router", "@tanstack/react-router": "TanStack Router",
    "@tanstack/react-start": "TanStack Start", "vue": "Vue", "vue-router": "Vue Router",
    "nuxt": "Nuxt", "svelte": "Svelte", "@sveltejs/kit": "SvelteKit", "express": "Express",
    "fastify": "Fastify", "hono": "Hono", "koa": "Koa", "@nestjs/core": "NestJS",
    "@angular/core": "Angular",
}
METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
IS_TEST = re.compile(r"(^|/)(tests?|__tests__|e2e|spec)(/|$)|(\.|_)(test|spec)\.\w+$|(^|/)test_[^/]+$")

# Receivers that are really HTTP clients or collections, such as axios.get or cache.get.
EXPRESS = re.compile(
    r"\b(?:app|router|server|api|routes?|fastify|\w+Router)\.(get|post|put|patch|delete)\(\s*"
    r"(['\"`])(/[^'\"`$]*)\2")
NEST_CLASS = re.compile(r"@Controller\(\s*(?:(['\"`])([^'\"`]*)\1)?\s*\)")
NEST_METHOD = re.compile(r"@(Get|Post|Put|Patch|Delete)\(\s*(?:(['\"`])([^'\"`]*)\2)?\s*\)")
TANSTACK = re.compile(r"createFileRoute\(\s*(['\"`])([^'\"`]+)\1")
REACT_ROUTE = re.compile(r"<Route\b[^>]*?\bpath=\{?(['\"`])([^'\"`]+)\1", re.S)
ROUTE_OBJECT = re.compile(r"\bpath\s*:\s*(['\"`])(/[^'\"`]*)\1")
EXPORTED = re.compile(r"export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE)\b")


class SourceError(ValueError):
    pass


def normalise(path: str) -> str:
    """One spelling for parameters: /items/:id, /items/$id, /items/[id], /items/<int:id>."""
    parts = []
    for part in path.split("?")[0].split("/"):
        if not part or (part.startswith("(") and part.endswith(")")) or part.startswith("@"):
            continue  # Route groups are not part of the address.
        if found := re.fullmatch(
            r":(\w+)(?:\(.*\))?\??|\$(\w*)|\[+(?:\.\.\.)?(\w+)\]+|<(?:\w+:)?(\w+)>|\{(\w+)(?::\w+)?\}|"
            r"\*(\w*)", part,
        ):
            part = f"{{{next((item for item in found.groups() if item), 'rest')}}}"
        parts.append(part)
    return "/" + "/".join(parts)


def analyse(archive: bytes) -> dict:
    """Read a zip file in memory. Nothing is written to disk and nothing is executed."""
    if len(archive) > MAX_ARCHIVE:
        raise SourceError("The archive is larger than 50 MB. Leave out dependencies and builds")
    try:
        source = zipfile.ZipFile(io.BytesIO(archive))
    except zipfile.BadZipFile as exc:
        raise SourceError("This is not a zip file") from exc
    with source:
        members = [item for item in source.infolist() if not item.is_dir()]
        if len(members) > MAX_FILES or sum(item.file_size for item in members) > MAX_UNPACKED:
            raise SourceError("The archive holds too much. Leave out dependencies and builds")
        names = [item.filename.replace("\\", "/") for item in members]
        root = _root(names)
        files = []
        for item, name in zip(members, names, strict=True):
            path = name[len(root):]
            if not SKIPPED & set(PurePosixPath(path).parts) and item.file_size <= MAX_FILE:
                files.append((path, item))
        languages = Counter(LANGUAGES[suffix] for path, _ in files
                            if (suffix := PurePosixPath(path).suffix.lower()) in LANGUAGES)
        frameworks: set[str] = set()
        routes: list[dict] = []
        unreadable = 0
        for path, item in files:
            suffix, base = PurePosixPath(path).suffix.lower(), PurePosixPath(path).name
            if base in {"package.json", "pyproject.toml", "requirements.txt"}:
                frameworks |= _frameworks(base, _read(source, item))
            if IS_TEST.search(path) or (suffix != ".py" and suffix not in SCRIPT):
                continue
            try:
                text = _read(source, item)
                found = _python(text) if suffix == ".py" else _script(path, text)
            except (SyntaxError, ValueError, RecursionError, zipfile.BadZipFile):
                unreadable += 1
                continue
            routes += [{**route, "path": normalise(route["path"]), "file": path}
                       for route in found]
    if not languages:
        raise SourceError("No source files were found")
    unique = {(r["kind"], r["method"], r["path"]): r for r in reversed(routes)}
    ordered = sorted(unique.values(), key=lambda r: (r["kind"], r["path"], r["method"]))
    return {
        "files": len(files), "languages": dict(languages.most_common()),
        "frameworks": sorted(frameworks), "routes": ordered[:MAX_ROUTES],
        "test_files": sum(bool(IS_TEST.search(path)) for path, _ in files),
        "unreadable_files": unreadable,
    }


def _root(names: list[str]) -> str:
    """Archives from GitHub put everything in one folder."""
    tops = {name.split("/", 1)[0] for name in names}
    return f"{tops.pop()}/" if len(tops) == 1 and all("/" in name for name in names) else ""


def _read(source: zipfile.ZipFile, item: zipfile.ZipInfo) -> str:
    with source.open(item) as file:
        return file.read(MAX_FILE).decode("utf-8", errors="replace")


def _frameworks(name: str, text: str) -> set[str]:
    try:
        if name == "package.json":
            data = json.loads(text)
            wanted = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
        elif name == "pyproject.toml":
            project = tomllib.loads(text).get("project") or {}
            wanted = {re.split(r"[^\w.-]", item.strip(), maxsplit=1)[0].lower()
                      for item in project.get("dependencies") or []}
        else:
            wanted = {re.split(r"[^\w.-]", line.strip(), maxsplit=1)[0].lower()
                      for line in text.splitlines()}
    except (ValueError, AttributeError, TypeError):
        return set()
    return {label for package, label in FRAMEWORKS.items() if package in wanted}


def _python(text: str) -> list[dict]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)

    def literal(node: ast.AST | None) -> str | None:
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None

    def option(call: ast.Call, name: str) -> ast.AST | None:
        return next((item.value for item in call.keywords if item.arg == name), None)

    prefixes: dict[str, str] = {}
    routes: list[dict] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            prefix = literal(option(node.value, "prefix")) or literal(option(node.value, "url_prefix"))
            for target in node.targets:
                if prefix and isinstance(target, ast.Name):
                    prefixes[target.id] = prefix

    def note(kind: str, method: str, path: str, line: int) -> None:
        routes.append({"kind": kind, "method": method, "path": path, "line": line})

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for call in node.decorator_list:
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                    continue
                path = literal(call.args[0]) if call.args else literal(option(call, "path"))
                if path is None or (path and not path.startswith("/")):
                    continue
                owner = call.func.value
                prefix = prefixes.get(owner.id, "") if isinstance(owner, ast.Name) else ""
                if call.func.attr in METHODS:
                    note("endpoint", call.func.attr.upper(), prefix + path, node.lineno)
                elif call.func.attr in {"route", "api_route"}:
                    methods = option(call, "methods")
                    names = [value for item in methods.elts if (value := literal(item))] if (
                        isinstance(methods, ast.List | ast.Tuple | ast.Set)) else ["GET"]
                    for name in names:
                        note("endpoint", name.upper(), prefix + path, node.lineno)
        elif isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "urlpatterns" for target in node.targets
        ) and isinstance(node.value, ast.List):
            for call in node.value.elts:
                # An include() points to another file, whose patterns are found there.
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and (
                    call.func.id == "path" and len(call.args) > 1
                    and not (isinstance(call.args[1], ast.Call)
                             and getattr(call.args[1].func, "id", "") == "include")
                    and (value := literal(call.args[0])) is not None
                ):
                    note("endpoint", "ANY", "/" + value, call.lineno)
    return routes


def _script(path: str, text: str) -> list[dict]:
    routes: list[dict] = []

    def note(kind: str, method: str, value: str, position: int = 0) -> None:
        routes.append({"kind": kind, "method": method, "path": value,
                       "line": text.count("\n", 0, position) + 1})

    parts = PurePosixPath(path).parts
    stem = PurePosixPath(path).name.split(".")[0]
    if "app" in parts and stem in {"page", "route"}:
        folder = "/".join(parts[parts.index("app") + 1:-1])
        if stem == "page":
            note("page", "", folder)
        else:
            for found in EXPORTED.finditer(text):
                note("endpoint", found[1], folder, found.start())
    elif "pages" in parts and not stem.startswith("_") and (
            "export default" in text or path.endswith(".vue")):
        inner = [*parts[parts.index("pages") + 1:-1], *([] if stem == "index" else [stem])]
        is_api = bool(inner) and inner[0] == "api"
        note("endpoint" if is_api else "page", "ANY" if is_api else "", "/".join(inner))
    elif "routes" in parts and PurePosixPath(path).name.startswith(("+page.svelte", "+server.")):
        folder = "/".join(parts[parts.index("routes") + 1:-1])
        if path.endswith("+page.svelte"):
            note("page", "", folder)
        else:
            for found in EXPORTED.finditer(text):
                note("endpoint", found[1], folder, found.start())
    for found in TANSTACK.finditer(text):
        # Parts that start with _ are layouts, which are not in the address.
        shown = [part for part in found[2].split("/") if part and not part.startswith("_")]
        note("page", "", "/".join(part.rstrip("_") for part in shown), found.start())
    if "react-router" in text or "vue-router" in text or "<Route" in text:
        for pattern in (REACT_ROUTE, ROUTE_OBJECT):
            for found in pattern.finditer(text):
                note("page", "", found[2], found.start())
    for found in EXPRESS.finditer(text):
        note("endpoint", found[1].upper(), found[3], found.start())
    if controller := NEST_CLASS.search(text):
        for found in NEST_METHOD.finditer(text):
            note("endpoint", found[1].upper(), f"{controller[2] or ''}/{found[3] or ''}",
                 found.start())
    return routes
