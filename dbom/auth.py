
"""Proxmox VE authentication."""

import configparser
import json
import urllib.error
import urllib.parse
import urllib.request

from pathlib import Path


CONFIG_FILE = Path("/etc/dbom/dbom.conf")


class ProxmoxAuthError(Exception):
    """Raised when Proxmox authentication fails."""


def get_proxmox_api() -> str:
    """Read the Proxmox API URL from DBOM configuration."""

    config = configparser.ConfigParser()

    try:
        if not config.read(CONFIG_FILE):
            raise ProxmoxAuthError(
                f"DBOM configuration not found: {CONFIG_FILE}"
            )

        api_url = config.get("DBOM", "proxmox_api").strip().rstrip("/")

        parsed = urllib.parse.urlparse(api_url)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.query
            or parsed.fragment
        ):
            raise ProxmoxAuthError(
                "Invalid Proxmox API URL in DBOM configuration."
            )

        return api_url

    except (configparser.Error, OSError) as exc:
        raise ProxmoxAuthError(
            f"Could not read Proxmox API configuration: {exc}"
        ) from None


def authenticate(username: str, password: str, realm: str = "pam") -> dict:
    """Authenticate against Proxmox and return the ticket response."""

    url = f"{get_proxmox_api()}/access/ticket"

    data = urllib.parse.urlencode({
        "username": f"{username}@{realm}",
        "password": password,
    }).encode()

    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            result = json.loads(response.read())

    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise ProxmoxAuthError(
                "Invalid username or password."
            ) from None

        raise ProxmoxAuthError(
            f"Proxmox returned HTTP {exc.code}."
        ) from None

    except urllib.error.URLError:
        raise ProxmoxAuthError(
            "Could not connect to the Proxmox server."
        ) from None

    except (TimeoutError, OSError):
        raise ProxmoxAuthError(
            "A network error occurred while contacting Proxmox."
        ) from None

    except json.JSONDecodeError:
        raise ProxmoxAuthError(
            "Proxmox returned an invalid response."
        ) from None

    if not isinstance(result, dict) or "data" not in result:
        raise ProxmoxAuthError("Unexpected response from Proxmox.")

    ticket_data = result["data"]

    if not isinstance(ticket_data, dict):
        raise ProxmoxAuthError("Invalid authentication response.")

    if not ticket_data.get("ticket") or not ticket_data.get("CSRFPreventionToken"):
        raise ProxmoxAuthError("Proxmox did not return valid authentication tokens.")

    return ticket_data


def get_permissions(ticket: str) -> dict:
    """Retrieve effective permissions at the Proxmox root path."""

    params = urllib.parse.urlencode({"path": "/"})
    url = f"{get_proxmox_api()}/access/permissions?{params}"

    request = urllib.request.Request(
        url,
        headers={
            "Cookie": f"PVEAuthCookie={ticket}",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            result = json.loads(response.read())

    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise ProxmoxAuthError("Authentication ticket is invalid or expired.") from None

        raise ProxmoxAuthError(
            f"Proxmox returned HTTP {exc.code} while retrieving permissions."
        ) from None

    except urllib.error.URLError:
        raise ProxmoxAuthError(
            "Could not connect to the Proxmox server."
        ) from None

    except (TimeoutError, OSError):
        raise ProxmoxAuthError(
            "A network error occurred while retrieving permissions."
        ) from None

    except json.JSONDecodeError:
        raise ProxmoxAuthError(
            "Proxmox returned an invalid permissions response."
        ) from None

    if not isinstance(result, dict) or not isinstance(result.get("data"), dict):
        raise ProxmoxAuthError("Unexpected permissions response from Proxmox.")

    return result["data"]


REQUIRED_PRIVILEGES = {
    "Sys.Audit",
    "Sys.Modify",
    "VM.Audit",
    "VM.PowerMgmt",
}


def is_authorized(ticket: str) -> bool:
    """Check whether the user has the required DBOM privileges at root."""

    permissions = get_permissions(ticket)
    root_permissions = permissions.get("/", {})

    return all(
        root_permissions.get(privilege) == 1
        for privilege in REQUIRED_PRIVILEGES
    )
