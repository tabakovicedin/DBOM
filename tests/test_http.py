
import unittest
from unittest.mock import MagicMock, patch

from dbom.cancellation import reset_cancellation
from dbom.healthchecks.http import check_http


class TestHTTPHealthCheck(unittest.TestCase):

    def setUp(self):
        reset_cancellation()

    @patch("dbom.healthchecks.http.http.client.HTTPConnection")
    def test_successful_response(self, connection_class):
        connection = MagicMock()
        response = MagicMock()
        response.status = 200

        connection.getresponse.return_value = response
        connection_class.return_value = connection

        on_unavailable = MagicMock()

        result = check_http(
            "192.168.0.10",
            8080,
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        on_unavailable.assert_not_called()
        connection.close.assert_called_once()

    @patch("dbom.healthchecks.http.wait_or_cancel", return_value=False)
    @patch("dbom.healthchecks.http.http.client.HTTPConnection")
    def test_unavailable_then_success(self, connection_class, wait):
        connection = MagicMock()
        response = MagicMock()
        response.status = 200

        failed_connection = MagicMock()
        failed_response = MagicMock()
        failed_response.status = 503

        connection.getresponse.return_value = response
        failed_connection.getresponse.return_value = failed_response

        connection_class.side_effect = [
            failed_connection,
            connection,
        ]

        on_unavailable = MagicMock()

        result = check_http(
            "192.168.0.10",
            8080,
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        self.assertEqual(connection_class.call_count, 2)
        on_unavailable.assert_called_once()
        wait.assert_called_once_with(2)

    @patch("dbom.healthchecks.http.http.client.HTTPConnection")
    @patch("dbom.healthchecks.http.raise_if_cancelled")
    def test_cancellation_does_not_report_unavailability(
        self,
        raise_if_cancelled,
        connection_class,
    ):
        from dbom.cancellation import StartupCancelled

        raise_if_cancelled.side_effect = StartupCancelled()

        on_unavailable = MagicMock()

        with self.assertRaises(StartupCancelled):
            check_http(
                "192.168.0.10",
                8080,
                on_unavailable=on_unavailable,
            )

        connection_class.assert_not_called()
        on_unavailable.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
