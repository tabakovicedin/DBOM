#!/opt/dbom/venv/bin/python3

import grp
import json
import os
import pwd
import socket
import socketserver
import struct
import tempfile
import sys

SOCKET_PATH = "/run/dbom-config.sock"
CONFIG_PATH = "/etc/dbom.json"
MAX_REQUEST_SIZE = 1024 * 1024

DBOM_UID = pwd.getpwnam("dbom").pw_uid
DBOM_GID = grp.getgrnam("dbom").gr_gid

sys.path.insert(0, "/opt/dbom")
from dbom.validator import validate_configuration


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def save_configuration(config):
    if not isinstance(config, dict):
        raise ValueError("Configuration must be a JSON object.")
    validation = validate_configuration(config)
    if not isinstance(validation, dict) or not validation.get("valid"):
        raise ValueError("Configuration validation failed.")

    directory = os.path.dirname(CONFIG_PATH)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory,
            prefix=".dbom.json.", delete=False,
        ) as temporary:
            temporary_path = temporary.name
            os.fchown(temporary.fileno(), 0, DBOM_GID)
            os.fchmod(temporary.fileno(), 0o640)
            json.dump(config, temporary, indent=2)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, CONFIG_PATH)
        temporary_path = None
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


class RequestHandler(socketserver.StreamRequestHandler):
    def handle(self):
        credentials = self.request.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
        _, peer_uid, _ = struct.unpack("3i", credentials)
        if peer_uid != DBOM_UID:
            self.respond(False, "Unauthorized client.")
            return
        try:
            raw = self.rfile.readline(MAX_REQUEST_SIZE + 1)
            if not raw or len(raw) > MAX_REQUEST_SIZE:
                raise ValueError("Request is empty or too large.")
            request = json.loads(raw.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
            if not isinstance(request, dict) or set(request) != {"action", "config"}:
                raise ValueError("Invalid request.")
            if request["action"] != "save_config":
                raise ValueError("Unsupported operation.")
            save_configuration(request["config"])
            self.respond(True, "Configuration saved.")
        except Exception as exc:
            self.respond(False, str(exc))

    def respond(self, success, message):
        self.wfile.write((json.dumps({"success": success, "message": message}) + "\n").encode())


class DBOMServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


if os.path.exists(SOCKET_PATH):
    os.unlink(SOCKET_PATH)
with DBOMServer(SOCKET_PATH, RequestHandler) as server:
    os.chown(SOCKET_PATH, 0, DBOM_GID)
    os.chmod(SOCKET_PATH, 0o660)
    server.serve_forever()
