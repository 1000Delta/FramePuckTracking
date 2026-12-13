import hashlib
import io
import json
import os
import queue
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from bridge import ControllerSession, PORT, pick_collection, query, serve_controller, setting_report
from windows_hid import Puck, SdlHid, steam_sdl
from frame_pairing import (CLIENT_KEY, frame_host, interactive_ssh, pairing_digest, public_fingerprint,
                           selected_key, ssh_profile, ssh_tool)
from input_route import map_gamepad
from frame.setup_frame import SF_LABELS


def brightness(session):
    reply = query(session, 0x89, (0x24, 0, 0))
    if reply[:4] != bytes((1, 0x89, 3, 0x24)) or reply[4] > 100 or reply[5]:
        raise OSError("手柄返回的红外亮度无效")
    return reply[4]


def set_manual(session, mode):
    original = brightness(session)
    level = {"on": 50, "off": 0}[mode]
    if original != level:
        session.write(setting_report(0x24, level))
    if brightness(session) != level:
        raise OSError("手柄未确认请求的亮度")
    return level


class ControllerWorker(threading.Thread):
    def __init__(self, events):
        super().__init__(daemon=True)
        self.events = events
        self.stop_requested = threading.Event()
        self.mode = "auto"
        self.sample_slot = None
        self.sample_time = 0.
        self.forward_slot = None
        self.input_receiver = None
        self.native_overlay = None
        self.pc_overlay = False
        self.a_down = False
        self.a_pressed_at = 0.
        self.port = None

    def publish(self, key, value):
        self.events.put((key, value))

    def run(self):
        try:
            with socket.create_server(("127.0.0.1", 0), backlog=1) as listener:
                listener.settimeout(0.2)
                self.port = listener.getsockname()[1]
                self.publish("port", self.port)
                while not self.stop_requested.is_set():
                    try:
                        with SdlHid(steam_sdl()) as api:
                            self.manage(api, listener)
                    except (OSError, AttributeError) as error:
                        self.publish("sc", str(error))
                        self.stop_requested.wait(2)
        except OSError as error:
            self.publish("sc", str(error))

    def tracking_report(self, report, active_path):
        self.sample_slot = active_path
        self.sample_time = time.monotonic()
        down = bool(report[2] & 1)
        if down and not self.a_down:
            self.a_pressed_at = self.sample_time
        self.a_down = down

        # Controller Utils draws the model from this stream. In native mode
        # Steam gets game input separately via UHID, without an XInput lease.
        native = self.native_overlay
        if native is not None:
            if (native.slot and native.slot == active_path and native.ready.is_set()
                    and not native.cancel.is_set() and native.is_alive()):
                return report[:46]  # controls, sensor clock and IMU
            return None
        receiver = self.input_receiver
        if self.pc_overlay and receiver is None:
            # Tag the sample itself so queued PC input stays display-only
            # even if Frame switches routes before decoding it.
            return bytes([report[0] | 0x80]) + report[1:46]
        if receiver and self.forward_slot == active_path:
            try:
                sample = receiver.sample()
            except ValueError:  # Desktop closed the mapping during a handoff.
                return None
            if sample is not None:
                return map_gamepad(report, sample)
        return None

    def manage(self, api, listener):
        next_probe = 0
        active_path = None
        def open_puck():
            nonlocal active_path
            active_path = pick_collection(api, None)
            return Puck(api, active_path)

        while not self.stop_requested.is_set():
            mode = self.mode
            try:
                if mode != "auto":
                    with open_puck() as device, ControllerSession(device) as session:
                        value = set_manual(session, mode)
                        self.publish("sc", f"已连接  ·  红外亮度 {value}%")
                        # Reject tracking handshakes while the user owns the LED.
                        while self.mode == mode and not self.stop_requested.is_set():
                            try:
                                client, _ = listener.accept()
                                client.close()
                            except TimeoutError:
                                pass
                            if not session.read(100):
                                if brightness(session) != value:
                                    raise OSError("手柄亮度发生变化，请检查手柄连接")
                    next_probe = 0
                    continue
                try:
                    client, _ = listener.accept()
                except TimeoutError:
                    if time.monotonic() >= next_probe:
                        next_probe = time.monotonic() + 3
                        with open_puck() as device, ControllerSession(device) as session:
                            value = brightness(session)
                            self.publish("sc", f"已连接  ·  红外亮度 {value}%")
                    continue
                with client:
                    serve_controller(client, open_puck,
                                     lambda: self.mode == "auto" and not self.stop_requested.is_set(),
                                     lambda: self.publish("sc", "已连接  ·  Frame 正在读取手柄数据"),
                                     lambda v: self.publish("sc", f"Frame 控制中  ·  红外回读 {v}%"),
                                     lambda report: self.tracking_report(report, active_path))
                next_probe = 0
            except (OSError, EOFError, ValueError) as error:
                self.publish("sc", str(error))
                self.stop_requested.wait(0.4)


def ssh_args(profile, address, port, identity_file=""):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", profile):
        raise ValueError("请填写有效的 SSH 别名或 user@host")
    args = [ssh_tool(), "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=7",
            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2"]
    if identity_file:
        # -i alone is additive. Resolve the alias once and isolate this connection
        # from all other IdentityFile entries, even those in a Host * section.
        key = selected_key(identity_file)
        fields, _ = ssh_profile(profile)
        if any(fields.get(k, "none") != "none" for k in ("proxycommand", "proxyjump")):
            raise ValueError("代理连接请选「自动」，由现有 SSH 配置处理。")
        host = fields["hostname"]
        if not host or host.startswith("-"):
            raise ValueError("SSH 配置中的主机名无效。")
        args += ["-F", "none", "-o", "IdentitiesOnly=yes", "-o", "PreferredAuthentications=publickey",
                 "-i", str(key), "-p", fields["port"], "-l", fields["user"]]
        if address or fields.get("hostkeyalias"):
            args += ["-o", "HostKeyAlias=" + (fields.get("hostkeyalias") or host)]
        profile = host
        if address:
            import ipaddress
            profile = str(ipaddress.ip_address(address))
    elif address:
        import ipaddress
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            raise ValueError("地址覆盖请填写头显的 IPv4 或 IPv6 地址") from None
        # Resolve the enrolled identity before overriding its network address.
        fields, _ = ssh_profile(profile)
        key_alias = fields.get("hostkeyalias") or fields["hostname"]
        args += ["-o", f"HostKeyAlias={key_alias}", "-o", f"HostName={ip}"]
    if port is None:
        return args + ["-o", "ClearAllForwardings=yes", profile]
    return args + ["-R", f"127.0.0.1:{PORT}:127.0.0.1:{port}", profile]


def check_authorization(settings, candidates):
    """Verify one selected login. Never try a sequence of private key files."""
    method = settings["method"]
    choice = settings.get("identity", "")
    if method == "password":
        return ("idle", "密码登录"), "当前使用密码登录，未验证密钥。"
    if method == "ssh":
        args = ssh_args(settings["profile"], settings["address"], None, choice)
        target = settings["profile"]
    else:
        target = frame_host(settings["target"])
        user = settings["user"] or "steamos"
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
            raise ValueError("头显用户名无效。")
        if not choice and not CLIENT_KEY.is_file():
            return ("idle", "未选择密钥"), "可在「配置头显」选择已有密钥，或使用已有 SSH 配置。"
        choice = choice or str(CLIENT_KEY)
        args = [ssh_tool(), "-F", "none", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                "-o", "ClearAllForwardings=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=5",
                "-i", str(selected_key(choice)), "-l", user, target]
    # Collect public fingerprints only. A matching public key on disk alone
    # is never enough to claim the current client can authenticate.
    remote = """test "$(atomupd-manager tracked-variant)" = vr || exit 42
echo FRAME_KEY_OK
ssh-keygen -E sha256 -lf "$HOME/.ssh/authorized_keys" 2>/dev/null | awk '$2 ~ /^SHA256:/ {print $2}'"""
    result = subprocess.run([args[0], "-v", "-o", "PreferredAuthentications=publickey",
                             "-o", "UpdateHostKeys=no", *args[1:], remote],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=12,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    # Parse in memory, never forward SSH diagnostics or public key material to logs.
    trace = result.stderr.decode(errors="replace")
    output = result.stdout.decode(errors="replace").splitlines()
    if result.returncode or "FRAME_KEY_OK" not in output:
        if "Permission denied" in trace:
            return ("missing", "密钥登录失败"), "当前密钥未获授权或无法签名，请核对密钥和头显用户。"
        if "Host key verification failed" in trace or "IDENTIFICATION HAS CHANGED" in trace:
            return ("warn", "主机身份未确认"), "请先确认头显主机指纹，再重新检测。"
        return ("warn", "无法验证"), "请确认头显在线、地址正确，且已启用 SSH。"
    accepted = re.findall(r"^debug1: Server accepts key: (.+?) \S+ (SHA256:[A-Za-z0-9+/]+)", trace, re.M)
    if not accepted or not re.search(r'Authenticated to .* using "publickey"', trace):
        return ("idle", "未确认密钥"), "连接成功，但 SSH 未报告实际使用的公钥。"
    desc, fingerprint = accepted[-1]
    known = {value: Path(path).name for path in candidates if (value := public_fingerprint(path))}
    name = Path(choice).name if choice else known.get(fingerprint)
    if not name:
        name = Path(desc).name if Path(desc).is_absolute() else "SSH 代理密钥"
    others = sorted({known[fp] for fp in output if fp in known and fp != fingerprint})
    detail = f"{target} · 已验证 {name} · {fingerprint[:19]}…"
    if others:
        detail += "\n头显另有授权公钥 · " + "、".join(others)
    return ("ok", name), detail


# This command runs directly over SSH. Do not stage the bridge even temporarily:
# creating a session directory would itself invalidate the cleanup check.
VERIFY_FRAME = r'''
import os, platform, subprocess, sys
from pathlib import Path

def output(*args):
    return subprocess.check_output(args, timeout=8, text=True).strip()

if (platform.machine() != "aarch64" or os.geteuid() == 0
        or output("atomupd-manager", "tracked-variant") != "vr"):
    sys.exit("无法确认当前登录目标是 Steam Frame 的普通用户。")
base = Path.home() / ".local/share"
issues = []
if output("systemctl", "--user", "list-units", "--all", "--plain", "--no-legend", "--no-pager",
          "--state=active,activating,deactivating,reloading,failed", "frame-puck-live.service"):
    issues.append("桥接服务")
try:
    (base / "controller-utils/app/controller-utils-pc-puck").lstat()
except FileNotFoundError:
    pass
else:
    issues.append("专用桥接程序")
try:
    if any(p.name.startswith("session.") for p in (base / "frame-puck-tracking").iterdir()):
        issues.append("会话残留")
except FileNotFoundError:
    pass
if issues:
    sys.exit("头显尚未清理：" + "、".join(issues) + "。")
print("SF_BRIDGE_ABSENT")
'''


def audit_command(item):
    if item != "all" and item not in SF_LABELS:
        raise ValueError("未知检查项")
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    source = (root / "frame/setup_frame.py").read_bytes()
    digest = hashlib.sha256((root / "build/controller-utils-pc-puck-arm64").read_bytes()).hexdigest()
    loader = f"import sys;exec(compile(sys.stdin.buffer.read({len(source)}),'<audit>','exec'))"
    return source, shlex.join(["python3", "-IBu", "-c", loader, "audit", item, digest])


def parse_items(line):
    report = json.loads(line[len("SF_ITEMS "):])
    if not isinstance(report, dict) or not report:
        raise ValueError("缺少头显检查结果")
    for key, data in report.items():
        if (key not in SF_LABELS or not isinstance(data, list) or len(data) != 2 or
                data[0] not in ("ok", "idle", "missing", "warn") or not isinstance(data[1], str)):
            raise ValueError("无效的头显检查结果")
    return report


def frame_payload():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        tar.add(root / "run-frame.sh", arcname="run-frame.sh")
        tar.add(root / "frame/control_client.py", arcname="control_client.py")
        tar.add(root / "frame/setup_frame.py", arcname="setup_frame.py")
        tar.add(root / "build/controller-utils-v0.4.2/packaging/bootstrap.py", arcname="bootstrap.py")
        tar.add(root / "frame/native_probe.py", arcname="native_hid.py")
        tar.add(root / "frame/puck_camera_runtime.py", arcname="puck_camera_runtime.py")
        for name in ("frame_camera_worker.py", "frame_palm_bootstrap.py"):
            tar.add(root / "build/controller-utils-v0.4.2/tools" / name, arcname=name)
        tar.add(root / "build/controller-utils-pc-puck-arm64", arcname="controller-utils-pc-puck-arm64")
    return archive.getvalue()


REMOTE = r'''
set -eu
unit=frame-puck-live.service
dir="$HOME/.local/share/frame-puck-tracking"
mkdir -p "$dir"
stage=$(mktemp -d "$dir/session.XXXXXX")
invocation=
resume=
cleanup() {
    if [ -n "$invocation" ] && [ "$(systemctl --user show "$unit" -p InvocationID --value)" = "$invocation" ]; then
        systemctl --user stop "$unit" || true
    fi
    if [ "$resume" = resume ]; then
        base="$HOME/.local/share/controller-utils"
        systemd-run --user --quiet --collect --working-directory="$base" \
            "$base/app/controller-utils" --background || echo "无法恢复原版 Controller Utils，请在头显手动打开。" >&2
    fi
    rm -f "$stage/bundle" "$stage/run-frame.sh" "$stage/controller-utils-pc-puck-arm64" "$stage/control_client.py" "$stage/native_hid.py"
    rm -f "$stage/puck_camera_runtime.py" "$stage/frame_camera_worker.py" "$stage/frame_palm_bootstrap.py"
    rm -f "$stage/setup_frame.py" "$stage/bootstrap.py"
    rmdir "$stage"
    rmdir "$dir" 2>/dev/null || true
}
trap cleanup EXIT
head -c "$1" > "$stage/bundle"
tar -xzf "$stage/bundle" -C "$stage"
echo SF_CHECK
if [ "$2" = cleanup ]; then
    if systemctl --user is-active --quiet "$unit"; then
        echo "桥接服务仍在运行，请先断开会话或重连后正常断开。" >&2
        exit 1
    fi
    shift
    python3 -IBu "$stage/setup_frame.py" "$@"
    echo SF_CLEANED
    exit 0
fi
python3 -IBu "$stage/setup_frame.py"
echo SF_START
# The exclusive reverse forward belongs to this connection. A surviving unit
# may still be running the payload from a connection lost during sleep.
if systemctl --user is-active --quiet "$unit"; then
    systemctl --user stop "$unit"
fi
resume=$(python3 -IBu "$stage/setup_frame.py" handoff)
if [ "$resume" = resume ]; then
    echo "已暂停原版 Controller Utils 后台实例，断开后将恢复。"
fi
systemd-run --user --unit="$unit" --collect --property=Restart=no /bin/sh "$stage/run-frame.sh" "$stage/controller-utils-pc-puck-arm64"
invocation=$(systemctl --user show "$unit" -p InvocationID --value)
for attempt in {1..40}; do
    systemctl --user is-active --quiet "$unit" || break
    result=$(python3 -B "$stage/control_client.py" status) || result=failed
    case "$result" in
        "ok "*| "inactive "*) break ;;
    esac
    sleep 0.25
done
if systemctl --user is-active --quiet "$unit"; then
    case "$result" in
        "ok "*| "inactive "*) ;;
        *) echo "追踪服务已启动，但 Controller Utils 控制接口无响应。请退出旧版 Controller Utils 后重连。" >&2; exit 1 ;;
    esac
    python3 -IBu "$stage/setup_frame.py" audit all
    python3 -IBu "$stage/setup_frame.py" identity
    echo "FRAME_PUCK_READY $stage"
    while systemctl --user is-active --quiet "$unit"; do
        if read -r -t 2 seq action; then
            case "$seq" in ''|*[!0-9]*) continue ;; esac
            case "$action" in
              audit_*)
                if python3 -IBu "$stage/setup_frame.py" audit "${action#audit_}"; then
                    printf 'CU_REPLY %s audited\n' "$seq"
                else
                    printf 'CU_REPLY %s failed\n' "$seq"
                fi ;;
              status|recenter|acquire|enable|disable|brightness_up|brightness_down|smoothing_up|smoothing_down|route_pc|route_frame|route_active|route_native_active|route_restored|route_error)
                result=$(python3 -B "$stage/control_client.py" "$action") || result=failed
                printf 'CU_REPLY %s %s\n' "$seq" "$result" ;;
            esac
            continue
        else rc=$?; fi
        if [ "$rc" -le 128 ]; then exit 0; fi
    done
fi
log=$(journalctl --user -u "$unit" -n 8 --no-pager -o cat "_SYSTEMD_INVOCATION_ID=$invocation" || true)
printf '%s\n' "$log" >&2
if [[ "$log" == *"Controller Utils is already starting"* ]]; then
    echo "Controller Utils 已被其他实例占用，请在头显退出该实例后重连。" >&2
fi
exit 1
'''


class FrameConnection(threading.Thread):
    CHOICES = {"sf_bridge", "sf_acl", "sf_app", "sf_pair"}

    def __init__(self, events, profile, address, port, method="ssh", target="", user="steamos",
                 operation="connect", choices=None, item="all", identity_file=""):
        super().__init__(daemon=True)
        self.events = events
        self.profile, self.address, self.port = profile, address, port
        if operation not in ("connect", "cleanup", "verify", "audit"):
            raise ValueError("未知的头显操作")
        self.choices = set(choices or ())
        if (not self.choices <= self.CHOICES or (operation == "cleanup") != bool(self.choices)
                or ("sf_pair" in self.choices and method != "devkit")):
            raise ValueError("无效的清理范围或连接方式")
        self.operation = operation
        self.identity_file = identity_file if method != "password" else ""
        if "sf_pair" in self.choices and self.identity_file and Path(self.identity_file) != CLIENT_KEY:
            raise ValueError("只能撤销应用专用密钥的授权。")
        self.item = item
        self.report = None
        self.verified = False
        if operation in ("verify", "audit"):
            self.port = None
        self.method, self.target, self.user = method, target, user
        self.cancel = threading.Event()
        self.commands = queue.Queue()
        self.setup_actions = queue.Queue()
        self.native_context = None
        self.headset_id = None

    def run(self):
        process = None
        detail = "SSH 会话已结束"
        auth_lifetime = None
        try:
            env = None
            if self.method == "ssh":
                args = ssh_args(self.profile, self.address, self.port, self.identity_file)
            else:
                auth_lifetime = tempfile.TemporaryDirectory(prefix="frame-puck-auth-")
                args, env, self.user = interactive_ssh(
                    self.method, self.target, self.user, self.port, PORT, self.cancel,
                    lambda msg: self.events.put(("auth", msg)), auth_lifetime.name, cleanup=self.operation != "connect",
                    identity_file=self.identity_file)
            transport = args.copy()
            if self.operation == "verify":
                payload = b""
                args += ["python3 -IBu -c " + shlex.quote(VERIFY_FRAME)]
            elif self.operation == "audit":
                payload, command = audit_command(self.item)
                args.append(command)
            else:
                payload = frame_payload()
                options = sorted(self.choices)
                if "sf_pair" in self.choices:
                    options.append(pairing_digest())
                args += ["bash -c " + shlex.quote(REMOTE) + " frame-puck " +
                         shlex.join([str(len(payload)), self.operation, *options])]
            if self.cancel.is_set():
                return
            helper_dir = env["PATH"].split(os.pathsep, 1)[0] if env else None
            process = subprocess.Popen(args, cwd=helper_dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
            lines = queue.Queue()

            def read_lines():
                for raw in process.stdout:
                    lines.put(raw.decode("utf-8", errors="replace").strip())

            reader = threading.Thread(target=read_lines, daemon=True)
            reader.start()
            send_errors = []
            def send_payload():
                try:
                    process.stdin.write(payload)
                    process.stdin.flush()
                except OSError as error:
                    send_errors.append(error)

            writer = threading.Thread(target=send_payload, daemon=True)
            writer.start()
            ready = False
            phase = "login"
            pending = None
            next_status = 0
            sequence = 0
            startup_timeout = 30 if self.method == "ssh" else 120
            deadline = time.monotonic() + startup_timeout
            while not self.cancel.is_set():
                if process.poll() is not None:
                    reader.join(1)
                while not lines.empty():
                    line = lines.get_nowait()
                    if line.startswith("SF_ITEMS ") and self.operation != "verify":
                        self.report = parse_items(line)
                        if self.operation != "audit":
                            self.events.put(("items", self.report))
                        continue
                    if self.operation == "audit":
                        if line:
                            detail = line
                        continue
                    if self.operation == "verify":
                        if line == "SF_BRIDGE_ABSENT":
                            phase = "verified"
                        elif line:
                            detail = line
                        continue
                    if line == "SF_CHECK" and phase == "login":
                        phase = "checking"
                        deadline = time.monotonic() + (45 if self.operation == "connect" else 900)
                        self.events.put(("setup", phase))
                    elif line == "SF_CLEANED" and phase == "checking" and self.operation != "connect":
                        phase = "cleaned"
                    elif line.startswith("SF_WAIT ") and phase == "checking":
                        phase = line.split()[-1]
                        if phase not in ("install", "access", "blocked"):
                            raise ValueError("未知的头显配置状态")
                        deadline = None
                        self.events.put(("setup", phase))
                    elif line == "SF_SUDO" and phase == "checking":
                        phase = "password"
                        deadline = None
                        self.events.put(("setup", phase))
                    elif line == "SF_START" and phase == "checking" and self.operation == "connect":
                        phase = "starting"
                        deadline = time.monotonic() + 45
                        self.events.put(("setup", phase))
                    elif line.startswith("SF_ID ") and phase == "starting":
                        if re.fullmatch(r"SF_ID [0-9a-f]{64}", line):
                            self.headset_id = line[6:]
                    elif line.startswith("FRAME_PUCK_READY ") and phase == "starting":
                        remote_script = line.split(" ", 1)[1] + "/native_hid.py"
                        self.native_context = (transport, env, helper_dir, remote_script)
                        ready = True
                        self.events.put(("connected", self.profile if self.method == "ssh" else self.target))
                    elif line.startswith("CU_REPLY "):
                        fields = line.split()
                        if pending and len(fields) >= 3 and fields[1] == str(sequence):
                            if not pending.startswith("audit_"):
                                self.events.put(("control", (pending, fields[2:])))
                            elif fields[2:] != ["audited"]:
                                self.events.put(("audit_error", pending))
                            pending = None
                            next_status = time.monotonic() + 1
                    elif line:
                        detail = line
                        if not ready:
                            self.events.put(("log", line))
                if process.poll() is not None:
                    if reader.is_alive() or not lines.empty():
                        continue
                    if phase == "cleaned" and process.returncode == 0:
                        detail = ""
                    if phase == "verified" and process.returncode == 0:
                        self.verified = True
                        detail = ""
                    if self.operation == "audit" and process.returncode == 0 and self.report:
                        expected = set(SF_LABELS) if self.item == "all" else {self.item}
                        if set(self.report) == expected:
                            self.events.put(("items", self.report))
                            detail = ""
                    break
                if send_errors:
                    raise OSError(str(send_errors[0]))
                if not ready and deadline is not None and time.monotonic() > deadline:
                    raise TimeoutError("登录或启动头显追踪程序超时，请重试。")
                if not ready and deadline is None:
                    try:
                        response = self.setup_actions.get_nowait()
                    except queue.Empty:
                        self.cancel.wait(0.1)
                        continue
                    if (phase != "password" and response not in ("configure", "skip", "check")
                            and not (response.startswith("audit_") and response[6:] in SF_LABELS)):
                        raise ValueError("未知的配置操作")
                    process.stdin.write(response.encode("utf-8") + b"\n")
                    process.stdin.flush()
                    del response
                    phase = "checking"
                    deadline = time.monotonic() + 900
                if pending and time.monotonic() >= reply_deadline:
                    self.events.put(("audit_error", pending) if pending.startswith("audit_")
                                    else ("control", (pending, ["timeout"])))
                    pending = None
                    next_status = time.monotonic() + 3
                if ready and not pending:
                    try:
                        pending = self.commands.get_nowait()
                    except queue.Empty:
                        if time.monotonic() >= next_status:
                            pending = "status"
                    if pending:
                        sequence += 1
                        reply_deadline = time.monotonic() + (20 if pending.startswith("audit_") else 5)
                        process.stdin.write(f"{sequence} {pending}\n".encode("ascii"))
                        process.stdin.flush()
                self.cancel.wait(0.1)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            detail = str(error)
        finally:
            if auth_lifetime:
                auth_lifetime.cleanup()
            if process:
                if writer.is_alive():
                    process.terminate()
                writer.join()
                try:
                    process.stdin.close()
                except OSError:
                    pass
                try:
                    process.wait(4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                reader.join()
                process.stdout.close()
            self.events.put(("disconnected", "" if self.cancel.is_set() else detail))
