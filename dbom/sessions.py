
"""Server-side browser session management."""

import configparser
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path


CONFIG_FILE = Path("/etc/dbom/dbom.conf")


def load_session_lifetime() -> int:
    """Read the session lifetime from DBOM configuration."""

    config = configparser.ConfigParser()

    try:
        config.read(CONFIG_FILE)
        lifetime = config.getint(
            "DBOM",
            "session_lifetime",
            fallback=28800,
        )

    except (configparser.Error, OSError) as exc:
        raise RuntimeError(
            f"Could not read session lifetime: {exc}"
        ) from None

    if lifetime <= 0:
        raise RuntimeError(
            "DBOM session_lifetime must be greater than zero."
        )

    return lifetime


SESSION_LIFETIME = load_session_lifetime()


@dataclass
class Session:
    username: str
    proxmox_ticket: str
    proxmox_csrf_token: str
    dbom_csrf_token: str
    expires_at: float


_sessions: dict[str, Session] = {}
_lock = threading.Lock()


def create_session(
    username: str,
    proxmox_ticket: str,
    csrf_token: str,
) -> tuple[str, Session]:
    """Create a browser session and return its opaque ID."""

    session_id = secrets.token_urlsafe(32)

    session = Session(
        username=username,
        proxmox_ticket=proxmox_ticket,
        proxmox_csrf_token=csrf_token,
        dbom_csrf_token=secrets.token_urlsafe(32),
        expires_at=time.time() + SESSION_LIFETIME,
    )

    with _lock:
        _sessions[session_id] = session

    return session_id, session


def get_session(session_id: str | None) -> Session | None:
    """Retrieve a valid session, removing expired sessions."""

    if not session_id:
        return None

    with _lock:
        session = _sessions.get(session_id)

        if session is None:
            return None

        if session.expires_at <= time.time():
            del _sessions[session_id]
            return None

        return session


def verify_csrf_token(session: Session, token: str | None) -> bool:
    """Verify a browser CSRF token against the session."""

    if not token:
        return False

    return secrets.compare_digest(session.dbom_csrf_token, token)


def delete_session(session_id: str | None) -> None:
    """Invalidate a browser session."""

    if not session_id:
        return

    with _lock:
        _sessions.pop(session_id, None)
