"""TCP service readiness check."""

import socket

from dbom.cancellation import raise_if_cancelled, wait_or_cancel


def check_tcp(ip, port, interval=2, on_unavailable=None):
    while True:
        raise_if_cancelled()

        try:
            with socket.create_connection((ip, port), timeout=1):
                return True
        except (OSError, TimeoutError):
            if on_unavailable is not None:
                on_unavailable()

        if wait_or_cancel(interval):
            raise_if_cancelled()
