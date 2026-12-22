
import ipaddress
import json
import re
from pathlib import Path


class ConfigurationError(Exception):
    pass


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise ConfigurationError(f"Invalid JSON constant: {value}")


def validate_ip(value, path, errors):
    if not isinstance(value, str):
        errors.append(f"{path}: must be an IP address")
        return

    try:
        ipaddress.ip_address(value)
    except ValueError:
        errors.append(f"{path}: invalid IP address '{value}'")


def validate_port(value, path, errors):
    if type(value) is not int or not 1 <= value <= 65535:
        errors.append(f"{path}: port must be an integer between 1 and 65535")


def validate_hostname(value, path, errors):
    if not isinstance(value, str) or not value or len(value) > 253:
        errors.append(f"{path}: invalid hostname")
        return

    hostname = value.rstrip(".")
    labels = hostname.split(".")

    if any(
        not label
        or len(label) > 63
        or not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?", label)
        for label in labels
    ):
        errors.append(f"{path}: invalid hostname '{value}'")


def check_keys(obj, required, allowed, path, errors):
    if not isinstance(obj, dict):
        errors.append(f"{path}: must be an object")
        return False

    for key in required:
        if key not in obj:
            errors.append(f"{path}: missing required field '{key}'")

    for key in obj:
        if key not in allowed:
            errors.append(f"{path}: unsupported field '{key}'")

    return True


def validate_check(check, path, errors):
    if not isinstance(check, dict):
        errors.append(f"{path}: must be an object")
        return

    check_type = check.get("type")

    if check_type == "tcp":
        required = {"type", "ip", "port"}
        allowed = required

    elif check_type == "smb":
        required = {"type", "ip", "port"}
        allowed = required

    elif check_type == "http":
        required = {"type", "ip", "port"}
        allowed = required | {"path", "expected_status", "scheme"}

    elif check_type == "dns":
        required = {"type", "ip", "hostname"}
        allowed = required | {"record_type", "expected_value"}

    else:
        errors.append(f"{path}: unsupported check type '{check_type}'")
        return

    if not check_keys(check, required, allowed, path, errors):
        return

    validate_ip(check.get("ip"), f"{path}.ip", errors)

    if check_type in ("tcp", "smb", "http"):
        validate_port(check.get("port"), f"{path}.port", errors)

    if check_type == "http":
        scheme = check.get("scheme", "http")
        if scheme not in ("http", "https"):
            errors.append(f"{path}.scheme: must be http or https")

        endpoint = check.get("path", "/")
        if not isinstance(endpoint, str) or not endpoint.startswith("/"):
            errors.append(f"{path}.path: must start with '/'")

        status = check.get("expected_status", 200)
        if type(status) is not int or not 100 <= status <= 599:
            errors.append(f"{path}.expected_status: invalid HTTP status")

    if check_type == "dns":
        validate_hostname(
            check.get("hostname"),
            f"{path}.hostname",
            errors
        )

        record_type = check.get("record_type", "A")
        if record_type not in ("A", "AAAA"):
            errors.append(f"{path}.record_type: must be A or AAAA")

        expected = check.get("expected_value")
        if expected is not None and not isinstance(expected, str):
            errors.append(f"{path}.expected_value: must be a string")


def validate_configuration(config):
    errors = []

    root_fields = {
        "schema_version",
        "enabled",
        "primary_dependency",
        "dependencies"
    }

    if not check_keys(
        config,
        {"schema_version", "enabled", "dependencies"},
        root_fields,
        "configuration",
        errors
    ):
        raise ConfigurationError("\n".join(errors))

    if type(config.get("schema_version")) is not int or config["schema_version"] != 1:
        errors.append("schema_version: unsupported version")

    if type(config.get("enabled")) is not bool:
        errors.append("enabled: must be true or false")

    primary = config.get("primary_dependency")

    if primary is not None:
        if check_keys(
            primary,
            {"name", "check"},
            {"name", "check"},
            "primary_dependency",
            errors
        ):
            if not isinstance(primary.get("name"), str) or not primary["name"].strip():
                errors.append("primary_dependency.name: must not be empty")

            validate_check(
                primary.get("check"),
                "primary_dependency.check",
                errors
            )

    dependencies = config.get("dependencies")

    if not isinstance(dependencies, list):
        errors.append("dependencies: must be an array")
        dependencies = []

    seen_vmids = set()

    for index, dependency in enumerate(dependencies):
        path = f"dependencies[{index}]"

        if not isinstance(dependency, dict):
            errors.append(f"{path}: must be an object")
            continue

        dep_type = dependency.get("type")

        if dep_type == "local":
            required = {"name", "type", "guest_type", "vmid", "check"}
            allowed = required

        elif dep_type == "remote":
            required = {"name", "type", "check"}
            allowed = required

        else:
            errors.append(f"{path}.type: must be local or remote")
            continue

        if not check_keys(dependency, required, allowed, path, errors):
            continue

        name = dependency.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{path}.name: must not be empty")

        if dep_type == "local":
            guest_type = dependency.get("guest_type")

            if guest_type not in ("qemu", "lxc"):
                errors.append(f"{path}.guest_type: must be qemu or lxc")

            vmid = dependency.get("vmid")

            if type(vmid) is not int or not 100 <= vmid <= 999999999:
                errors.append(f"{path}.vmid: invalid Proxmox guest ID")
            elif vmid in seen_vmids:
                errors.append(f"{path}.vmid: duplicate local VMID {vmid}")
            else:
                seen_vmids.add(vmid)

        validate_check(
            dependency.get("check"),
            f"{path}.check",
            errors
        )

    if errors:
        raise ConfigurationError("\n".join(errors))

    active = config["enabled"] and bool(dependencies)

    return {
        "valid": True,
        "active": active,
        "dependency_count": len(dependencies),
        "primary_dependency": primary is not None
    }


def load_configuration(filename="/etc/dbom.json"):
    path = Path(filename)

    if not path.exists():
        return None

    try:
        with path.open("r", encoding="utf-8") as file:
            config = json.load(
                file,
                object_pairs_hook=reject_duplicate_keys,
                parse_constant=reject_constant
            )
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise ConfigurationError(f"Cannot read configuration: {exc}")

    return config


def main():
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="DBOM configuration validator")
    parser.add_argument(
        "config",
        nargs="?",
        default="/etc/dbom.json"
    )
    args = parser.parse_args()

    try:
        config = load_configuration(args.config)

        if config is None:
            print("DBOM: No configuration found. Orchestration inactive.")
            return 0

        result = validate_configuration(config)

        print("DBOM: Configuration valid.")
        print(f"Dependencies: {result['dependency_count']}")
        print(f"Primary dependency: {result['primary_dependency']}")
        print(f"Orchestration active: {result['active']}")

        return 0

    except ConfigurationError as exc:
        print(f"DBOM CONFIGURATION ERROR:\n{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
