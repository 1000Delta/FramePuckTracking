"""Test Steam's native recognition using one live PC Puck slot and an SSH profile."""
import argparse
import ctypes
import errno
import secrets
import threading
import shlex
import socket
import struct
import subprocess
import time
from native_route import relay
from pathlib import Path

from bridge import pick_collection, query
from frame.native_probe import packet, send
from windows_hid import Puck, SdlHid, steam_sdl


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile")
    parser.add_argument("--address", required=True)
    parser.add_argument("--host-key-alias", required=True)
    parser.add_argument("--identity", choices=("wired", "puck"), default="wired")
    parser.add_argument("--seconds", type=int, default=50)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        parser.error("--seconds must be between 1 and 3600")
    ssh = ["ssh", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes", "-o",
           "ConnectTimeout=6", "-o", "HostKeyAlias="+args.host_key_alias,
           "-o", "HostName="+args.address]
    def command(cmd, **kwargs):
        return subprocess.run(ssh+["-T", args.profile, cmd], check=True, **kwargs)

    token = secrets.token_hex(16)
    helper = "/tmp/frame-puck-probe-" + token + ".py"
    script = Path(__file__).parent / "frame/native_probe.py"
    with SdlHid(steam_sdl()) as api, Puck(api, pick_collection(api, None)) as dev:
        read_desc = api.bind("SDL_hid_get_report_descriptor", ctypes.c_int, ctypes.c_void_p,
                             ctypes.c_void_p, ctypes.c_size_t)
        desc = ctypes.create_string_buffer(4096)
        size = read_desc(dev.handle, desc, len(desc))
        if size <= 0:
            raise api.failure("read Puck descriptor")
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(240)
            port = listener.getsockname()[1]
            command("umask 077; set -C; cat > "+helper, input=script.read_bytes())
            child = None
            try:
                launch = ('exec 3<>/dev/uhid; exec /usr/bin/setpriv --reuid=steamos '
                          '--regid=steamos --init-groups --no-new-privs '
                          '/usr/bin/python3 -IB "$1" "$2" "$3" "$4"')
                cmd = shlex.join(["sudo", "/bin/sh", "-ec", launch, "puck-probe",
                                  helper, "28165", token, args.identity])
                child = subprocess.Popen(ssh + ["-tt", "-o", "ExitOnForwardFailure=yes", "-R",
                    f"127.0.0.1:28165:127.0.0.1:{port}", args.profile, cmd],
                    creationflags=subprocess.CREATE_NEW_CONSOLE)
                print("Waiting for Frame sudo in the SSH window", flush=True)
                with listener.accept()[0] as stream:
                    stream.settimeout(5)
                    if not secrets.compare_digest(packet(stream), token.encode("ascii")):
                        raise ValueError("unexpected probe session")
                    send(stream, desc.raw[:size])
                    print("Forwarding live input from Puck", flush=True)
                    counts = relay(stream, dev, threading.Event(), threading.Event(), args.seconds)
                    print("Observed UHID and Puck traffic", dict(counts))
                if child.wait(timeout=10):
                    raise RuntimeError("Frame probe exited with an error")
            finally:
                if child and child.poll() is None:
                    child.terminate()
                    child.wait()
                command("rm -f -- "+helper)


if __name__ == "__main__":
    main()
