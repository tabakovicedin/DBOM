"""DNS service readiness check."""

import random
import socket
import struct

from dbom.cancellation import raise_if_cancelled, wait_or_cancel


DNS_PORT = 53
QUERY_TIMEOUT = 1
RETRY_INTERVAL = 2

RECORD_TYPES = {"A": 1, "AAAA": 28}
RECORD_LENGTHS = {1: 4, 28: 16}


def encode_hostname(hostname):
    labels = hostname.rstrip(".").split(".")
    encoded = bytearray()

    for label in labels:
        data = label.encode("ascii")

        if not data or len(data) > 63:
            raise ValueError("Invalid DNS hostname")

        encoded.append(len(data))
        encoded.extend(data)

    encoded.append(0)
    return bytes(encoded)


def skip_name(data, offset):
    while True:
        length = data[offset]

        if length == 0:
            return offset + 1

        if length & 0xC0 == 0xC0:
            return offset + 2

        offset += 1 + length


def parse_response(data, query_id, record_type):
    if len(data) < 12:
        raise ValueError("Incomplete DNS response")

    response_id, flags, questions, answers, _, _ = struct.unpack(
        "!HHHHHH", data[:12]
    )

    if response_id != query_id:
        raise ValueError("DNS transaction ID mismatch")

    if not flags & 0x8000:
        raise ValueError("Not a DNS response")

    if flags & 0x000F:
        raise ValueError("DNS server returned an error")

    if flags & 0x0200:
        raise ValueError("Truncated DNS response")

    offset = 12

    for _ in range(questions):
        offset = skip_name(data, offset)
        offset += 4

    addresses = []

    for _ in range(answers):
        offset = skip_name(data, offset)

        answer_type, answer_class, ttl, length = struct.unpack(
            "!HHIH", data[offset:offset + 10]
        )

        offset += 10
        record_data = data[offset:offset + length]
        offset += length

        if answer_class != 1 or answer_type != record_type:
            continue

        if len(record_data) != RECORD_LENGTHS[record_type]:
            continue

        if record_type == 1:
            address = socket.inet_ntop(socket.AF_INET, record_data)
        else:
            address = socket.inet_ntop(socket.AF_INET6, record_data)

        addresses.append(address)

    return addresses


def query_dns(ip, hostname, record_type):
    query_id = random.randint(0, 65535)
    qtype = RECORD_TYPES[record_type]

    header = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    question = encode_hostname(hostname) + struct.pack("!HH", qtype, 1)
    packet = header + question

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(QUERY_TIMEOUT)
        sock.sendto(packet, (ip, DNS_PORT))
        response, _ = sock.recvfrom(4096)

    return parse_response(response, query_id, qtype)


def check_dns(
    ip,
    hostname,
    record_type="A",
    expected_value=None,
    interval=RETRY_INTERVAL,
    on_unavailable=None,
):
    record_type = record_type.upper()

    if record_type not in RECORD_TYPES:
        raise ValueError("record_type must be A or AAAA")

    while True:
        raise_if_cancelled()

        try:
            addresses = query_dns(ip, hostname, record_type)

            if addresses and (
                expected_value is None or expected_value in addresses
            ):
                return True

        except (OSError, ValueError, struct.error):
            pass

        if on_unavailable is not None:
            on_unavailable()

        if wait_or_cancel(interval):
            raise_if_cancelled()
