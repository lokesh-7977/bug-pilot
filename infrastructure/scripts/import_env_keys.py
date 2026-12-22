"""Move the keys of an older .env file into the database, encrypted, and take them out of the file.

Nothing is removed before the database gave back the same key. No key is printed.
"""
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from bugpilot_core import connections
from bugpilot_core.config import Settings
from bugpilot_core.database import Connection, Store
from dotenv import dotenv_values

# Also those that are only settings of a key, and the access token that passwords replaced.
OLD = {
    "API_TOKEN", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_MAX_TOKEN_RATE", "AI_PROVIDER", "AI_MODEL",
    "AI_API_KEY", "AI_BASE_URL", "AI_MAX_TOKEN_RATE", "ALLOW_MODEL_CALLS", "GITHUB_TOKEN",
    "GITHUB_REPOSITORIES", "QDRANT_API_KEY",
}


def found(env: dict[str, str]) -> dict[connections.Name, connections.KeyInput]:
    """What the file sets up completely. Raises ValueError when something is missing or wrong."""
    result: dict[connections.Name, connections.KeyInput] = {}
    provider = env.get("AI_PROVIDER") or "gemini"
    prefix = "AI" if env.get("AI_PROVIDER") else "GEMINI"
    key = env.get(f"{prefix}_API_KEY") or (env.get("GEMINI_API_KEY") if provider == "gemini" else None)
    if key or provider == "ollama":
        rate = env.get(f"{prefix}_MAX_TOKEN_RATE") or env.get("GEMINI_MAX_TOKEN_RATE")
        try:
            price = Decimal(rate) if rate else None
        except InvalidOperation:
            price = None
        result["ai"] = connections.AiInput.model_validate({
            "key": key, "ai_provider": provider,
            "ai_model": env.get(f"{prefix}_MODEL") or "gemini-2.5-flash",
            "ai_base_url": env.get("AI_BASE_URL") or "", "ai_max_token_rate": price,
            "allow_model_calls": (env.get("ALLOW_MODEL_CALLS") or "").lower() in {"1", "true", "yes", "on"},
        })
    if env.get("GITHUB_TOKEN") and env.get("GITHUB_REPOSITORIES"):
        result["github"] = connections.GitHubInput(
            key=env["GITHUB_TOKEN"], github_repositories=env["GITHUB_REPOSITORIES"])
    if env.get("QDRANT_API_KEY"):
        result["qdrant"] = connections.QdrantInput(key=env["QDRANT_API_KEY"])
    return result


def without_old(text: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True)
                   if not (match := re.match(r"\s*(?:export\s+)?([A-Z_]+)\s*=", line))
                   or match[1] not in OLD)


def move(path: Path, store: Store, settings: Settings) -> list[str]:
    env = {name: value for name, value in dotenv_values(path).items() if value}
    wanted = found(env)
    keys = {body.key for body in wanted.values()}
    if left := [name for name in ("GEMINI_API_KEY", "AI_API_KEY", "GITHUB_TOKEN", "QDRANT_API_KEY")
                if env.get(name) and env[name] not in keys]:
        raise ValueError(f"BugPilot does not use {', '.join(left)} from this file, so nothing was "
                         "changed. Delete the line, or enter the key under Integrations")
    with store.session.begin() as session:
        for name, body in wanted.items():
            if session.get(Connection, name):
                raise ValueError(f"A key for {name} is already saved in the dashboard")
            connections.save(session, settings, name, body, "the .env file")
    stored = connections.apply(store, settings)
    for name, body in wanted.items():
        if (getattr(stored, connections.SECRETS[name]) or None) != body.key:
            raise ValueError(f"The key for {name} could not be read back. The file was not changed")
    # As bytes, because the line endings must stay as they are.
    path.write_bytes(without_old(path.read_bytes().decode("utf-8")).encode("utf-8"))
    return list(wanted)


if __name__ == "__main__":
    environment = Settings()
    database = Store(environment.database_url)
    try:
        names = move(Path(".env"), database, environment)
    except (ValueError, OSError) as exc:
        # The text of a validation error may quote what was entered, so only its kind is shown.
        print(str(exc) if type(exc) is ValueError else type(exc).__name__, file=sys.stderr)
        sys.exit(1)
    print(f"Moved into the database: {', '.join(names) or 'nothing'}. The old lines are gone from .env.")
