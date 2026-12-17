"""Disposable loopback services with an independent in-process change journal."""
import secrets

from bugpilot_evals.apps.base import App, Request, Response


class Shop(App):
    name = "shop"
    DEFECTS = {"oversell": "Accept an order exceeding stock"}

    def seed(self) -> dict:
        return {"stock": 5, "orders": []}

    def answer(self, request: Request) -> Response:
        if request.path != "/orders":
            return Response(404)
        if request.method == "GET":
            return Response(200, self.data["orders"])
        if request.method != "POST":
            return Response(405)
        qty = request.body.get("quantity")
        if type(qty) is not int or qty < 1:
            return Response(422)
        if qty > self.data["stock"] and not self.has("oversell"):
            return Response(409)
        order = {"quantity": qty, "total_cents": qty*125}
        self.data["stock"] -= qty
        self.data["orders"].append(order)
        self.changed("create", "orders", order)
        return Response(201, order)


class Workspace(App):
    name = "saas"
    DEFECTS = {"expired": "Logout leaves the session usable"}

    def seed(self) -> dict:
        self.sessions: set[str] = set()
        self.invitation = secrets.token_urlsafe()
        return {"projects": []}

    def answer(self, request: Request) -> Response:
        if request.path == "/join" and request.method == "POST":
            if not self.invitation or request.body.get("invite") != self.invitation:
                return Response(403)
            self.invitation = ""
            session = secrets.token_urlsafe()
            self.sessions.add(session)
            return Response(200, headers={"Set-Cookie": f"sid={session}; Path=/; HttpOnly; SameSite=Strict"})
        sid = request.cookies.get("sid", "")
        if sid not in self.sessions:
            return Response(401)
        if request.path == "/logout" and request.method == "POST":
            if not self.has("expired"):
                self.sessions.remove(sid)
            return Response(204)
        if request.path != "/projects":
            return Response(404)
        if request.method == "GET":
            return Response(200, self.data["projects"])
        if request.method != "POST":
            return Response(405)
        name = request.body.get("name")
        if not isinstance(name, str) or not name.strip():
            return Response(422)
        self.data["projects"].append(name)
        self.changed("create", "projects", name)
        return Response(201, {"name": name})


class Directory(App):
    name = "api"
    DEFECTS = {"duplicate": "Accept duplicate external identifiers"}

    def seed(self) -> dict:
        return {"entries": ["original"]}

    def answer(self, request: Request) -> Response:
        if request.path != "/entries":
            return Response(404)
        if request.method == "GET":
            return Response(200, self.data["entries"])
        if request.method != "POST":
            return Response(405)
        value = request.body.get("id")
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 32:
            return Response(422)
        if value in self.data["entries"] and not self.has("duplicate"):
            return Response(409)
        self.data["entries"].append(value)
        self.changed("create", "entries", value)
        return Response(201, {"id": value})
