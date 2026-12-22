"""SMB2/SMB3 service readiness check."""

import os
import socket
import struct
import uuid

from dbom.cancellation import raise_if_cancelled, wait_or_cancel


QUERY_TIMEOUT = 1
RETRY_INTERVAL = 2

DIALECTS = (0x0202, 0x0210, 0x0300, 0x0302, 0x0311)
PREAUTH_CONTEXT = 0x0001
SHA512_ALGORITHM = 0x0001


def build_negotiate_request():
    """Build an SMB2 NEGOTIATE request including SMB 3.1.1 support."""

    header = struct.pack(
        "<4sHHIHHIIQIIQ16s",
        b"\xfeSMB",
        64,                 # StructureSize
        0,                  # CreditCharge
        0,                  # Status / ChannelSequence
        0,                  # SMB2 NEGOTIATE command
        1,                  # CreditRequest
        0,                  # Flags
        0,                  # NextCommand
        0,                  # MessageId
        0,                  # Reserved
        0,                  # TreeId
        0,                  # SessionId
        bytes(16),          # Signature
    )

    dialect_data = struct.pack(
        "<" + "H" * len(DIALECTS),
        *DIALECTS,
    )

    salt = os.urandom(32)

    preauth_data = struct.pack(
        "<HHH",
        1,                  # HashAlgorithmCount
        len(salt),          # SaltLength
        SHA512_ALGORITHM,
    ) + salt

    negotiate_context = struct.pack(
        "<HHI",
        PREAUTH_CONTEXT,
        len(preauth_data),
        0,
    ) + preauth_data

    # The negotiate context must start at an 8-byte aligned offset.
    unaligned_offset = 64 + 36 + len(dialect_data)
    padding_length = (-unaligned_offset) % 8
    context_offset = unaligned_offset + padding_length

    body = struct.pack(
        "<HHHHI16sIHH",
        36,                 # StructureSize
        len(DIALECTS),
        1,                  # Signing enabled
        0,                  # Reserved
        0,                  # Capabilities
        uuid.uuid4().bytes,
        context_offset,
        1,                  # NegotiateContextCount
        0,                  # Reserved2
    )

    return (
        header
        + body
        + dialect_data
        + bytes(padding_length)
        + negotiate_context
    )


def validate_negotiate_contexts(response, context_offset, context_count):
    """Validate the SMB 3.1.1 negotiate context list."""

    if context_count < 1:
        raise ValueError("SMB 3.1.1 response has no negotiate contexts")

    if context_offset < 128 or context_offset % 8:
        raise ValueError("Invalid SMB negotiate context offset")

    if context_offset > len(response):
        raise ValueError("SMB negotiate context offset is out of bounds")

    offset = context_offset
    preauth_count = 0

    for index in range(context_count):
        if offset + 8 > len(response):
            raise ValueError("Incomplete SMB negotiate context header")

        context_type, data_length, _ = struct.unpack_from(
            "<HHI",
            response,
            offset,
        )

        data_start = offset + 8
        data_end = data_start + data_length

        if data_end > len(response):
            raise ValueError("SMB negotiate context exceeds response length")

        if context_type == PREAUTH_CONTEXT:
            preauth_count += 1

            if data_length < 6:
                raise ValueError("Invalid pre-authentication context")

            hash_count, salt_length = struct.unpack_from(
                "<HH",
                response,
                data_start,
            )

            expected_length = 4 + (hash_count * 2) + salt_length

            if data_length != expected_length:
                raise ValueError("Invalid pre-authentication context length")

            if hash_count != 1:
                raise ValueError("Unexpected SMB pre-authentication hash count")

            hash_algorithm = struct.unpack_from(
                "<H",
                response,
                data_start + 4,
            )[0]

            if hash_algorithm != SHA512_ALGORITHM:
                raise ValueError("Unsupported SMB pre-authentication hash")

        if index < context_count - 1:
            offset = (data_end + 7) & ~7

    if preauth_count != 1:
        raise ValueError(
            "SMB 3.1.1 response must contain exactly one "
            "pre-authentication integrity context"
        )

    return True


def validate_negotiate_response(response):
    """Validate the fixed SMB2 response and SMB 3.1.1 contexts."""

    if len(response) < 128:
        raise ValueError("SMB response is too short")

    if response[:4] != b"\xfeSMB":
        raise ValueError("Invalid SMB protocol signature")

    structure_size = struct.unpack_from("<H", response, 4)[0]
    status = struct.unpack_from("<I", response, 8)[0]
    command = struct.unpack_from("<H", response, 12)[0]

    if structure_size != 64:
        raise ValueError("Invalid SMB header structure size")

    if command != 0:
        raise ValueError("Unexpected SMB command")

    if status != 0:
        raise ValueError("SMB negotiation failed")

    response_structure_size = struct.unpack_from("<H", response, 64)[0]

    if response_structure_size != 65:
        raise ValueError("Invalid SMB negotiate response structure")

    dialect = struct.unpack_from("<H", response, 68)[0]

    if dialect not in DIALECTS:
        raise ValueError("Server selected an unsupported SMB dialect")

    if dialect == 0x0311:
        context_count = struct.unpack_from("<H", response, 70)[0]
        context_offset = struct.unpack_from("<I", response, 124)[0]

        return validate_negotiate_contexts(
            response,
            context_offset,
            context_count,
        )

    return True


def receive_exact(sock, length):
    data = bytearray()

    while len(data) < length:
        raise_if_cancelled()

        chunk = sock.recv(length - len(data))

        if not chunk:
            raise ValueError("Unexpected end of SMB response")

        data.extend(chunk)

    return bytes(data)


def check_smb(
    ip,
    port=445,
    interval=RETRY_INTERVAL,
    on_unavailable=None,
):
    request = build_negotiate_request()

    while True:
        raise_if_cancelled()

        try:
            with socket.create_connection(
                (ip, port),
                timeout=QUERY_TIMEOUT,
            ) as sock:
                sock.settimeout(QUERY_TIMEOUT)

                netbios_header = b"\x00" + len(request).to_bytes(3, "big")
                sock.sendall(netbios_header + request)

                response_header = receive_exact(sock, 4)

                if response_header[0] != 0:
                    raise ValueError("Invalid NetBIOS session response")

                response_length = int.from_bytes(
                    response_header[1:4],
                    "big",
                )

                if response_length < 128 or response_length > 65536:
                    raise ValueError("Invalid SMB response length")

                response = receive_exact(sock, response_length)

                if validate_negotiate_response(response):
                    return True

        except (OSError, ValueError, struct.error):
            if on_unavailable is not None:
                on_unavailable()

        if wait_or_cancel(interval):
            raise_if_cancelled()
