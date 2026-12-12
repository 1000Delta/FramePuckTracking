"""Forward one desktop command to the same user's running tracking application."""
import os
import socket
import sys


def request(command):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.settimeout(2)
        peer.connect(f"\0frame-puck-control-v1-{os.getuid()}")
        peer.sendall(command.encode("ascii"))
        return peer.recv(96).decode("ascii") or "failed"


if __name__ == "__main__":
    try:
        print(request(sys.argv[1]))
    except (OSError, ValueError):
        print("unavailable")
