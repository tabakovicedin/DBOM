import subprocess
from pathlib import Path

from .cancellation import raise_if_cancelled, wait_or_cancel
from .validator import ConfigurationError


QEMU_CONFIG_DIR = Path("/etc/pve/qemu-server")
LXC_CONFIG_DIR = Path("/etc/pve/lxc")

POLL_INTERVAL = 2


def read_onboot(config_file):
    """Read the onboot setting from a Proxmox guest configuration."""
    onboot = None

    try:
        with config_file.open("r", encoding="utf-8") as file:
            for line in file:
                line = line.strip()

                if not line or line.startswith("#"):
                    continue

                if ":" not in line:
                    continue

                key, value = line.split(":", 1)

                if key.strip() == "onboot":
                    onboot = value.strip()
                    break

    except OSError as exc:
        raise ConfigurationError(
            f"Cannot read guest configuration {config_file}: {exc}"
        ) from exc

    if onboot is None:
        return False

    if onboot not in ("0", "1"):
        raise ConfigurationError(
            f"Invalid onboot value '{onboot}' in {config_file}"
        )

    return onboot == "1"


def validate_local_guests(config):
    """Verify all locally managed guests against Proxmox configuration."""
    errors = []
    seen_vmids = set()

    for dependency in config.get("dependencies", []):
        if dependency.get("type") != "local":
            continue

        name = dependency.get("name", "Unnamed dependency")
        guest_type = dependency.get("guest_type")
        vmid = dependency.get("vmid")

        if (
            not isinstance(vmid, int)
            or isinstance(vmid, bool)
            or vmid <= 0
        ):
            errors.append(f"{name}: invalid VMID '{vmid}'.")
            continue

        if vmid in seen_vmids:
            errors.append(f"{name}: duplicate local VMID {vmid}.")
            continue

        seen_vmids.add(vmid)

        qemu_config = QEMU_CONFIG_DIR / f"{vmid}.conf"
        lxc_config = LXC_CONFIG_DIR / f"{vmid}.conf"

        qemu_exists = qemu_config.is_file()
        lxc_exists = lxc_config.is_file()

        if qemu_exists and lxc_exists:
            errors.append(
                f"{name}: VMID {vmid} exists as both QEMU and LXC."
            )
            continue

        if guest_type == "qemu":
            if not qemu_exists:
                if lxc_exists:
                    errors.append(
                        f"{name}: VMID {vmid} exists as an LXC, "
                        "but configuration specifies QEMU."
                    )
                else:
                    errors.append(
                        f"{name}: QEMU VMID {vmid} does not exist."
                    )
                continue

            config_file = qemu_config

        elif guest_type == "lxc":
            if not lxc_exists:
                if qemu_exists:
                    errors.append(
                        f"{name}: VMID {vmid} exists as QEMU, "
                        "but configuration specifies LXC."
                    )
                else:
                    errors.append(
                        f"{name}: LXC VMID {vmid} does not exist."
                    )
                continue

            config_file = lxc_config

        else:
            errors.append(
                f"{name}: unsupported guest type '{guest_type}'."
            )
            continue

        try:
            if read_onboot(config_file):
                errors.append(
                    f"{name}: VMID {vmid} has onboot enabled. "
                    "Disable onboot in Proxmox before managing it with DBOM."
                )
        except ConfigurationError as exc:
            errors.append(str(exc))

    if errors:
        raise ConfigurationError(
            "Proxmox guest preflight failed:\n- "
            + "\n- ".join(errors)
        )

    return True


def _run_proxmox_command(command):
    """Run a Proxmox command and report failures clearly."""
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip() or exc.stdout.strip()

        raise RuntimeError(
            f"Proxmox command failed: {' '.join(command)}"
            + (f": {detail}" if detail else "")
        ) from exc

    except OSError as exc:
        raise RuntimeError(
            f"Unable to execute {command[0]}: {exc}"
        ) from exc


def get_guest_status(guest_type, vmid):
    """Return the current Proxmox guest status."""
    if guest_type == "qemu":
        command = ["qm", "status", str(vmid)]
    elif guest_type == "lxc":
        command = ["pct", "status", str(vmid)]
    else:
        raise ValueError(f"Unsupported guest type: {guest_type}")

    output = _run_proxmox_command(command)

    for line in output.splitlines():
        if line.startswith("status:"):
            return line.split(":", 1)[1].strip()

    raise RuntimeError(
        f"Could not determine status of {guest_type} guest {vmid}."
    )


def is_guest_running(guest_type, vmid):
    """Return True if Proxmox reports the guest as running."""
    return get_guest_status(guest_type, vmid) == "running"



def start_guest(guest_type, vmid):
    """
    Ensure a QEMU VM or LXC container is running.

    Returns when Proxmox reports the guest as running.
    Does not check application or network readiness.
    """
    raise_if_cancelled()

    if guest_type == "qemu":
        command = ["qm", "start", str(vmid)]
    elif guest_type == "lxc":
        command = ["pct", "start", str(vmid)]
    else:
        raise ValueError(f"Unsupported guest type: {guest_type}")

    if not is_guest_running(guest_type, vmid):
        raise_if_cancelled()
        _run_proxmox_command(command)

    raise_if_cancelled()

    while not is_guest_running(guest_type, vmid):
        if wait_or_cancel(POLL_INTERVAL):
            raise_if_cancelled()

    return True

