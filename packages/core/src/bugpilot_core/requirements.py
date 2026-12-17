"""Read product documents and keep the rules in them as reviewed, versioned requirements."""
import io
import json
import re
import zipfile
from difflib import SequenceMatcher
from pathlib import PurePosixPath
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bugpilot_core.database import Requirement, now

MAX_FILE = 10_000_000
MAX_TEXT = 200_000
MAX_PAGES = 300
MAX_UNPACKED = 80_000_000
MAX_REQUIREMENTS = 500
SUPPORTED = (".md", ".markdown", ".txt", ".pdf", ".docx", ".json")
RequirementStatus = Literal["proposed", "accepted", "rejected", "outdated"]

# Words that make a sentence a rule rather than a description.
RULE = re.compile(
    r"\b(must|shall|should|cannot|can ?not|can't|may not|can only|may only|is required|are required|"
    r"is not allowed|are not allowed|is limited to|at least|at most|no more than|never|"
    r"only once|(?:is|are|be) only|as an? .{2,60}?, i (?:want|can|need))\b", re.I,
)
GHERKIN = re.compile(r"^\W*(given|when|then|and|but)\b", re.I)
# Every list item below one of these headings is a requirement, whatever words it uses.
RULE_HEADING = re.compile(
    r"acceptance criteria|requirement|business rule|user stor|validation|constraint|"
    r"expected behaviou?r", re.I,
)
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)]|\[[ x]\])\s+(?:\[[ x]\]\s+)?(.*)$", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"'])")


class DocumentError(ValueError):
    pass


def read_document(name: str, content: bytes) -> str:
    """The text of a document. Headings become Markdown headings where the format has them."""
    suffix = PurePosixPath(name.lower()).suffix
    if suffix not in SUPPORTED:
        raise DocumentError(f"Use one of these file types: {', '.join(SUPPORTED)}")
    if len(content) > MAX_FILE:
        raise DocumentError("The file is larger than 10 MB")
    try:
        if suffix == ".pdf":
            text = _pdf(content)
        elif suffix == ".docx":
            text = _docx(content)
        elif suffix == ".json":
            text = _json(json.loads(content))
        else:
            text = content.decode("utf-8-sig", errors="replace")
    except DocumentError:
        raise
    except Exception as exc:
        # The parsers raise many kinds of errors for damaged files.
        raise DocumentError("The file is damaged, or it is not what its name says") from exc
    text = text.replace("\x00", "").strip()
    if not text:
        raise DocumentError("No text was found. A scanned document needs text recognition first")
    if len(text) > MAX_TEXT:
        raise DocumentError(f"The document has more than {MAX_TEXT:,} characters. Split it")
    return text


def _pdf(content: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted and not reader.decrypt(""):
        raise DocumentError("The PDF is protected with a password")
    if len(reader.pages) > MAX_PAGES:
        raise DocumentError(f"The PDF has more than {MAX_PAGES} pages")
    parts, size = [], 0
    for page in reader.pages:
        parts.append(page.extract_text() or "")
        size += len(parts[-1])
        if size > MAX_TEXT:
            break
    return "\n\n".join(parts)


def _docx(content: bytes) -> str:
    from docx import Document
    from docx.table import Table

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
            raise DocumentError("The document is too large when unpacked")
    lines = []
    for block in Document(io.BytesIO(content)).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                lines.append("- " + " | ".join(dict.fromkeys(
                    cell.text.strip() for cell in row.cells if cell.text.strip())))
            continue
        style = (block.style.name if block.style and block.style.name else "").lower()
        if level := re.match(r"heading (\d)", style):
            lines.append(f"{'#' * int(level[1])} {block.text}")
        else:
            lines.append(f"- {block.text}" if "list" in style else block.text)
        lines.append("")
    return "\n".join(lines)


def _json(value) -> str:
    """Common exports: a list of texts, or of objects with a title and acceptance criteria."""
    lines: list[str] = []

    def walk(item, heading: str = "", depth: int = 0) -> None:
        if depth > 8 or len(lines) > 5000:
            return
        if isinstance(item, list):
            if heading:
                lines.append(f"\n## {heading}")
            for entry in item:
                if isinstance(entry, str | int | float):
                    lines.append(f"- {entry}")
                else:
                    walk(entry, "", depth + 1)
        elif isinstance(item, dict):
            title = next((str(item[k]) for k in ("title", "name", "summary", "feature")
                          if isinstance(item.get(k), str)), "")
            if title:
                lines.append(f"\n## {title}")
            for key, entry in item.items():
                if isinstance(entry, str) and entry != title and key not in {"id", "key"}:
                    lines.append(entry)
                elif isinstance(entry, list | dict):
                    walk(entry, key.replace("_", " "), depth + 1)

    walk(value)
    return "\n".join(lines)


def extract(text: str) -> list[dict]:
    """Rules written in the document, word for word. Nothing is inferred here."""
    found: list[dict] = []
    seen: set[str] = set()
    feature, all_rules, scenario = "", False, []

    def add(value: str, line: int) -> None:
        value = re.sub(r"\s+", " ", re.sub(r"[*_`]{1,3}", "", value)).strip(" -")
        key = value.casefold()
        if 8 <= len(value) <= 2000 and key not in seen and len(found) < MAX_REQUIREMENTS:
            seen.add(key)
            found.append({"text": value, "feature": feature[:120], "line": line})

    def finish_scenario() -> None:
        if scenario:
            add(" ".join(part for part, _ in scenario), scenario[0][1])
            scenario.clear()

    for number, raw in enumerate(_join_lines(text), 1):
        line = raw.strip()
        if heading := HEADING.match(line):
            finish_scenario()
            name = heading[2].strip(" :*_")
            all_rules = bool(RULE_HEADING.search(name))
            # "Acceptance criteria" says what follows, not which part of the product it is about.
            if not all_rules or not feature:
                feature = "" if all_rules else name
            continue
        bullet = BULLET.match(line)
        body = bullet[1] if bullet else line
        if GHERKIN.match(body) and (scenario or re.match(r"^\W*(given|when)\b", body, re.I)):
            if re.match(r"^\W*given\b", body, re.I):
                finish_scenario()
            scenario.append((body, number))
            continue
        finish_scenario()
        if bullet and all_rules:
            add(body, number)
            continue
        for sentence in SENTENCE.split(body):
            if RULE.search(sentence):
                add(sentence, number)
    finish_scenario()
    return found


def _join_lines(text: str) -> list[str]:
    """Undo the hard line breaks that PDFs and some editors put inside a sentence."""
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        starts = not line.strip() or HEADING.match(line) or BULLET.match(line) or GHERKIN.match(line)
        previous = lines[-1] if lines else ""
        if starts or not previous.strip() or HEADING.match(previous) or re.search(
                r"[.!?:]$", previous):
            lines.append(line)
        else:
            lines[-1] = f"{previous} {line.strip()}"
    return lines


def title_of(text: str) -> str:
    return text if len(text) <= 160 else text[:157].rsplit(" ", 1)[0] + "..."


def change_text(row: Requirement, text: str, actor: str) -> None:
    row.history = [*row.history, {"version": row.version, "text": row.text, "actor": actor,
                                  "until": now().isoformat()}][-50:]
    row.version += 1
    row.text, row.title, row.updated_at = text, title_of(text), now()


def add_requirement(session: Session, project_id: str, text: str, **values) -> Requirement:
    number = (session.scalar(select(func.max(Requirement.number)).where(
        Requirement.project_id == project_id)) or 0) + 1
    row = Requirement(project_id=project_id, number=number, text=text, title=title_of(text),
                      **values)
    session.add(row)
    session.flush()
    return row


def import_rules(
    session: Session, project_id: str, source: str, rules: list[dict], actor: str,
) -> dict[str, int]:
    """Compare a document with its earlier import, so that reviews and test links survive."""
    counts = {"added": 0, "changed": 0, "unchanged": 0, "outdated": 0}
    rows = list(session.scalars(select(Requirement).where(
        Requirement.project_id == project_id, Requirement.source == source)))
    left = {row.id: row for row in rows}
    waiting = []
    for rule in rules:
        same = next((row for row in left.values()
                     if row.text.casefold() == rule["text"].casefold()), None)
        if same is None:
            waiting.append(rule)
            continue
        del left[same.id]
        same.line, same.feature = rule["line"], rule["feature"] or same.feature
        if same.status == "outdated":
            same.status = "proposed"
        counts["unchanged"] += 1
    for rule in waiting:
        def likeness(row: Requirement, text: str = rule["text"]) -> float:
            return SequenceMatcher(None, row.text.casefold(), text.casefold()).ratio()

        close = max(left.values(), key=likeness, default=None)
        if close is not None and likeness(close) >= 0.7:
            del left[close.id]
            change_text(close, rule["text"], actor)
            # Someone accepted the old words, not these.
            close.status, close.line = "proposed", rule["line"]
            counts["changed"] += 1
        else:
            add_requirement(session, project_id, rule["text"], feature=rule["feature"],
                            source=source, line=rule["line"])
            counts["added"] += 1
    for row in left.values():
        if row.status != "outdated":
            row.status, row.updated_at = "outdated", now()
            counts["outdated"] += 1
    return counts
