import signal
import time

from .config import load_config
from .guests import validate_local_guests, start_guest
from .healthchecks import wait_until_ready
from .cancellation import (
    StartupCancelled,
    request_cancel,
    reset_cancellation,
    raise_if_cancelled,
)
from .logging import get_logger
from .status import (
    update_status,
    reset_status,
    initialize_dependencies,
    update_dependency_status,
)


logger = get_logger()


def wait_for_dependency(
    name,
    check,
    dependency_id,
    dependency_type=None,
    vmid=None,
):
    """Wait indefinitely for a dependency to become ready."""

    raise_if_cancelled()

    logger.info("Waiting for service readiness: %s", name)

    update_status(
        state="waiting",
        current_dependency=name,
        dependency_type=dependency_type,
        vmid=vmid,
        operation="health_check",
        guest_running=True if dependency_type == "local" else None,
        service_ready=False,
        waiting_since=time.time(),
        message=f"Waiting for {name}.",
    )

    if dependency_type == "local":
        update_dependency_status(
            dependency_id,
            status="running",
            guest_running=True,
            service_ready=False,
        )

    wait_until_ready(check, dependency_name=name)

    raise_if_cancelled()

    logger.info("Service ready: %s", name)

    update_dependency_status(
        dependency_id,
        status="ready",
        guest_running=True if dependency_type == "local" else None,
        service_ready=True,
    )

    update_status(
        state="ready",
        service_ready=True,
        waiting_since=None,
        last_successful_dependency=name,
        operation=None,
        message=f"{name} is ready.",
    )


def process_dependency(dependency, dependency_id):
    """Process one local or remote dependency."""

    raise_if_cancelled()

    name = dependency["name"]
    dependency_type = dependency["type"]

    logger.info("Processing dependency: %s", name)

    if dependency_type == "local":
        guest_type = dependency["guest_type"]
        vmid = dependency["vmid"]

        update_status(
            state="starting",
            current_dependency=name,
            dependency_type=dependency_type,
            vmid=vmid,
            operation="guest_start",
            guest_running=False,
            service_ready=False,
            waiting_since=None,
            message=f"Ensuring {name} is running.",
        )

        logger.info(
            "Ensuring %s guest %s is running: %s",
            guest_type.upper(),
            vmid,
            name,
        )

        start_guest(guest_type, vmid)

        raise_if_cancelled()

        logger.info("Guest running: %s (VMID %s)", name, vmid)

        update_dependency_status(
            dependency_id,
            status="running",
            guest_running=True,
            service_ready=False,
        )

        update_status(
            state="waiting",
            guest_running=True,
            operation="health_check",
            message=f"Guest {name} is running. Checking service readiness.",
        )

    elif dependency_type == "remote":
        update_status(
            state="waiting",
            current_dependency=name,
            dependency_type=dependency_type,
            vmid=None,
            operation="health_check",
            guest_running=None,
            service_ready=False,
            waiting_since=None,
            message=f"Checking remote dependency: {name}.",
        )

    wait_for_dependency(
        name=name,
        check=dependency["check"],
        dependency_id=dependency_id,
        dependency_type=dependency_type,
        vmid=dependency.get("vmid"),
    )


def run(config_path="/etc/dbom.json"):
    """Execute the complete DBOM startup sequence."""

    reset_status()
    reset_cancellation()

    previous_handlers = {}

    def handle_signal(signum, frame):
        request_cancel()

    logger.info("DBOM startup sequence initiated.")

    try:
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, handle_signal)

        raise_if_cancelled()

        loaded_config = load_config(config_path)
        config = loaded_config.data if loaded_config is not None else None

        raise_if_cancelled()

        if config is None:
            logger.info("No configuration found. DBOM inactive.")
            update_status(
                state="idle",
                message="No DBOM configuration. Orchestration inactive.",
            )
            return False

        if not config["enabled"] or not config["dependencies"]:
            logger.info("DBOM disabled or no dependencies configured.")
            update_status(
                state="idle",
                message="DBOM inactive. Normal Proxmox startup applies.",
            )
            return False

        validate_local_guests(config)
        raise_if_cancelled()

        initialize_dependencies(config)

        logger.info("Proxmox guest preflight passed.")

        primary = config.get("primary_dependency")

        if primary:
            logger.info(
                "Checking primary dependency: %s",
                primary["name"],
            )

            wait_for_dependency(
                name=primary["name"],
                check=primary["check"],
                dependency_id="primary",
            )

        for index, dependency in enumerate(config["dependencies"]):
            raise_if_cancelled()

            process_dependency(
                dependency,
                dependency_id=f"dependency-{index}",
            )

        raise_if_cancelled()

        logger.info("All dependencies are ready.")

        update_status(
            state="ready",
            current_dependency=None,
            dependency_type=None,
            vmid=None,
            operation=None,
            guest_running=None,
            service_ready=True,
            waiting_since=None,
            message="All dependencies are ready.",
        )

        return True

    except StartupCancelled:
        logger.info("DBOM startup sequence cancelled.")

        update_status(
            state="cancelled",
            operation=None,
            waiting_since=None,
            message="DBOM startup was cancelled.",
        )

        return False

    except Exception as exc:
        logger.exception("DBOM startup sequence failed: %s", exc)

        update_status(
            state="error",
            operation=None,
            waiting_since=None,
            message=str(exc),
        )

        raise

    finally:
        for signum, previous_handler in previous_handlers.items():
            signal.signal(signum, previous_handler)
