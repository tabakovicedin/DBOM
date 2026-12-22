"""Client for the privileged DBOM configuration writer."""

import json
import socket

SOCKET_PATH = "/run/dbom-config.sock"
MAX_RESPONSE_SIZE = 65536


class ConfigWriterError(Exception):
    """Raised when the privileged configuration writer fails."""


def save_config(config):
    """Request an atomic configuration save."""

    request = {
        "action": "save_config",
        "config": config,
    }

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(10)
            connection.connect(SOCKET_PATH)

            payload = (
                json.dumps(request, separators=(",", ":")) + "\n"
            ).encode("utf-8")

            connection.sendall(payload)

            response = bytearray()

            while len(response) <= MAX_RESPONSE_SIZE:
                chunk = connection.recv(4096)

                if not chunk:
                    break

                response.extend(chunk)

                if b"\n" in chunk:
                    break

            if not response or len(response) > MAX_RESPONSE_SIZE:
                raise ConfigWriterError("Invalid response from configuration writer.")

            result = json.loads(response.split(b"\n", 1)[0].decode("utf-8"))

    except ConfigWriterError:
        raise
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ConfigWriterError(
            f"Unable to communicate with configuration writer: {exc}"
        ) from None

    if not isinstance(result, dict) or not result.get("success"):
        message = result.get("message", "Unknown configuration writer error.")
        raise ConfigWriterError(message)

    return result
