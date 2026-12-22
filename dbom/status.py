
import grp
import json
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


STATUS_DIR = Path("/run/dbom")
STATUS_FILE = STATUS_DIR / "status.json"

DBOM_GID = grp.getgrnam("dbom").gr_gid

_lock = threading.Lock()

_status = {
    "state": "idle",
    "current_dependency": None,
    "dependency_type": None,
    "vmid": None,
    "operation": None,
    "guest_running": None,
    "service_ready": None,
    "waiting_since": None,
    "last_successful_dependency": None,
    "dependencies": [],
    "message": "DBOM is idle.",
    "updated_at": None,
}


def _timestamp():
    return datetime.now(timezone.utc).isoformat()


def _add_elapsed_time(snapshot):
    waiting_since = snapshot.get("waiting_since")

    if waiting_since is not None:
        snapshot["elapsed_wait_seconds"] = max(
            0,
            int(time.time() - waiting_since),
        )
    else:
        snapshot["elapsed_wait_seconds"] = 0

    return snapshot


def _write_status():
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    os.chown(STATUS_DIR, 0, DBOM_GID)
    os.chmod(STATUS_DIR, 0o750)

    _status["updated_at"] = _timestamp()

    fd, temporary_file = tempfile.mkstemp(
        prefix="status-",
        suffix=".tmp",
        dir=STATUS_DIR,
    )

    try:
        os.fchown(fd, 0, DBOM_GID)
        os.fchmod(fd, 0o640)

        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(_status, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())

        os.replace(temporary_file, STATUS_FILE)

    finally:
        if os.path.exists(temporary_file):
            os.unlink(temporary_file)


def update_status(**changes):
    """Update one or more runtime status fields."""
    with _lock:
        _status.update(changes)
        _write_status()


def initialize_dependencies(config):
    """Create an initial status entry for every configured dependency."""
    dependencies = []

    primary = config.get("primary_dependency")

    if primary:
        dependencies.append({
            "id": "primary",
            "name": primary["name"],
            "dependency_type": "remote",
            "vmid": None,
            "status": "offline",
            "guest_running": None,
            "service_ready": False,
        })

    for index, dependency in enumerate(config["dependencies"]):
        local = dependency["type"] == "local"

        dependencies.append({
            "id": f"dependency-{index}",
            "name": dependency["name"],
            "dependency_type": dependency["type"],
            "vmid": dependency.get("vmid"),
            "status": "offline",
            "guest_running": False if local else None,
            "service_ready": False,
        })

    with _lock:
        _status["dependencies"] = dependencies
        _write_status()


def update_dependency_status(dependency_id, **changes):
    """Update the status of one configured dependency."""
    with _lock:
        for dependency in _status["dependencies"]:
            if dependency["id"] == dependency_id:
                dependency.update(changes)
                break

        _write_status()


def get_status():
    """Return a snapshot of the current process status."""
    with _lock:
        return _add_elapsed_time(dict(_status))


def read_status():
    """Read the persisted runtime status from disk."""
    try:
        with STATUS_FILE.open("r", encoding="utf-8") as file:
            snapshot = json.load(file)

    except FileNotFoundError:
        return None

    return _add_elapsed_time(snapshot)


def reset_status():
    """Reset runtime status when a new boot sequence begins."""
    with _lock:
        _status.update({
            "state": "idle",
            "current_dependency": None,
            "dependency_type": None,
            "vmid": None,
            "operation": None,
            "guest_running": None,
            "service_ready": None,
            "waiting_since": None,
            "last_successful_dependency": None,
            "dependencies": [],
            "message": "DBOM is idle.",
        })

        _write_status()
