
import struct
import unittest
from unittest.mock import MagicMock, patch

from dbom.cancellation import reset_cancellation
from dbom.healthchecks.smb import (
    DIALECTS,
    PREAUTH_CONTEXT,
    SHA512_ALGORITHM,
    build_negotiate_request,
    check_smb,
    validate_negotiate_response,
)


def make_smb_response(dialect=0x0302):
    response = bytearray(128)

    response[0:4] = b"\xfeSMB"
    response[4:6] = (64).to_bytes(2, "little")
    response[8:12] = (0).to_bytes(4, "little")
    response[12:14] = (0).to_bytes(2, "little")
    response[64:66] = (65).to_bytes(2, "little")
    response[68:70] = dialect.to_bytes(2, "little")

    if dialect == 0x0311:
        salt = b"test-salt"
        context_data = struct.pack(
            "<HHH",
            1,
            len(salt),
            SHA512_ALGORITHM,
        ) + salt

        context = struct.pack(
            "<HHI",
            PREAUTH_CONTEXT,
            len(context_data),
            0,
        ) + context_data

        response[70:72] = (1).to_bytes(2, "little")
        response[124:128] = (128).to_bytes(4, "little")
        response.extend(context)

    return bytes(response)


def make_socket(response_chunks):
    sock = MagicMock()
    sock.__enter__.return_value = sock
    sock.recv.side_effect = response_chunks
    return sock


class TestSMBHealthCheck(unittest.TestCase):

    def setUp(self):
        reset_cancellation()

    @patch("dbom.healthchecks.smb.socket.create_connection")
    def test_successful_negotiation(self, create_connection):
        sock = make_socket([
            b"\x00\x00\x00\x80",
            make_smb_response(),
        ])
        create_connection.return_value = sock

        on_unavailable = MagicMock()

        result = check_smb(
            "192.168.0.10",
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        on_unavailable.assert_not_called()
        sock.sendall.assert_called_once()

    @patch("dbom.healthchecks.smb.wait_or_cancel", return_value=False)
    @patch("dbom.healthchecks.smb.socket.create_connection")
    def test_unavailable_then_success(self, create_connection, wait):
        failed_sock = make_socket([b""])

        successful_sock = make_socket([
            b"\x00\x00\x00\x80",
            make_smb_response(),
        ])

        create_connection.side_effect = [
            failed_sock,
            successful_sock,
        ]

        on_unavailable = MagicMock()

        result = check_smb(
            "192.168.0.10",
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        self.assertEqual(create_connection.call_count, 2)
        on_unavailable.assert_called_once()
        wait.assert_called_once_with(2)

    @patch("dbom.healthchecks.smb.socket.create_connection")
    def test_successful_smb_311_negotiation(self, create_connection):
        response = make_smb_response(0x0311)

        sock = make_socket([
            b"\x00" + len(response).to_bytes(3, "big"),
            response,
        ])
        create_connection.return_value = sock

        self.assertTrue(check_smb("192.168.0.10"))

    def test_smb_311_request_contains_preauth_context(self):
        request = build_negotiate_request()

        self.assertIn(
            struct.pack("<H", 0x0311),
            request,
        )

        context_offset = struct.unpack_from("<I", request, 92)[0]

        self.assertEqual(context_offset % 8, 0)

        context_type = struct.unpack_from(
            "<H",
            request,
            context_offset,
        )[0]

        self.assertEqual(context_type, PREAUTH_CONTEXT)

    def test_rejects_smb_311_response_without_context(self):
        response = bytearray(make_smb_response(0x0311))
        response[70:72] = (0).to_bytes(2, "little")

        with self.assertRaises(ValueError):
            validate_negotiate_response(bytes(response[:128]))

    def test_rejects_invalid_negotiate_response(self):
        with self.assertRaises(ValueError):
            validate_negotiate_response(b"invalid")

    @patch("dbom.healthchecks.smb.socket.create_connection")
    @patch("dbom.healthchecks.smb.raise_if_cancelled")
    def test_cancellation_does_not_report_unavailability(
        self,
        raise_if_cancelled,
        create_connection,
    ):
        from dbom.cancellation import StartupCancelled

        raise_if_cancelled.side_effect = StartupCancelled()

        on_unavailable = MagicMock()

        with self.assertRaises(StartupCancelled):
            check_smb(
                "192.168.0.10",
                on_unavailable=on_unavailable,
            )

        create_connection.assert_not_called()
        on_unavailable.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
