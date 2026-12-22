
from .tcp import check_tcp
from .http import check_http
from .smb import check_smb
from .dns import check_dns
from .warnings import make_unavailable_callback


def wait_until_ready(check, dependency_name="Unnamed dependency"):
    """
    Dispatch a health check and wait until the service is ready.

    Each checker handles its own indefinite retry loop.
    Unavailability is reported through a warning callback.
    """
    check_type = check["type"]

    on_unavailable = make_unavailable_callback(
        dependency_name,
        check,
    )

    if check_type == "tcp":
        return check_tcp(
            ip=check["ip"],
            port=check["port"],
            on_unavailable=on_unavailable,
        )

    if check_type == "http":
        return check_http(
            ip=check["ip"],
            port=check["port"],
            path=check.get("path", "/"),
            scheme=check.get("scheme", "http"),
            expected_status=check.get("expected_status", 200),
            on_unavailable=on_unavailable,
        )

    if check_type == "smb":
        return check_smb(
            ip=check["ip"],
            port=check.get("port", 445),
            on_unavailable=on_unavailable,
        )

    if check_type == "dns":
        return check_dns(
            ip=check["ip"],
            hostname=check["hostname"],
            record_type=check.get("record_type", "A"),
            expected_value=check.get("expected_value"),
            on_unavailable=on_unavailable,
        )

    raise ValueError(f"Unsupported health check type: {check_type}")
