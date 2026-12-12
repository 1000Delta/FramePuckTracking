import hashlib
import base64
import http.client
import ipaddress
import json
import os
import re
import select
import socket
import subprocess
import sys
import time
from pathlib import Path


DEVKIT_PORT = 32000
REGISTER_TOKEN = "900b919520e4cf601998a71eec318fec"
CLIENT_KEY = Path.home() / ".ssh" / "frame_puck_devkit_rsa"


def system_directory():
    import ctypes
    path = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(path, len(path))
    if not 0 < length < len(path):
        raise OSError("无法定位 Windows 系统目录。")
    return Path(path.value)


def ssh_tool(name="ssh"):
    folder = system_directory() / "OpenSSH"
    if not all((folder / file).is_file() for file in ("ssh.exe", "ssh-keygen.exe")):
        raise OSError("请在「配置 PC」安装 Windows OpenSSH 客户端。")
    return str(folder / (name + ".exe"))


def selected_key(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or str(path).startswith("\\\\") or path.suffix.lower() == ".pub":
        raise ValueError("请选择本机的 SSH 私钥文件，不要选择 .pub 公钥。")
    if not path.is_file():
        raise ValueError("所选密钥已移动或不存在，请重新选择。")
    return path


def ssh_profile(profile):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", profile):
        raise ValueError("请填写有效的 SSH 别名或 user@host")
    config = subprocess.run([ssh_tool(), "-G", profile], capture_output=True, timeout=5,
                            creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    fields = {}
    paths = []
    for line in config.stdout.decode(errors="replace").splitlines():
        key, _, value = line.partition(" ")
        if key == "identityfile":
            paths.append(value.strip('"'))
        else:
            fields[key] = value
    return fields, paths


def identity_choices(profile, current=""):
    # Only inspect configured filenames and local public-key companions.
    folder = Path.home() / ".ssh"
    candidates = [CLIENT_KEY]
    try:
        _, configured = ssh_profile(profile)
        for value in configured:
            candidates.append(Path(value.replace("%d", str(Path.home()))).expanduser())
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        pass
    candidates.extend(path.with_suffix("") for path in sorted(folder.glob("*.pub")))
    result = [current] if current else []
    for path in dict.fromkeys(candidates):
        if (path.is_absolute() and not str(path).startswith("\\\\") and path.is_file()
                and str(path) not in result and path.suffix.lower() != ".pub"):
            result.append(str(path))
    return result


def public_fingerprint(path):
    try:
        public = Path(str(path) + ".pub")
        if public.is_symlink() or public.stat().st_size > 32768:
            return None
        blob = base64.b64decode(public.read_bytes().split()[1], validate=True)
        return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    except (OSError, ValueError, IndexError):
        return None


def frame_host(value):
    host = value.strip()
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        if len(host) > 253 or not all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
                                      for part in host.rstrip(".").split(".")):
            raise ValueError("请填写头显 IP 或主机名，例如 frame.local") from None
        return host


def devkit_request(host, path, body, cancel, port=DEVKIT_PORT):
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        if cancel.is_set():
            raise InterruptedError()
        conn.request("GET" if body is None else "POST", path, body,
                     {"Content-Type": "text/plain"} if body else {})
        deadline = time.monotonic() + (50 if body else 5)
        while not select.select([conn.sock], [], [], 0.2)[0]:
            if cancel.is_set():
                raise InterruptedError()
            if time.monotonic() >= deadline:
                raise TimeoutError("等待头显配对服务超时")
        reply = conn.getresponse()
        data = reply.read(8192)
        if reply.status == 403:
            raise ValueError("配对未获批准。请在头显「设置 → 开发者 → 配对新主机」打开配对页面后重试。")
        if not 200 <= reply.status < 300:
            raise ValueError(f"头显配对服务返回 HTTP {reply.status}")
        return data
    except (ConnectionError, http.client.HTTPException) as error:
        raise OSError("无法连接头显配对服务，请确认开发者模式、头显地址和网络连接。") from error
    finally:
        conn.close()


def ensure_key(key):
    public = key.with_name(key.name + ".pub")
    if not key.exists() and not public.exists():
        key.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([ssh_tool("ssh-keygen"), "-q", "-t", "rsa", "-b", "3072", "-N", "", "-f", str(key)],
                       stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    if not key.is_file() or not public.is_file():
        raise OSError("应用配对密钥不完整，请检查 " + str(key))
    fields = public.read_text(encoding="utf-8").split()
    if len(fields) < 2 or fields[0] != "ssh-rsa" or not re.fullmatch(r"[A-Za-z0-9+/]+=*", fields[1]):
        raise ValueError("应用配对公钥格式无效")
    return fields[1]


def pairing_label():
    return "FramePuck@" + re.sub(r"[^A-Za-z0-9_.-]", "-", socket.gethostname())[:40]


def pairing_digest():
    if not CLIENT_KEY.is_file() or CLIENT_KEY.is_symlink():
        raise OSError("必须使用已配对的专用密钥才能撤销头显授权。")
    result = subprocess.run([ssh_tool("ssh-keygen"), "-y", "-P", "", "-f", str(CLIENT_KEY)],
                            stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=8,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    fields = result.stdout.split()[:2]
    if len(fields) != 2 or fields[0] != b"ssh-rsa" or fields != CLIENT_KEY.with_suffix(".pub").read_bytes().split()[:2]:
        raise OSError("无法验证本机专用密钥。")
    return hashlib.sha256(b" ".join(fields + [pairing_label().encode("ascii")])).hexdigest()


def pair_devkit(host, user, cancel, notify, key=CLIENT_KEY):
    identity = ["-i", str(key), "-o", "IdentitiesOnly=yes"]
    # A previously approved key can reconnect with the pairing screen closed.
    if key.is_file():
        check = subprocess.run([ssh_tool(), "-F", "none", "-T", "-o", "BatchMode=yes",
                                "-o", "ConnectTimeout=4", "-o", "StrictHostKeyChecking=yes",
                                *identity, "-l", user, host, "true"], capture_output=True,
                               stdin=subprocess.DEVNULL, timeout=9, creationflags=subprocess.CREATE_NO_WINDOW)
        if check.returncode == 0:
            return user, identity
        if b"REMOTE HOST IDENTIFICATION HAS CHANGED" in check.stderr:
            raise ValueError("头显 SSH 主机密钥已变化，请核对设备身份。")
    properties = json.loads(devkit_request(host, "/properties.json", None, cancel))
    login = properties.get("login", user) if isinstance(properties, dict) else None
    if not isinstance(login, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", login):
        raise ValueError("头显返回了无效的 SSH 用户名")
    public = ensure_key(key)
    label = pairing_label()
    notify(f"请在头显「设置 → 开发者 → 配对新主机」批准 {label}。")
    devkit_request(host, "/register", f"ssh-rsa {public} {label} {REGISTER_TOKEN}\n".encode("ascii"), cancel)
    wait_for_sshd(host, cancel)
    return login, identity


def wait_for_sshd(host, cancel):
    # sshd may still be starting after the headset approves a new host.
    for _ in range(8):
        if cancel.is_set():
            raise InterruptedError()
        try:
            with socket.create_connection((host, 22), timeout=1):
                break
        except OSError:
            cancel.wait(.5)


def interactive_ssh(method, address, user, port, remote_port, cancel, notify, lifetime, *, cleanup=False,
                    identity_file=""):
    host = frame_host(address)
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
        raise ValueError("请输入有效的头显用户名，默认是 steamos")
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent / "build"))
    helper = root / "FrameAskPass.exe"
    if not helper.is_file():
        raise OSError("缺少 SSH 登录窗口组件，请使用完整的 Windows 一体版。")
    if method == "devkit":
        if identity_file:
            identity = ["-i", str(selected_key(identity_file)), "-o", "IdentitiesOnly=yes"]
        elif cleanup:
            if not CLIENT_KEY.is_file():
                raise OSError("没有本机配对密钥，请用密码或已有 SSH 配置清理头显。")
            identity = ["-i", str(CLIENT_KEY), "-o", "IdentitiesOnly=yes"]
        else:
            user, identity = pair_devkit(host, user, cancel, notify)
        auth = [*identity, "-o", "PreferredAuthentications=publickey"]
    elif method == "password":
        auth = ["-o", "PreferredAuthentications=password", "-o", "PubkeyAuthentication=no",
                "-o", "NumberOfPasswordPrompts=1"]
    else:
        raise ValueError("未知连接方式")
    notify("首次连接请核对主机指纹。" + ("请在密码窗口输入头显的开发者模式密码。" if method == "password" else "正在使用配对密钥登录。"))
    forwarding = (["-o", "ClearAllForwardings=yes"] if port is None else
                  ["-R", f"127.0.0.1:{remote_port}:127.0.0.1:{port}"])
    args = [ssh_tool(), "-F", "none", "-T", "-o", "BatchMode=no", "-o", "StrictHostKeyChecking=ask",
            "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=7",
            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2", *auth,
            *forwarding, "-l", user, host]
    env = dict(os.environ, SSH_ASKPASS=helper.name, SSH_ASKPASS_REQUIRE="force",
               PATH=str(helper.parent) + os.pathsep + os.environ.get("PATH", ""),
               FRAME_PUCK_AUTH_LIFETIME=lifetime, FRAME_PUCK_AUTH_TARGET=f"{user}@{host}")
    return args, env, user
