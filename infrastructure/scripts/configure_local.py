"""Create missing local configuration without overwriting user settings or printing secrets."""

import base64
import secrets
from pathlib import Path

template = Path(".env.example").read_text(encoding="utf-8")
try:
    with Path(".env").open("x", encoding="utf-8") as config:
        session_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
        config.write(
            template.replace("API_TOKEN=\n", f"API_TOKEN={secrets.token_urlsafe(32)}\n", 1).replace(
                "SESSION_STATE_ENCRYPTION_KEY=\n",
                f"SESSION_STATE_ENCRYPTION_KEY={session_key}\n", 1,
            )
        )
    print("Created .env with generated local secrets; model calls remain disabled.")
except FileExistsError:
    print("Existing .env preserved.")
