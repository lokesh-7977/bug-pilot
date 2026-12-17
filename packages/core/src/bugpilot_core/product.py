"""What the product is and does, as single claims that each say where they come from.

Three things are kept apart: what a person approved, what was seen in the running application, and
what was only read in code or documents. Nothing becomes approved because a program concluded it.
This module has no database, so every conclusion can be tested on its own."""
import re
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field

from bugpilot_core.contracts import StrictModel
from bugpilot_core.limits import Limit, differences, of_field, of_schema, read_limit
from bugpilot_core.navigation import route_of
from bugpilot_core.reliability import digest

Kind = Literal["purpose", "persona", "role", "feature", "entity", "rule", "integration", "workflow",
               "conflict", "gap"]
Status = Literal["approved", "observed", "inferred", "disputed", "stale", "unknown"]
MAX_PER_KIND = 300

ROLE_NOUNS = (
    "administrator|admin|manager|employee|customer|guest|visitor|owner|editor|viewer|member|"
    "supervisor|operator|approver|accountant|vendor|supplier|client|agent|auditor|moderator|"
    "student|teacher|patient|doctor|nurse|buyer|seller|driver|recruiter|reviewer|developer|tester|"
    "technician|installer|dealer|partner|cashier|staff|user")
ROLE = re.compile(
    rf"\b((?:(?:hr|sales|finance|project|store|team|department|account|super|system|support|"
    rf"warehouse|registered|signed-in|external|internal)\s+)?(?:{ROLE_NOUNS}))s?\b", re.I)
MAY = re.compile(r"\b(?:can|may|must|cannot|is allowed|are allowed|is able|are able|has access|"
                 r"have access|sees?)\b", re.I)
# “Salaries can be changed by managers”, “a report is visible to the auditor”.
TO_WHOM = re.compile(r"\b(?:by|to|for)\s+(?:(?:an?|the|all|only)\s+)*", re.I)
STORY = re.compile(r"\bas an? (?P<who>[a-z][a-z -]{1,40}?),?\s+i (?:want|need|would like)(?: to)?\s+"
                   r"(?P<want>[^.;\n]{3,200})", re.I)
VERB = re.compile(r"^(?:add|create|new|save|update|edit|submit|register|insert|send|record|give|"
                  r"change|invite|upload)\b\s*(?:(?:an?|the|new)\b\s*)*", re.I)
NOT_AN_ENTITY = re.compile(r"(?i)^(sign ?in|log ?in|login|sign ?up|search|filter|find|next|"
                           r"continue|ok|apply|reset|go|send|submit|password|changes)?$")
IDENTIFIER = re.compile(r"(?i)\b(e-?mail|code|number|no\.?|id|username|user name|sku|gst\w*|pan|"
                        r"serial|reference|registration)\b")
UNIQUE = re.compile(r"(?i)\b(unique|duplicates?|already (?:exists?|used|taken)|twice)\b")
ABOUT = re.compile(r"(?i)readme|overview|about|product|introduction")
SENTENCE = re.compile(r"(?<=[.!?;])\s+")


class Source(StrictModel):
    """Where a claim comes from. `version` is the version of that source, when it has one."""
    type: Literal["requirement", "document", "code", "specification", "observed", "setting",
                  "person"]
    ref: str
    version: str = ""
    run_id: str | None = None


class Link(StrictModel):
    relation: str
    kind: Kind
    key: str


class Fact(StrictModel):
    kind: Kind
    key: str
    name: str
    status: Status
    confidence: float = Field(ge=0, le=1)
    sources: list[Source]
    data: dict[str, Any] = Field(default_factory=dict)
    # Numbers that change with each run. They do not make a new version of the claim.
    counts: dict[str, Any] = Field(default_factory=dict)
    links: list[Link] = Field(default_factory=list)


@dataclass
class Known:
    """Everything that the claims are derived from."""
    # {key, title, text, feature, status, version, source, line}
    requirements: list[dict] = field(default_factory=list)
    # {source, text}
    documents: list[dict] = field(default_factory=list)
    # Forms as a run saw them, with `run_id`.
    forms: list[dict] = field(default_factory=list)
    # {name, version, operations}
    contracts: list[dict] = field(default_factory=list)
    # Parts of the application map: {kind, title, path, method, feature, places, state, hidden}
    parts: list[dict] = field(default_factory=list)
    # {name, environment}
    logins: list[dict] = field(default_factory=list)
    # {route, role, tested}
    screens: list[dict] = field(default_factory=list)
    # {host, run_id}
    other_sites: list[dict] = field(default_factory=list)
    # Newest first: {name, kind, page_url, status, run_id, depends_on}
    workflows: list[dict] = field(default_factory=list)
    has_code: bool = False
    untested_requirements: list[str] = field(default_factory=list)


# Words

def singular(word: str) -> str:
    if re.search(r"(?i)[^aeiou]ies$", word):
        return word[:-3] + "y"
    if re.search(r"(?i)(ss|sh|ch|x|z)es$", word):
        return word[:-2]
    return word[:-1] if re.search(r"(?i)[^su]s$", word) else word


def words_of(text: str) -> str:
    """“monthlySalary”, “monthly_salary” and “Monthly salary *” are the same words."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def label_of(text: str) -> str:
    return re.sub(r"\s*(\*|\(required\)|\(optional\)|:)\s*$", "", text, flags=re.I).strip()


def entity_name(form: dict) -> str:
    """What a form is about: “Create employee” is about an employee. Empty when nobody can tell."""
    opened = [item.get("name", "") for item in form.get("reveal") or []]
    for said in [form.get("submit_label") or "", *reversed(opened)]:
        rest = VERB.sub("", said.strip())
        if rest != said.strip() and not NOT_AN_ENTITY.match(rest):
            return singular(rest).capitalize()[:80]
    parts = [part for part in route_of(form.get("page_url") or "/").split("/")
             if part and part != ":id" and not re.match(r"(?i)^(new|edit|create|add|update)$", part)]
    return singular(re.sub(r"[-_]+", " ", parts[-1])).capitalize()[:80] if parts else ""


def is_about_input(form: dict) -> bool:
    """A search box or a sign-in asks for values, but it describes no thing of the product."""
    return bool(re.search(r"(?i)\b(sign ?in|log ?in|search|filter|find)\b",
                          form.get("submit_label") or ""))


# Conclusions

class _Facts:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], Fact] = {}

    def put(self, fact: Fact) -> Fact:
        """Add a claim, or add a source to a claim that is known already. The better source wins."""
        known = self.items.get((fact.kind, fact.key))
        if known is None:
            if sum(kind == fact.kind for kind, _ in self.items) < MAX_PER_KIND:
                self.items[(fact.kind, fact.key)] = fact
            return fact
        order = ["approved", "observed", "inferred", "unknown", "stale", "disputed"]
        if order.index(fact.status) < order.index(known.status):
            known.status = fact.status
        known.confidence = max(known.confidence, fact.confidence)
        known.sources = (known.sources + [
            item for item in fact.sources if item not in known.sources])[:12]
        known.links += [item for item in fact.links if item not in known.links]
        for name, value in fact.data.items():
            if isinstance(value, list) and isinstance(known.data.get(name), list):
                known.data[name] += [item for item in value if item not in known.data[name]]
            else:
                known.data.setdefault(name, value)
        return known

    def of(self, kind: str) -> list[Fact]:
        return [item for (found, _), item in self.items.items() if found == kind]


def _rule_source(item: dict) -> Source:
    place = f", {item['source']}" if item.get("source") else ""
    line = f" line {item['line']}" if place and item.get("line") else ""
    return Source(type="requirement", version=str(item["version"]), ref=f"{item['key']}{place}{line}")


def _claim(item: dict, kind: Kind, key: str, name: str, **more: Any) -> Fact:
    """A claim that a requirement makes. It is approved only when a person accepted the requirement."""
    accepted = item["status"] == "accepted"
    return Fact(kind=kind, key=key, name=name, status="approved" if accepted else "inferred",
                confidence=1 if accepted else 0.5, sources=[_rule_source(item)], **more)


def derive(known: Known) -> list[Fact]:
    facts = _Facts()
    rules = [item for item in known.requirements if item["status"] in {"accepted", "proposed"}]
    _purpose(facts, known)
    _people(facts, known, rules)
    _entities(facts, known)
    _features(facts, known, rules)
    _rules(facts, rules)
    _integrations(facts, known)
    _workflows(facts, known)
    _conflicts(facts, known, rules)
    _gaps(facts, known, rules)
    return list(facts.items.values())


def _purpose(facts: _Facts, known: Known) -> None:
    for item in known.documents:
        if not ABOUT.search(item["source"]):
            continue
        for block in re.split(r"\n\s*\n", item["text"]):
            text = re.sub(r"\s+", " ", block).strip()
            if len(text) >= 40 and not re.match(r"[#`|<>!\[*-]|\d+[.)]", text):
                facts.put(Fact(
                    kind="purpose", key="purpose", name=text[:400], status="inferred", confidence=0.6,
                    sources=[Source(type="document", ref=item["source"])]))
                return


def _who(sentence: str, may: re.Match[str]) -> list[str]:
    """Who does something. “Managers can delete employees” gives a right to managers only."""
    found = {singular(match[1].lower()) for match in ROLE.finditer(sentence[:may.start()])}
    for match in TO_WHOM.finditer(sentence):
        if role := ROLE.match(sentence, match.end()):
            found.add(singular(role[1].lower()))
    return sorted(found)


def _people(facts: _Facts, known: Known, rules: list[dict]) -> None:
    for item in known.logins:
        facts.put(Fact(
            kind="role", key=words_of(item["name"]), name=item["name"], status="approved",
            confidence=1, data={"login": True}, sources=[Source(
                type="setting", ref=f"Login of the environment {item['environment']}")]))
    for item in rules:
        for sentence in SENTENCE.split(item["text"]):
            if story := STORY.search(sentence):
                who = singular(story["who"].strip()).capitalize()
                facts.put(_claim(item, "persona", words_of(who), who,
                                 data={"goals": [story["want"].strip()]}))
            elif may := MAY.search(sentence):
                for name in _who(sentence, may):
                    key = {"admin": "administrator"}.get(name, name)
                    shown = f"HR {key[3:]}" if key.startswith("hr ") else key.capitalize()
                    facts.put(_claim(
                        item, "role", words_of(key), shown, data={"rules": [item["key"]]},
                        links=[Link(relation="is named in", kind="rule", key=item["key"])]))
    for item in known.documents:
        for story in STORY.finditer(item["text"]):
            who = singular(re.sub(r"\s+", " ", story["who"]).strip()).capitalize()
            facts.put(Fact(
                kind="persona", key=words_of(who), name=who, status="inferred", confidence=0.5,
                data={"goals": [re.sub(r"\s+", " ", story["want"]).strip()]},
                sources=[Source(type="document", ref=item["source"])]))
    for role in sorted({item["role"] for item in known.screens}):
        name = "Visitor" if role == "visitor" else "Signed-in user"
        facts.put(Fact(kind="role", key=words_of(name), name=name, status="observed", confidence=0.9,
                       sources=[Source(type="observed", ref="Screens of the runs")]))


def _entities(facts: _Facts, known: Known) -> None:
    """Things that the product keeps records of, read from the forms that create or change them."""
    for form in known.forms:
        if is_about_input(form) or not (name := entity_name(form)):
            continue
        fields = []
        for item in form.get("fields", []):
            label = label_of(item.get("label") or "")
            if label and item.get("kind") not in {"hidden", "submit", "button"}:
                fields.append({
                    "name": label, "kind": item["kind"], **of_field(item).said(),
                    "from": item.get("constraint_source", "observed_html_constraints")})
        if not fields:
            continue
        fact = facts.put(Fact(
            kind="entity", key=words_of(name), name=name, status="observed", confidence=0.8,
            data={"fields": [], "screens": []}, sources=[]))
        have = {words_of(item["name"]) for item in fact.data["fields"]}
        fact.data["fields"] += [item for item in fields if words_of(item["name"]) not in have]
        page = route_of(form.get("page_url") or "/")
        if page not in fact.data["screens"]:
            fact.data["screens"].append(page)
            fact.sources.append(Source(
                type="observed", ref=f"Form “{form.get('submit_label')}” on {page}",
                run_id=form.get("run_id")))
    entities = facts.of("entity")
    for one in entities:
        for item in one.data["fields"]:
            if item["kind"] not in {"select", "combobox"}:
                continue
            about = singular(words_of(item["name"]))
            for other in entities:
                if other is not one and (about == other.key or about.endswith(" " + other.key)):
                    one.links.append(Link(relation=f"has a {item['name'].lower()}", kind="entity",
                                          key=other.key))


def _features(facts: _Facts, known: Known, rules: list[dict]) -> None:
    strength: dict[str, tuple[Status, float]] = {
        "observed": ("observed", 0.9), "specification": ("inferred", 0.7), "code": ("inferred", 0.6)}
    for part in known.parts:
        if part.get("hidden"):
            continue
        key = words_of(part["feature"])
        for place in part["places"]:
            status, confidence = strength[place["source"]]
            facts.put(Fact(
                kind="feature", key=key, name=part["feature"], status=status, confidence=confidence,
                data={"screens": [], "endpoints": [], "rules": []},
                sources=[Source(type=place["source"], run_id=place.get("run_id"),
                                ref="Seen in runs" if place["source"] == "observed"
                                else place["detail"])]))
        fact = facts.items.get(("feature", key))
        if fact is None:
            continue
        # One source of each type is enough for a feature. Its parts have the details.
        fact.sources = list({item.type: item for item in reversed(fact.sources)}.values())[::-1]
        names = fact.data["endpoints" if part["kind"] == "endpoint" else "screens"]
        shown = f"{part['method']} {part['path']}".strip()
        if shown not in names and len(names) < 50:
            names.append(shown)
        count = fact.counts
        count["parts"] = count.get("parts", 0) + 1
        count["tested"] = count.get("tested", 0) + (part["state"] != "untested")
        count["failing"] = count.get("failing", 0) + (part["state"] == "failing")
    for item in rules:
        if item.get("feature"):
            facts.put(_claim(
                item, "feature", words_of(item["feature"]), item["feature"],
                data={"screens": [], "endpoints": [], "rules": [item["key"]]},
                links=[Link(relation="has the rule", kind="rule", key=item["key"])]))
    for fact in facts.of("feature"):
        for entity in facts.of("entity"):
            if set(entity.data["screens"]) & {route_of(page) for page in fact.data["screens"]}:
                fact.links.append(Link(relation="works with", kind="entity", key=entity.key))


def _field_of(facts: _Facts, sentence: str, item: dict) -> tuple[Fact, dict] | None:
    """The field that a sentence is about. None when that is not clear."""
    text = f" {words_of(sentence)} "
    about = f" {words_of(' '.join([sentence, item.get('title', ''), item.get('feature', '')]))} "
    found = []
    for entity in facts.of("entity"):
        named = f" {entity.key} " in about or f" {entity.key}s " in about
        for one in entity.data["fields"]:
            label = words_of(one["name"])
            # A short name such as “Name” says nothing without the thing it belongs to.
            if label and f" {label} " in text and (named or " " in label):
                found.append((named, entity, one))
    # “Full name” is meant, and not the field “Name” of something else.
    longest = max((len(one["name"].split()) for _, _, one in found), default=0)
    found = [item for item in found if len(item[2]["name"].split()) == longest]
    if any(named for named, _, _ in found):
        found = [item for item in found if item[0]]
    return found[0][1:] if len(found) == 1 else None


def _limits_of(facts: _Facts, item: dict) -> list[tuple[str, dict, Limit]]:
    stated = []
    for sentence in SENTENCE.split(item["text"]):
        limit = read_limit(sentence)
        if limit.said() and (found := _field_of(facts, sentence, item)):
            stated.append((found[0].key, found[1], limit))
    return stated


def _seen(one: dict) -> Limit:
    return Limit.model_validate({name: one[name] for name in Limit.model_fields if name in one})


def _rules(facts: _Facts, rules: list[dict]) -> None:
    for item in rules:
        stated = _limits_of(facts, item)
        facts.put(_claim(
            item, "rule", item["key"], item["title"],
            data={"text": item["text"], "stated": True, "limits": [
                {"entity": entity, "field": one["name"], **limit.said()}
                for entity, one, limit in stated]},
            links=[Link(relation="is about", kind="entity", key=entity)
                   for entity in dict.fromkeys(entity for entity, _, _ in stated)]))
    for entity in facts.of("entity"):
        for one in entity.data["fields"]:
            limit = _seen(one).model_copy(update={"required": None})
            if not limit.said():
                continue
            told = ("an error message" if one["from"] == "observed_application_validation"
                    else "the field itself")
            facts.put(Fact(
                kind="rule", key=f"{entity.key}.{words_of(one['name'])}", status="observed",
                name=f"{entity.name}, {one['name']}: {spoken(limit)}", confidence=0.8,
                data={"stated": False, "limits": [
                    {"entity": entity.key, "field": one["name"], **limit.said()}]},
                sources=[item.model_copy(update={"ref": f"{item.ref}, from {told}"})
                         for item in entity.sources[:1]],
                links=[Link(relation="is about", kind="entity", key=entity.key)]))


def spoken(limit: Limit) -> str:
    said = []
    if limit.min_length is not None:
        said.append(f"at least {limit.min_length} characters")
    if limit.max_length is not None:
        said.append(f"at most {limit.max_length} characters")
    if limit.min_value is not None:
        said.append(f"not below {limit.min_value}")
    if limit.max_value is not None:
        said.append(f"not above {limit.max_value}")
    return ", ".join(said)


def _integrations(facts: _Facts, known: Known) -> None:
    for item in known.contracts:
        facts.put(Fact(
            kind="integration", key=f"api {words_of(item['name'])}", name=f"API {item['name']}",
            status="inferred", confidence=0.8,
            data={"endpoints": len(item["operations"]),
                  "secured": sum(bool(one["secured"]) for one in item["operations"])},
            sources=[Source(type="specification", ref=item["name"], version=str(item["version"]))]))
    for item in known.other_sites:
        facts.put(Fact(
            kind="integration", key=f"site {item['host']}", name=item["host"], status="observed",
            confidence=0.7, data={"why": "Pages link to it. BugPilot does not follow such links."},
            sources=[Source(type="observed", ref="Links on the pages", run_id=item.get("run_id"))]))


def _workflows(facts: _Facts, known: Known) -> None:
    for item in known.workflows:
        route = route_of(item["page_url"] or "/")
        name = item["name"].removesuffix(", remaining tests")
        key = f"{words_of(name)} {route}"
        if ("workflow", key) in facts.items:
            continue
        links = [Link(relation="belongs to", kind="feature", key=fact.key)
                 for fact in facts.of("feature")
                 if route in {route_of(shown) for shown in fact.data["screens"]}]
        facts.put(Fact(
            kind="workflow", key=key, name=name, status="observed", confidence=0.9, links=links,
            data={"page": route, "type": item["kind"], "needs": item["depends_on"]},
            counts={"last_result": item["status"]},
            sources=[Source(type="observed", ref="Workflow of a run", run_id=item["run_id"])]))


def _shown(value: object) -> str:
    if isinstance(value, bool):
        return "required" if value else "optional"
    return str(value)


def _conflict(facts: _Facts, entity: str, name: str, what: str, sides: list[tuple[str, object]],
              sources: list[Source], links: list[Link]) -> None:
    """Two sources disagree. Both are shown, and nobody decides it silently."""
    said = [{"says": who, "value": _shown(value)} for who, value in sides]
    title = ("required or optional" if what == "required"
             else f"the {what} is {said[0]['value']} or {said[1]['value']}")
    facts.put(Fact(
        kind="conflict", status="disputed", confidence=1, sources=sources,
        key=digest([entity, words_of(name), what, sorted(f"{one['says']}: {one['value']}"
                                                         for one in said)]),
        name=f"{facts.items[('entity', entity)].name}, {name}: {title}",
        data={"entity": entity, "field": name, "what": what, "sides": said},
        links=[Link(relation="is about", kind="entity", key=entity), *links]))


def _conflicts(facts: _Facts, known: Known, rules: list[dict]) -> None:
    stated = [(item, entity, one, limit) for item in rules
              for entity, one, limit in _limits_of(facts, item)]
    for item, entity, one, limit in stated:
        for what, said, seen in differences(limit, _seen(one)):
            # A page may check for an empty field without marking it, so that is no contradiction.
            if what == "required" and said is True:
                continue
            _conflict(facts, entity, one["name"], what, [(item["key"], said), ("The page", seen)],
                      [_rule_source(item), *facts.items[("entity", entity)].sources[:1]],
                      [Link(relation="contradicts", kind="rule", key=item["key"])])
    for (item, entity, one, limit), (other, entity2, one2, limit2) in combinations(stated, 2):
        if item["key"] == other["key"] or entity != entity2 or one is not one2:
            continue
        for what, left, right in differences(limit, limit2):
            _conflict(facts, entity, one["name"], what, [(item["key"], left), (other["key"], right)],
                      [_rule_source(item), _rule_source(other)],
                      [Link(relation="contradicts", kind="rule", key=rule["key"])
                       for rule in (item, other)])
    for contract in known.contracts:
        for operation in contract["operations"]:
            _compare_operation(facts, contract, operation)


def _compare_operation(facts: _Facts, contract: dict, operation: dict) -> None:
    """The specification and the form of the same thing should allow the same values."""
    body = operation.get("body") or {}
    if operation["method"] not in {"POST", "PUT", "PATCH"} or not body.get("properties"):
        return
    noun = next((part for part in reversed(operation["path"].split("/"))
                 if part and part[0] != "{"), "")
    owner = facts.items.get(("entity", words_of(singular(noun))))
    if owner is None:
        return
    fields = {words_of(item["name"]): item for item in owner.data["fields"]}
    for name, schema in body["properties"].items():
        one = fields.get(words_of(name))
        if one is None or not isinstance(schema, dict):
            continue
        for what, said, seen in differences(
                of_schema(schema, name in (body.get("required") or [])), _seen(one)):
            if what == "required" and said is True:
                continue
            ref = f"{contract['name']}, {operation['id']}"
            _conflict(facts, owner.key, one["name"], what, [(ref, said), ("The page", seen)],
                      [Source(type="specification", ref=ref, version=str(contract["version"])),
                       *owner.sources[:1]], [])


def _gaps(facts: _Facts, known: Known, rules: list[dict]) -> None:
    """What nobody told and nothing showed. An open question is never filled with a guess."""
    def put(key: str, name: str, why: str, todo: str, items: list[str] | None = None) -> None:
        facts.put(Fact(kind="gap", key=key, name=name, status="unknown", confidence=1, sources=[],
                       data={"why": why, "items": (items or [])[:50], "todo": todo}))

    def counted(items: list[str], one: str, many: str) -> str:
        return f"{len(items)} {one if len(items) == 1 else many}"

    if not facts.of("purpose"):
        put("purpose", "What is this product for?",
            "No document says it. Add a readme, or type it in.", "product")
    if not known.has_code:
        put("version", "Which version of the app is running?",
            "Without its source code, BugPilot cannot tell knowledge of an old version from new.",
            "source")
    if found := [fact.name for fact in facts.of("feature") if not fact.data["rules"]]:
        put("features without rules",
            counted(found, "feature has no requirement", "features have no requirement"),
            "BugPilot can check that they work, but not that they do the right thing.",
            "requirements", found)
    if found := known.untested_requirements:
        put("rules without tests",
            counted(found, "accepted requirement has no test", "accepted requirements have no test"),
            "Nothing shows yet whether they are met.", "tests", found)
    tested = {item["route"] for item in known.screens if item["tested"]}
    if found := sorted({item["route"] for item in known.screens} - tested):
        put("screens without tests",
            counted(found, "page was opened and never tested", "pages were opened and never tested"),
            "Opening a page is not a test.", "screens", found)
    pages = [part for part in known.parts if part["kind"] == "page" and not part.get("hidden")]
    in_code = sorted({part["path"] for part in pages
                      if all(place["source"] == "code" for place in part["places"])})
    if in_code and len({part["path"] for part in pages}) > len(in_code):
        put("pages only in code", counted(
            in_code, "page exists in the code and was never seen",
            "pages exist in the code and were never seen"),
            "They may need another role, nothing may link to them, or nobody uses them.", "map",
            in_code)
    general = {"user", "visitor", "guest", "signed in user"}
    if found := sorted(fact.name for fact in facts.of("role") if fact.data.get("rules")
                       and not fact.data.get("login") and fact.key not in general):
        put("roles without login", counted(found, "role has no login", "roles have no login"),
            "Requirements name them, but BugPilot cannot sign in as them.", "environments", found)
    said_unique = [words_of(sentence) for item in rules for sentence in SENTENCE.split(item["text"])
                   if UNIQUE.search(sentence)]
    if found := [f"{entity.name}, {one['name']}" for entity in facts.of("entity")
                 for one in entity.data["fields"]
                 if IDENTIFIER.search(one["name"]) and one["kind"] in {"text", "email", "tel"}
                 and not any(words_of(one["name"]) in sentence for sentence in said_unique)]:
        put("uniqueness", "May two records have the same value?",
            "No requirement says whether these fields must be unique. BugPilot shows what happens "
            "with a duplicate, but does not call it a bug.", "requirements", found)


def other_site(url: str, project_url: str) -> str | None:
    """The host of a link that leads away from the project."""
    host = urlsplit(url).hostname
    return host if host and host != urlsplit(project_url).hostname else None
