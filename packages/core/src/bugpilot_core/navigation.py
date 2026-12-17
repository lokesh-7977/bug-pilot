"""Navigation memory: which places of an application were seen, and which ways really led there.

A place is a state of the interface and not only an address: the same address with an open dialog or
another tab is another place. A move is one action between two places. A move that was only read from
the page, such as a link, is pending until somebody took it. Visited does not mean tested.

Nothing here touches a browser or a database, so every rule can be tested on its own."""
import heapq
import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import Field

from bugpilot_core.contracts import StrictModel
from bugpilot_core.reliability import digest, normalize_text

# Where every run begins: no page is open yet.
START = "start"
MAX_PLACES, MAX_MOVES, MAX_CONTROLS = 600, 3000, 80
# A longer way is slower than opening the address, and breaks more often.
MAX_STEPS = 4
# A part of an address that names a record, and not a page such as /step2 or /v1.
RECORD_ID = re.compile(r"^(\d+|(?!(?:v|h|q|s|p|step|page|part|tab|day|week)\d)[a-z]{1,4}[-_]?\d+|"
                       r"[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,}|(?=.*\d)[\w-]{20,})$", re.I)
# Parts of an address after the question mark that show another view, not another record.
VIEW_KEYS = {"tab", "view", "section", "step", "panel", "mode"}

Action = Literal["open_address", "open_link", "open_control", "enter"]
# Only reading is ever repeated as a way to somewhere else.
Effect = Literal["read", "write", "unknown"]
MoveStatus = Literal["pending", "validated", "failed", "stale", "blocked", "excluded"]
PlaceStatus = Literal["discovered", "visited", "blocked", "stale"]


def route_of(url: str) -> str:
    """The address without its query and record numbers: /clients/17 and /clients/18 are alike."""
    parts = urlsplit(url).path.rstrip("/").split("/")
    return "/".join(":id" if RECORD_ID.match(part) else part for part in parts) or "/"


def control_name(name: str) -> str:
    """“Inbox (3)” and “Inbox (4)” are the same control."""
    return re.sub(r"\d+", "#", normalize_text(name))[:80]


class Scope(StrictModel):
    """What one person sees in one place is not what another sees, so memories are kept apart."""
    environment: str = ""
    role: str = "visitor"
    version: str = ""

    @property
    def key(self) -> str:
        # The version is not part of it: after a change, the old memory has to be checked again.
        return digest([self.environment, self.role])


class Place(StrictModel):
    key: str
    route: str
    url: str
    title: str = ""
    heading: str = ""
    dialogs: list[str] = Field(default_factory=list)
    tabs: list[str] = Field(default_factory=list)
    step: str = ""
    controls: list[list[str]] = Field(default_factory=list)
    # Changes when the controls of the place change, and not when its records do.
    content: str = ""
    status: PlaceStatus = "visited"
    visits: int = 0
    version: str = ""


class Move(StrictModel):
    key: str
    source: str
    # Unknown until somebody took it. What is expected stands in `expected`.
    target: str | None = None
    action: Action
    role: str = ""
    name: str = ""
    nth: int = 0
    row: bool = False
    expected: str = ""
    effect: Effect = "read"
    status: MoveStatus = "pending"
    reason: str = ""
    successes: int = 0
    failures: int = 0
    duration_ms: int = 0
    version: str = ""

    @property
    def replayable(self) -> bool:
        """A way that was taken before and changes nothing. Rows are records, which come and go."""
        return (self.status == "validated" and self.effect == "read" and self.target is not None
                and not self.row)

    @property
    def cost(self) -> float:
        """Short, quick and reliable ways first."""
        tries = self.successes + self.failures
        unreliable = (self.failures / tries) * 4 if tries else 0
        return 1 + unreliable + min(self.duration_ms, 10_000) / 5000


def place_from(shown: dict, version: str = "") -> Place:
    """`shown` is what the page script PLACE read."""
    route = route_of(shown["url"])
    dialogs = [normalize_text(text)[:120] for text in shown.get("dialogs") or []]
    tabs = [normalize_text(text)[:80] for text in shown.get("tabs") or []]
    step = normalize_text(shown.get("step") or "")[:80]
    view = sorted((key, value) for key, value in parse_qsl(urlsplit(shown["url"]).query)
                  if key.lower() in VIEW_KEYS and len(value) <= 40)
    controls = sorted({(str(role), control_name(str(name)))
                       for role, name in shown.get("controls") or []})[:MAX_CONTROLS]
    return Place(
        key=digest([route, view, dialogs, tabs, step]), route=route, url=shown["url"],
        title=str(shown.get("title") or "")[:200], heading=str(shown.get("heading") or "")[:200],
        dialogs=dialogs, tabs=tabs, step=step, controls=[list(item) for item in controls],
        content=digest(controls), version=version)


def move_key(source: str, action: Action, role: str, name: str, nth: int, row: bool,
             expected: str) -> str:
    """Two links to the same place are one way, whatever they are called. So are the links of a list
    to its records."""
    kind = route_of(expected)
    return digest([source, action, kind if ":id" in kind else expected] if action == "open_link" else
                  [source, action, role, name, nth, row, expected if action == "open_address" else ""])


@dataclass
class NavigationMemory:
    """What is known from earlier runs, and what this run adds to it."""
    scope: Scope = field(default_factory=Scope)
    places: dict[str, Place] = field(default_factory=dict)
    moves: dict[str, Move] = field(default_factory=dict)
    # Where the browser is now. None when nobody knows.
    here: str | None = START
    seen_now: set[str] = field(default_factory=set)
    trail: list[dict] = field(default_factory=list)
    _changed: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, scope: Scope, places: list[dict], moves: list[dict]) -> "NavigationMemory":
        """Memory of another version of the application is used only after it was checked again."""
        known = {}
        for item in places:
            place = Place.model_validate(item)
            if place.version != scope.version and place.status == "visited":
                place.status = "stale"
            known[place.key] = place
        ways = {}
        for item in moves:
            move = Move.model_validate(item)
            if move.version != scope.version and move.status == "validated":
                move.status, move.reason = "stale", "Seen in another version of the application"
            ways[move.key] = move
        return cls(scope, known, ways)

    # Recording

    def visit(self, place: Place) -> tuple[Place, bool]:
        """Remember a place that is on the screen. The second value says that it looks different
        from what is remembered."""
        before = self.places.get(place.key)
        changed = bool(before and before.content and before.content != place.content)
        if before is None and len(self.places) >= MAX_PLACES:
            return place, False
        place = place.model_copy(update={
            "visits": (before.visits if before else 0) + (place.key not in self.seen_now),
            "status": "visited", "version": self.scope.version})
        self.places[place.key] = place
        self.seen_now.add(place.key)
        self._changed.add(place.key)
        if changed:
            self._forget_ways_from(place)
        return place, changed

    def _forget_ways_from(self, place: Place) -> None:
        """A control that is gone leads nowhere any more."""
        names = {(role, name) for role, name in place.controls}
        for move in self.moves.values():
            if (move.source == place.key and move.status == "validated"
                    and move.action == "open_control"
                    and (move.role, control_name(move.name)) not in names):
                move.status, move.reason = "stale", "The control is no longer on the page"
                self._changed.add(move.key)

    def offer(
        self, source: str, action: Action, *, expected: str = "", role: str = "", name: str = "",
        nth: int = 0, row: bool = False, status: MoveStatus = "pending", reason: str = "",
        effect: Effect = "read", background: str = "",
    ) -> None:
        """Remember something that can be done here and was not done yet, or that must not be done.

        What the page in the `background` of a dialog offers as well is not repeated."""
        if source != background and move_key(
                background, action, role, name, nth, row, expected) in self.moves:
            return
        key = move_key(source, action, role, name, nth, row, expected)
        known = self.moves.get(key)
        if known and (known.status == "validated" or known.status == status):
            return
        if known is None and len(self.moves) >= MAX_MOVES:
            return
        self.moves[key] = Move(
            key=key, source=source, action=action, expected=expected, role=role, name=name[:120],
            nth=nth, row=row, status=status, reason=reason[:300], effect=effect,
            version=self.scope.version, successes=known.successes if known else 0,
            failures=known.failures if known else 0)
        self._changed.add(key)

    def took(
        self, source: str, action: Action, target: str | None, *, expected: str = "",
        role: str = "", name: str = "", nth: int = 0, row: bool = False, reason: str = "",
        duration_ms: int = 0, effect: Effect = "read",
    ) -> Move:
        """Remember what an action really did. Without a target, it failed."""
        key = move_key(source, action, role, name, nth, row, expected)
        known = self.moves.get(key) or Move(
            key=key, source=source, action=action, expected=expected, role=role, name=name[:120],
            nth=nth, row=row, effect=effect)
        worked = target is not None
        tries = known.successes
        move = known.model_copy(update={
            "target": target if worked else known.target, "effect": effect,
            "status": "validated" if worked else "failed", "reason": "" if worked else reason[:300],
            "successes": known.successes + worked, "failures": known.failures + (not worked),
            "duration_ms": round((known.duration_ms * tries + duration_ms) / (tries + 1))
            if worked else known.duration_ms, "version": self.scope.version})
        if key in self.moves or len(self.moves) < MAX_MOVES:
            self.moves[key] = move
            self._changed.add(key)
        self.trail.append({
            "source": self.label(source), "action": action, "name": name[:120] or expected,
            "target": self.label(target),
            "result": "reached" if worked else "failed", "reason": move.reason,
            "duration_ms": duration_ms, "replayable": move.replayable})
        self.here = target if worked else None
        return move

    def lost(self, url: str, reason: str) -> None:
        """An address that worked before does not work any more."""
        route = route_of(url)
        for place in self.places.values():
            if place.route == route and place.status != "stale":
                place.status = "stale"
                self._changed.add(place.key)
        for move in self.moves.values():
            if move.status == "validated" and move.target and (
                    target := self.places.get(move.target)) and target.status == "stale":
                move.status, move.reason = "stale", reason[:300]
                self._changed.add(move.key)

    def label(self, key: str | None) -> str:
        """What a person calls this place."""
        place = self.places.get(key or "")
        if place is None:
            return "Start" if key == START else ""
        inner = [*place.dialogs, *([place.step] if place.step else [])]
        return " › ".join([place.route, *inner])

    # Planning

    def path(self, target: str, source: str | None = None, untried: bool = False) -> list[Move] | None:
        """The cheapest way over moves that worked before. None when there is none.

        With `untried`, links that nobody followed yet count too, at a higher price. Where they lead
        is only expected, so whoever follows one has to look where it led."""
        source = source or self.here
        if source is None:
            return None
        if source == target:
            return []
        ways: dict[str, list[tuple[str, float, Move]]] = {}
        for move in self.moves.values():
            if move.replayable and move.target:
                ways.setdefault(move.source, []).append((move.target, move.cost, move))
            elif untried and move.action == "open_link" and move.status in {"pending", "stale"} and (
                    expected := self.place_at(move.expected)):
                ways.setdefault(move.source, []).append((expected.key, move.cost + 2, move))
        queue: list[tuple[float, int, str, list[Move]]] = [(0.0, 0, source, [])]
        done: set[str] = set()
        count = 0
        while queue:
            cost, _, at, taken = heapq.heappop(queue)
            if at == target:
                return taken
            if at in done or len(taken) >= MAX_STEPS:
                continue
            done.add(at)
            for to, price, move in ways.get(at, []):
                if to not in done:
                    count += 1
                    heapq.heappush(queue, (cost + price, count, to, [*taken, move]))
        return None

    def place_at(self, url: str) -> Place | None:
        """The plain page at this address, with nothing opened on it."""
        route = route_of(url)
        return next((place for place in self.places.values()
                     if place.route == route and not place.dialogs and not place.step
                     and place.status != "stale"), None)

    def visited_before(self, url: str) -> bool:
        """Was it seen in an earlier run of this version? Then other pages come first."""
        route = route_of(url)
        return any(place.route == route and place.status == "visited"
                   and place.key not in self.seen_now for place in self.places.values())

    def unfinished(self) -> list[str]:
        """Addresses that earlier runs knew of. Those that nobody opened yet come first."""
        opened = [place.url for place in self.places.values()
                  if not place.dialogs and ":id" not in place.route]
        routes = {place.route for place in self.places.values()}
        waiting = [move.expected for move in self.moves.values()
                   if move.status == "pending" and move.action == "open_link" and move.expected
                   and route_of(move.expected) not in routes]
        return list(dict.fromkeys([*waiting, *opened]))

    def changes(self) -> dict:
        """Everything new since the last call, ready to be stored."""
        result = {
            "scope": self.scope.model_dump(),
            "places": [self.places[key].model_dump() for key in self._changed if key in self.places],
            "moves": [self.moves[key].model_dump() for key in self._changed if key in self.moves],
            "trail": self.trail,
        }
        self._changed, self.trail = set(), []
        return result
