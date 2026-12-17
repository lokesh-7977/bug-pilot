"""Encrypted, project-scoped Playwright storage state."""
import json
import os
import re
import tempfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken

from bugpilot_core.config import Settings
from bugpilot_core.security import bare_host, site

MAX_STATE_BYTES = 1_000_000
ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")


def state_cipher(settings: Settings) -> Fernet:
    if not settings.session_state_encryption_key:
        raise ValueError("Session state encryption is not configured")
    try:
        return Fernet(settings.session_state_encryption_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError("Session state encryption key is invalid") from exc


def _validate_ids(project_id: str, reference: str) -> None:
    try:
        valid_project_id = str(UUID(project_id)) == project_id
    except ValueError:
        valid_project_id = False
    if not valid_project_id or not ID_PATTERN.fullmatch(reference):
        raise ValueError("Invalid project or session reference")


def _same_company(host: str, other: str) -> bool:
    """erp.example.com and login.example.com, when a person went through both to sign in."""
    names = not host.rsplit(".", 1)[-1].isdigit()  # Not for addresses such as 10.0.0.1.
    return names and len(host.split(".")) > 2 and host.split(".")[-2:] == other.split(".")[-2:]


def _validate_state(project_url: str, state: dict) -> dict:
    if set(state) - {"cookies", "origins", "hosts"}:
        raise ValueError("Storage state may contain only cookies and origins")
    cookies, origins = state.get("cookies", []), state.get("origins", [])
    if not isinstance(cookies, list) or len(cookies) > 1000:
        raise ValueError("Storage state contains too many or invalid cookies")
    if not isinstance(origins, list) or len(origins) > 100:
        raise ValueError("Storage state contains too many or invalid origins")

    # A saved browser session also holds cookies of embedded services. Keep only this site's.
    host = bare_host(urlsplit(project_url).hostname or "")
    hosts = [item for item in state.get("hosts") or []
             if isinstance(item, str) and _same_company(host, item)]
    kept_cookies, kept_origins = [], []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            raise ValueError("Invalid cookie entry")
        domain = cookie.get("domain")
        if not isinstance(domain, str):
            raise ValueError("Cookie domain is required")
        domain = bare_host(domain.lstrip("."))
        if not any(domain == one or domain.endswith(f".{one}") or one.endswith(f".{domain}")
                   for one in (host, *hosts)):
            continue
        if not isinstance(cookie.get("name"), str) or not isinstance(cookie.get("value"), str):
            raise ValueError("Cookie name and value must be strings")
        same_site = cookie.get("sameSite", "Lax")
        if not isinstance(same_site, str) or same_site not in {"Strict", "Lax", "None"}:
            raise ValueError("Invalid cookie SameSite value")
        kept_cookies.append(cookie)

    for entry in origins:
        if not isinstance(entry, dict) or not isinstance(entry.get("origin"), str):
            raise ValueError("Invalid local storage entry")
        try:
            if site(entry["origin"]) != site(project_url):
                continue
        except ValueError:
            continue
        items = entry.get("localStorage", [])
        if not isinstance(items, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not isinstance(item.get("value"), str)
            for item in items
        ):
            raise ValueError("Invalid local storage entry")
        kept_origins.append(entry)
    if not kept_cookies and not kept_origins:
        raise ValueError(f"This file holds no login for {host}")
    return {"cookies": kept_cookies, "origins": kept_origins} | ({"hosts": hosts} if hosts else {})


def _path(settings: Settings, project_id: str, reference: str) -> Path:
    _validate_ids(project_id, reference)
    root = settings.session_state_dir.resolve()
    path = (root / f"{project_id}-{reference}.enc").resolve()
    if path.parent != root:
        raise ValueError("Invalid session state path")
    return path


def save_storage_state(
    settings: Settings, project_id: str, project_url: str, state: dict,
    hosts: Iterable[str] = (),
) -> str:
    """`hosts` are addresses that a person went through while signing in. An uploaded file has none."""
    state = {**{key: value for key, value in state.items() if key != "hosts"},
             **({"hosts": sorted(hosts)} if hosts else {})}
    encoded = json.dumps(state, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_STATE_BYTES:
        raise ValueError(f"Storage state exceeds {MAX_STATE_BYTES} bytes")
    normalized = _validate_state(project_url, state)
    reference = uuid4().hex
    path = _path(settings, project_id, reference)
    path.parent.mkdir(parents=True, exist_ok=True)
    encrypted = state_cipher(settings).encrypt(
        json.dumps(normalized, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".session-", delete=False) as temp:
            temp_name = temp.name
            temp.write(encrypted)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_name, path)
        if os.name != "nt":
            path.chmod(0o600)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
    return reference


def load_storage_state(
    settings: Settings, project_id: str, reference: str, project_url: str
) -> dict:
    path = _path(settings, project_id, reference)
    if not path.is_file():
        raise ValueError("Authorized browser session was not found")
    try:
        data = state_cipher(settings).decrypt(path.read_bytes())
        state = json.loads(data)
    except (InvalidToken, OSError, json.JSONDecodeError) as exc:
        raise ValueError("Authorized browser session could not be loaded") from exc
    if not isinstance(state, dict):
        raise ValueError("Authorized browser session is invalid")
    state = _validate_state(project_url, state)
    return {key: state[key] for key in ("cookies", "origins")}


def list_storage_states(settings: Settings, project_id: str) -> list[tuple[str, datetime]]:
    """References and creation times only, newest first. Nothing is decrypted."""
    root = settings.session_state_dir.resolve()
    found = [
        (reference, datetime.fromtimestamp(path.stat().st_mtime, UTC))
        for path in root.glob("*.enc")
        if path.stem.startswith(f"{project_id}-")
        and ID_PATTERN.fullmatch(reference := path.stem.removeprefix(f"{project_id}-"))
    ]
    return sorted(found, key=lambda item: item[1], reverse=True)


def delete_storage_state(settings: Settings, project_id: str, reference: str) -> bool:
    path = _path(settings, project_id, reference)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def storage_state_exists(settings: Settings, project_id: str, reference: str) -> bool:
    return _path(settings, project_id, reference).is_file()
