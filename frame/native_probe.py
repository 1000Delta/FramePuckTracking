"""Single-slot UHID recognition probe. FD 3 is opened by the launcher."""
import os
import select
import socket
import struct
import sys


def receive(stream, size):
    data = bytearray()
    while len(data) < size:
        part = stream.recv(size - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def packet(stream):
    return receive(stream, int.from_bytes(receive(stream, 2), "big"))


def send(stream, payload):
    stream.sendall(len(payload).to_bytes(2, "big") + payload)


def emit(kind, body=b""):
    event = struct.pack("<I", kind) + body
    if os.write(3, event) != len(event):
        raise OSError("short UHID write")


def main():
    if os.geteuid() == 0:
        raise RuntimeError("run the probe as the desktop user")
    with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5) as stream:
        send(stream, sys.argv[2].encode("ascii"))
        desc = packet(stream)
        if not 1 <= len(desc) <= 4096:
            raise ValueError("invalid HID descriptor size")
        dongle = sys.argv[3] == "puck"
        stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        emit(11, struct.pack("<128s64s64sHHIIII", b"Steam Controller Puck" if dongle else b"Steam Controller",
                             b"frame-puck-probe/slot", b"", len(desc), 3,
                             0x28de, 0x1304 if dongle else 0x1302, 2, 0) + desc)
        try:
            while True:
                readable, _, _ = select.select([stream, 3], [], [], 10)
                if not readable:
                    break
                if 3 in readable:
                    event = os.read(3, 4380)
                    kind, = struct.unpack_from("<I", event)
                    if kind in (9, 13):
                        send(stream, event[:76])
                    elif kind == 6:
                        size, = struct.unpack_from("<H", event, 4100)
                        send(stream, b"O" + event[4:4 + min(64, size)])
                    else:
                        send(stream, b"E" + bytes([kind]))
                if stream in readable:
                    msg = packet(stream)
                    if msg == b"Q":
                        break
                    if msg[:1] == b"I" and 1 < len(msg) <= 65:
                        emit(12, struct.pack("<H", len(msg)-1) + msg[1:])
                    elif msg[:1] == b"G":
                        emit(10, msg[1:])
                    elif msg[:1] == b"S":
                        emit(14, msg[1:])
        finally:
            emit(1)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, BrokenPipeError, ConnectionResetError):
        pass
