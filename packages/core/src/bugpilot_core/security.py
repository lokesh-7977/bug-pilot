import re
from urllib.parse import urlsplit

from bugpilot_core.config import Settings

SENSITIVE_TEXT = re.compile(
    r"(?i)(authorization|cookie|set-cookie|password|passwd|token|secret|api[_-]?key)"
    r"([\s:=]+)(?:bearer\s+)?[^\s,;]+"
)
# Keys and tokens that can be recognized by their own form.
KNOWN_SECRETS = re.compile(
    r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*|\b(?:sk|pk|rk)[-_][\w-]{16,}|\bgh[pousr]_\w{20,}|"
    r"\bgithub_pat_\w{20,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[\w-]{30,}|\bxox[a-z]-[\w-]{10,}"
)
NAMED_SECRETS = re.compile(
    r"(?i)(\b[\w-]*(?:authorization|cookie|password|passwd|token|secret|api[_-]?key)[\"']?\s*)"
    r"([:=])(\s*[\"']?)([^\s\"',;&]{4,})"
)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
# The computer that runs the containers, as Docker names it.
DOCKER_HOST = "host.docker.internal"
# In ALLOWED_ORIGINS: every site may be tested.
ANY_SITE = "*"


class PolicyError(ValueError):
    pass


class SiteNotFound(ConnectionError):
    pass


def redact_text(value: str, limit: int = 400) -> str:
    value = SENSITIVE_TEXT.sub(lambda match: f"{match.group(1)}{match.group(2)}[REDACTED]", value)
    value = re.sub(r"(?i)bearer\s+[a-z0-9._~+/=-]+", "Bearer [REDACTED]", value)
    return value[:limit]


def hide_secrets(text: str) -> str:
    """Like `redact_text`, for text that people read: “Password: is required” stays as it is."""
    def named(found: re.Match) -> str:
        name, sign, space, value = found.groups()
        if sign == ":" and not any(letter.isdigit() for letter in value):
            return found[0]
        return f"{name}{sign}{space}[REDACTED]"

    text = re.sub(r"(?i)\b(bearer|basic)\s+[a-z0-9._~+/=-]{8,}", r"\1 [REDACTED]", text)
    text = re.sub(r"(://)[^\s/:@]+:[^\s/@]+@", r"\1[REDACTED]@", text)
    return NAMED_SECRETS.sub(named, KNOWN_SECRETS.sub("[REDACTED]", text))


def origin(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise PolicyError("Only HTTP(S) origins are supported")
    if parsed.username or parsed.password:
        raise PolicyError("Credentials in URLs are forbidden")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    return f"{parsed.scheme}://{host}:{port}"


def bare_host(host: str) -> str:
    return host.lower().removeprefix("www.")


def site(url: str) -> tuple[str, int | None]:
    """Sites often move visitors between http and https, or add www. Those are one site."""
    parsed = urlsplit(origin(url))
    return bare_host(parsed.hostname or ""), None if parsed.port in {80, 443} else parsed.port


def service_urls(settings: Settings) -> dict[str, int]:
    return {settings.database_url: 5432, settings.redis_url: 6379, settings.qdrant_url: 6333}


def own_service(host: str, port: int, settings: Settings) -> bool:
    """BugPilot's own stores, by name or through the ports they publish on this computer."""
    for url, default in service_urls(settings).items():
        parsed = urlsplit(url)
        if port == (parsed.port or default) and host in {
            parsed.hostname, *LOOPBACK_HOSTS, DOCKER_HOST
        }:
            return True
    return False


def check_url(url: str, settings: Settings, target: str | None = None) -> None:
    """Without a target, may this site be tested? With one, does the URL belong to that site?"""
    if not settings.trusted_local_mode:
        raise PolicyError("Testing is switched off. Set TRUSTED_LOCAL_MODE=true to allow it")
    if target:
        if site(url) != site(target):
            raise PolicyError("This address is outside the site being tested")
        return
    actual = origin(url)
    if ANY_SITE not in settings.origins and actual not in {origin(u) for u in settings.origins}:
        raise PolicyError("This address is not on the list of sites BugPilot may open")
    parsed = urlsplit(actual)
    if own_service(parsed.hostname or "", parsed.port or 80, settings):
        raise PolicyError("This address belongs to BugPilot's own database, so it cannot be tested")
