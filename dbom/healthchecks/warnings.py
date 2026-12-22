
"""Health-check warning reporting."""

from ..logging import get_logger


logger = get_logger()


def make_unavailable_callback(name, check):
    """Create a callback that logs only the first unavailable result."""

    warned = False

    check_type = check["type"]

    if check_type == "tcp":
        target = f'{check["ip"]}:{check["port"]}'

    elif check_type == "http":
        scheme = check.get("scheme", "http")
        path = check.get("path", "/")
        target = f'{scheme}://{check["ip"]}:{check["port"]}{path}'

    elif check_type == "smb":
        target = f'{check["ip"]}:{check.get("port", 445)}'

    elif check_type == "dns":
        target = (
            f'{check["hostname"]} via '
            f'{check["ip"]} ({check.get("record_type", "A")})'
        )

    else:
        target = "unknown target"

    def report():
        nonlocal warned

        if warned:
            return

        warned = True

        logger.warning(
            "Dependency '%s' is not yet available at %s. "
            "DBOM will continue waiting.",
            name,
            target,
        )

    return report
