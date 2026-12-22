
import unittest
from unittest.mock import MagicMock, patch
from dbom.cancellation import reset_cancellation

from dbom.healthchecks.tcp import check_tcp


class TestTCPHealthCheck(unittest.TestCase):

    def setUp(self):
        reset_cancellation()

    @patch("dbom.healthchecks.tcp.socket.create_connection")
    def test_successful_connection(self, create_connection):
        connection = MagicMock()
        create_connection.return_value.__enter__.return_value = connection

        on_unavailable = MagicMock()

        result = check_tcp(
            "192.168.0.10",
            445,
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        create_connection.assert_called_once()
        on_unavailable.assert_not_called()

    @patch("dbom.healthchecks.tcp.wait_or_cancel", return_value=False)
    @patch("dbom.healthchecks.tcp.socket.create_connection")
    def test_unavailable_then_success(self, create_connection, wait):
        connection = MagicMock()

        create_connection.side_effect = [
            OSError("Connection refused"),
            connection,
        ]

        on_unavailable = MagicMock()

        result = check_tcp(
            "192.168.0.10",
            445,
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        self.assertEqual(create_connection.call_count, 2)
        on_unavailable.assert_called_once()
        wait.assert_called_once_with(2)

    @patch("dbom.healthchecks.tcp.socket.create_connection")
    @patch("dbom.healthchecks.tcp.raise_if_cancelled")
    def test_cancellation_does_not_report_unavailability(
        self,
        raise_if_cancelled,
        create_connection,
    ):
        from dbom.cancellation import StartupCancelled

        raise_if_cancelled.side_effect = StartupCancelled()

        on_unavailable = MagicMock()

        with self.assertRaises(StartupCancelled):
            check_tcp(
                "192.168.0.10",
                445,
                on_unavailable=on_unavailable,
            )

        create_connection.assert_not_called()
        on_unavailable.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
