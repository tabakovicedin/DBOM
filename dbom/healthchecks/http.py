"""HTTP/HTTPS service readiness check."""

import http.client
import ssl

from dbom.cancellation import raise_if_cancelled, wait_or_cancel


def check_http(
    ip,
    port,
    path="/",
    scheme="http",
    expected_status=200,
    interval=2,
    on_unavailable=None,
):
    while True:
        raise_if_cancelled()

        connection = None
        unavailable = False

        try:
            if scheme == "https":
                connection = http.client.HTTPSConnection(
                    ip,
                    port,
                    timeout=1,
                    context=ssl.create_default_context(),
                )
            else:
                connection = http.client.HTTPConnection(
                    ip,
                    port,
                    timeout=1,
                )

            connection.request("GET", path)
            response = connection.getresponse()

            if response.status == expected_status:
                return True

            unavailable = True

        except (OSError, http.client.HTTPException, TimeoutError):
            unavailable = True

        finally:
            if connection is not None:
                connection.close()

        if unavailable and on_unavailable is not None:
            on_unavailable()

        if wait_or_cancel(interval):
            raise_if_cancelled()
