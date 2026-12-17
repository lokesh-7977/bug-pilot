"""Employee management: sign-in, roles, search, records, requests. Drawn in the browser."""
import re

from bugpilot_evals.apps.base import App, Request, Response, page

NAMES = [
    ("Maria Gomez", "Sales", 4200), ("Maria Olsen", "Finance", 5100), ("Liam O'Connor", "Sales", 3900),
    ("Chen Wei", "Support", 3600), ("Aisha Khan", "Finance", 12100), ("Jonas Berg", "Support", 3400),
    ("Priya Nair", "Sales", 4700), ("Tom Baker", "Support", 950), ("Elif Demir", "Finance", 5600),
    ("Noah Klein", "Sales", 4100), ("Zoë Martin", "Support", 3300), ("Omar Haddad", "Finance", 5900),
    ("Sofia Rossi", "Sales", 4400), ("Lars Holm", "Support", 3500),
]
MANAGERS = {"Sales": ["Maria Gomez", "Priya Nair"], "Finance": ["Aisha Khan"], "Support": ["Jonas Berg"]}
PAGES = re.compile(r"/(dashboard|employees(/[\w-]+)?|departments|leave(/new)?|reports)?")


class Staff(App):
    name = "staff"
    title = "Staff"
    DEFECTS = {
        "search-case": "The search finds nothing when the letters are typed in another case",
        "search-trim": "Spaces around the search text are not ignored",
        "search-clear": "The full list does not come back after the search is cleared",
        "search-race": "An old, slow answer replaces the newest search result",
        "search-empty-state": "A search without results shows no message",
        "search-quote": "An apostrophe in the search causes a server error",
        "filter-ignored": "The department filter has no effect",
        "sort-wrong": "Salaries are sorted as text instead of as numbers",
        "page-overlap": "The second page repeats the last record of the first one",
        "required-name": "An employee without a name is accepted",
        "email-format": "A malformed email address is accepted",
        "salary-limit": "A salary below the lower limit is accepted",
        "long-text-crash": "Special characters in the name cause a server error",
        "not-saved": "The page reports success although the department was not stored",
        "duplicate-code": "Two employees can have the same code",
        "false-success": "The page reports success although the server could not be reached",
        "date-order": "A leave request may end before it starts",
        "role-check": "An employee may read salaries, which are only for HR",
        "broken-button": "The totals button causes an exception",
        "missing-label": "The title field of the reports page has no name",
        "faint-text": "The note on the reports page has too little contrast",
        "wide-page": "The reports page is wider than a phone",
        "dead-link": "The link to older reports leads nowhere",
    }
    USERS = {"hr": ("HR Person", "HR", "synthetic-hr-pass"),
             "worker": ("Worker Person", "Employee", "synthetic-worker-pass")}

    def seed(self) -> dict:
        return {
            "employees": [{"id": f"e{number}", "name": name, "code": f"EMP{number:03}",
                           "email": f"e{number}@example.com", "department": department,
                           "manager": MANAGERS[department][0], "salary": salary, "role": "Employee"}
                          for number, (name, department, salary) in enumerate(NAMES, 1)],
            "departments": [{"id": name.lower(), "name": name, "code": name[:3].upper()}
                            for name in MANAGERS],
            "locations": [{"id": "o1", "name": "Hamburg"}, {"id": "o2", "name": "Chennai"}],
            "leave": [{"id": "l1", "reason": "Family visit", "from": "2030-02-01", "to": "2030-02-03"}],
        }

    def answer(self, request: Request) -> Response:
        path, method = request.path, request.method
        if not path.startswith("/api/"):
            if not PAGES.fullmatch(path.rstrip("/") or "/"):
                return Response(404, "<!doctype html><title>Not found</title><h1>Not found</h1>",
                                "text/html")
            return page(self.title, "staff.js", {
                "version": self.version,
                "title": self.title, "login": bool(self.options.get("login")),
                "defects": sorted(self.defects), "departments": list(MANAGERS)})
        if path == "/api/sign-in" and method == "POST":
            user = self.USERS.get(str(request.body.get("user")))
            if not user or user[2] != request.body.get("password"):
                return Response(401, {"error": "Wrong user name or password"})
            return Response(200, {"name": user[0]}, headers={
                "Set-Cookie": f"staff={request.body['user']}; Path=/; HttpOnly; SameSite=Lax"})
        role = "HR"
        if self.options.get("login"):
            user = self.USERS.get(request.cookies.get("staff", ""))
            if not user:
                return Response(401, {"error": "Sign in first"})
            role = user[1]
            if path == "/api/me":
                return Response(200, {"name": user[0], "role": role})
        if path == "/api/managers":
            return Response(200, {"items": MANAGERS.get(request.query.get("department", ""), [])},
                            delay=0.3)
        if path == "/api/salaries" and method == "GET":
            if role != "HR" and not self.has("role-check"):
                return Response(403, {"error": "Only HR may see salaries"})
            return Response(200, {"items": [{"id": item["id"], "salary": item["salary"]}
                                            for item in self.data["employees"]]})
        table, _, record = path.removeprefix("/api/").partition("/")
        if table not in self.data:
            return Response(404, {"error": "Unknown address"})
        if record:
            return self._record(table, record, request)
        if method == "GET":
            return self._list(table, request.query)
        if method == "POST":
            return self._create(table, request.body)
        return Response(405, {"error": "Method not allowed"})

    def _record(self, table: str, record: str, request: Request) -> Response:
        item = next((item for item in self.data[table] if item["id"] == record), None)
        if item is None:
            return Response(404, {"error": "Not found"})
        if request.method == "GET":
            return Response(200, item)
        if request.method == "PATCH":
            self.changed("update", table, record)
            item.update({key: value for key, value in request.body.items() if key in item})
            return Response(200, item)
        return Response(405, {"error": "Method not allowed"})

    def _list(self, table: str, query: dict[str, str]) -> Response:
        items, search = list(self.data[table]), query.get("search", "")
        if "'" in search and self.has("search-quote"):
            return Response(500, {"error": "SQL syntax error near '"})
        if search:
            wanted = search if self.has("search-trim") else search.strip()
            fold = str if self.has("search-case") else str.casefold
            items = [item for item in items if any(
                fold(wanted) in fold(str(value)) for key, value in item.items() if key != "id")]
        department = query.get("department")
        if department and not self.has("filter-ignored"):
            items = [item for item in items if item.get("department") == department]
        if sort := query.get("sort"):
            as_text = self.has("sort-wrong") or sort != "salary"
            items.sort(key=lambda item: str(item.get(sort)).casefold() if as_text else item[sort],
                       reverse=query.get("dir") == "desc")
        size = min(int(query.get("size") or 10), 50)
        first = (int(query.get("page") or 1) - 1) * size
        if first and self.has("page-overlap"):
            first -= 1
        # A short text matches more, so the application needs longer for it.
        delay = 0.7 if self.has("search-race") and 0 < len(search) < 4 else 0.02
        return Response(200, {"items": items[first:first + size], "total": len(items)}, delay=delay)

    def _create(self, table: str, body: dict) -> Response:
        value = {key: str(item).strip() for key, item in body.items() if item is not None}
        errors: dict[str, str] = {}
        if table == "employees":
            if "'" in value.get("name", "") and self.has("long-text-crash"):
                return Response(500, {"error": "Internal error"})
            if not value.get("name") and not self.has("required-name"):
                errors["name"] = "Full name is required"
            code = value.get("code", "")
            if not re.fullmatch(r"[A-Z0-9_]{3,12}", code):
                errors["code"] = ("Employee code is required" if not code else
                                  "Use uppercase letters, numbers, and underscores only, at most 12")
            elif not self.has("duplicate-code") and any(
                    item["code"] == code for item in self.data["employees"]):
                errors["code"] = "This code already exists"
            if (not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]+", value.get("email", ""))
                    and not (self.has("email-format") and value.get("email"))):
                errors["email"] = "Enter a valid email address"
            if not value.get("department"):
                errors["department"] = "Department is required"
            if not value.get("manager"):
                errors["manager"] = "Manager is required"
            salary = value.get("salary", "")
            if not re.fullmatch(r"-?\d+(\.\d+)?", salary):
                errors["salary"] = "Monthly salary is required"
            elif float(salary) < 1 and not self.has("salary-limit"):
                errors["salary"] = "Monthly salary must be at least 1"
            elif float(salary) > 100000:
                errors["salary"] = "Monthly salary must be at most 100000"
            wanted = ("name", "code", "email", "department", "manager", "contract", "salary")
        elif table == "departments":
            if not value.get("name"):
                errors["name"] = "Name is required"
            if not re.fullmatch(r"[A-Z]{3}", value.get("code", "")):
                errors["code"] = "Code must be exactly 3 letters (e.g. HRD)"
            wanted = ("name", "code")
            if not errors and self.has("not-saved"):
                return Response(201, {"id": "lost", **value})
        elif table == "locations":
            if not value.get("name"):
                errors["name"] = "Location is required"
            wanted = ("name",)
        else:
            for key, name in (("reason", "Reason"), ("from", "First day"), ("to", "Last day")):
                if not value.get(key):
                    errors[key] = f"{name} is required"
            if not errors and value["to"] < value["from"] and not self.has("date-order"):
                errors["to"] = "The last day must be after the first day"
            if value.get("days") and not 1 <= float(value["days"]) <= 30:
                errors["days"] = "Working days must be between 1 and 30"
            wanted = ("reason", "from", "to", "place", "days")
        if errors:
            return Response(422, {"errors": errors})
        record: dict[str, object] = {"id": f"{table[0]}{len(self.data[table]) + 1}",
                                     **{key: value.get(key, "") for key in wanted}}
        if table == "employees":
            record["salary"], record["role"] = float(value["salary"]), "Employee"
        self.data[table].append(record)
        self.changed("create", table, record)
        return Response(201, record)
