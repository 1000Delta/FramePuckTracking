"""Preflight and explicitly requested repairs, run as the SSH user before startup."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import signal
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile


BASE = Path.home() / ".local/share/controller-utils"
STATE = BASE.parent / "frame-puck-tracking"
VERSION = "0.4.2"
DEVICES = (("/dev/uhid", os.O_RDWR), ("/dev/uinput", os.O_WRONLY))


SF_LABELS = {
    "host": "Steam Frame 系统", "manager": "用户服务管理器", "version": "Controller Utils 版本",
    "stock": "原版主程序", "launcher": "原版启动器", "runtime": "相机运行脚本",
    "camera": "相机组件", "input": "输入组件", "driver": "SteamVR 原生驱动",
    "calibration": "相机校准数据", "cam_config": "SteamVR 相机服务配置", "input_config": "Steam 输入服务配置",
    "udev": "手柄设备规则", "keep": "系统更新保留规则", "desktop": "头显应用快捷方式",
    "uhid": "原生输入 · /dev/uhid", "uinput": "通用输入 · /dev/uinput",
    "bridge": "PC Puck 桥接版", "service": "桥接服务", "control": "控制接口", "sessions": "会话文件",
}
APP_ROWS = ("version", "stock", "launcher", "runtime", "camera", "input", "driver", "calibration",
            "cam_config", "input_config")


def arm_binary(path, executable=False):
    data = path.read_bytes()
    if (len(data) < 64 or data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\0"
            or (executable and not os.access(path, os.X_OK))):
        return False
    # A truncated file can still have a valid ELF magic and machine type.
    phoff, shoff = struct.unpack_from("<QQ", data, 32)
    entry, count, section, sections = struct.unpack_from("<HHHH", data, 54)
    return (entry >= 56 and count > 0 and phoff + entry * count <= len(data)
            and shoff + section * sections <= len(data)
            and all(offset + size <= len(data) for offset, size in
                    (struct.unpack_from("<Q16xQ", data, phoff + index * entry + 8) for index in range(count))))


def probe_item(key, stage=None, expected=None):
    app = BASE / "app"
    if key == "host":
        if platform.machine() != "aarch64" or os.geteuid() == 0:
            return "warn", "需 ARM64 普通用户"
        variant = subprocess.check_output(["atomupd-manager", "tracked-variant"], timeout=6, text=True)
        return ("ok", "ARM64 · VR") if variant.strip() == "vr" else ("warn", "系统类型不符")
    if key == "manager":
        subprocess.run(["systemctl", "--user", "show-environment"], stdout=subprocess.DEVNULL,
                       check=True, timeout=6)
        return "ok", "可用"
    if key == "version":
        version = json.loads((app / "release.json").read_bytes())["version"]
        if version != VERSION:
            return "warn", f"版本不匹配 · {str(version)[:24]}"
        return "ok", "v" + VERSION
    if key in ("stock", "launcher", "camera", "input", "driver", "bridge"):
        files = {"stock": app / "controller-utils", "launcher": BASE / "controller-utils",
                 "camera": app / "optical/frame_camera_hook.so", "input": app / "optical/frame_input_hook.so",
                 "driver": BASE / "native-driver/bin/linuxarm64/driver_controllerutils_native.so",
                 "bridge": app / "controller-utils-pc-puck"}
        path = files[key]
        if not arm_binary(path, key in ("stock", "launcher", "bridge")):
            return "warn", "文件不完整或权限异常"
        if key == "bridge":
            if stage is not None:
                expected = hashlib.sha256((stage / "controller-utils-pc-puck-arm64").read_bytes()).hexdigest()
            if not expected or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                return "warn", "需重新部署"
        return "ok", "已安装"
    if key == "runtime":
        path = app / "optical/frame_camera_runtime.py"
        data = path.read_bytes()
        if not data.strip():
            return "warn", "脚本为空"
        compile(data, str(path), "exec")
        return "ok", "已安装"
    if key == "calibration":
        data = json.loads((BASE / "app-data/camera-calibration.json").read_bytes())
        if not isinstance(data, dict) or not data.get("rig") or not data.get("device"):
            return "warn", "校准数据不完整"
        return "ok", "已配置"
    if key in ("cam_config", "input_config"):
        units = BASE.parent / "systemd/user"
        data = BASE / "app-data"
        checks = ([(units / "steamvr.service.d/90-controller-utils-camera.conf", "camera-hook.env"),
                   (units / "controller-utils-camera-environment.service", "frame_camera_environment.py"),
                   (app / "frame_camera_environment.py", "LD_PRELOAD"),
                   (data / "camera-hook.env", "frame_camera_hook.so")] if key == "cam_config" else
                  [(units / "steam.service.d/90-controller-utils-input.conf", "input-hook.env"),
                   (data / "input-hook.env", "frame_input_hook.so")])
        existing = sum(path.is_file() for path, _ in checks)
        if not existing:
            return "missing", "未安装"
        if existing != len(checks) or any(token not in path.read_text() for path, token in checks):
            return "warn", "配置不完整"
        return "ok", "已配置"
    if key in ("udev", "keep", "desktop"):
        path, token = {
            "udev": (Path("/etc/udev/rules.d/70-controller-utils.rules"), "28DE"),
            "keep": (Path("/etc/atomic-update.conf.d/controller-utils-frame.conf"), "controller-utils"),
            "desktop": (BASE.parent / "applications/org.controllerutils.frame.desktop", "controller-utils"),
        }[key]
        return ("ok", "已安装") if token in path.read_text() else ("warn", "内容异常")
    if key in ("uhid", "uinput"):
        name, flags = next(d for d in DEVICES if Path(d[0]).name == key)
        try:
            os.close(os.open(name, flags | os.O_NONBLOCK | os.O_NOFOLLOW))
        except PermissionError:
            return "missing", "未授权"
        except FileNotFoundError:
            return "missing", "设备不存在"
        receipt = STATE / (key + ".json")
        if receipt.is_file():
            saved = json.loads(receipt.read_bytes())
            if saved["device"] == device_stamp(Path(name)) and not saved.get("after"):
                return "warn", "授权中断 · 请重启头显"
        return "ok", "可用"
    if key == "service":
        result = subprocess.run(["systemctl", "--user", "is-active", "frame-puck-live.service"],
                                capture_output=True, text=True, timeout=5)
        state = result.stdout.strip()
        if state == "active" and not result.returncode:
            return "ok", "运行中"
        if state in ("inactive", "unknown"):
            return "idle", "未运行"
        return "warn", "启动失败" if state == "failed" else "状态异常"
    if key == "control":
        import socket
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(1)
            try:
                peer.connect(f"\0frame-puck-control-v1-{os.getuid()}")
            except ConnectionRefusedError:
                return "idle", "未连接"
            peer.sendall(b"status")
            if peer.recv(96).startswith((b"ok ", b"inactive ")):
                return "ok", "可用"
        return "warn", "响应异常"
    if key == "sessions":
        # Exclude the current SSH staging area and the actual running service's workspace.
        active = set()
        if stage is not None:
            active.add(stage)
        if stage is None and STATE.is_dir() and any(STATE.glob("session.*")):
            result = subprocess.run(["systemctl", "--user", "show", "frame-puck-live.service",
                                     "-p", "MainPID", "--value"], text=True, capture_output=True, timeout=5)
            pid = result.stdout.strip()
            if pid.isdigit() and int(pid) > 1:
                for entry in (Path("/proc") / pid / "environ").read_bytes().split(b"\0"):
                    if entry.startswith(b"FRAME_PUCK_CAMERA_RUNTIME="):
                        active.add(Path(os.fsdecode(entry.split(b"=", 1)[1])).parent)
        stale = sum(1 for p in STATE.glob("session.*") if p not in active)
        stale += sum(1 for _ in app.glob(".controller-utils-pc-puck.*"))
        return ("warn", f"{stale} 项残留") if stale else ("ok", "无残留")
    raise ValueError("未知的检查项")


def scan_items(keys=None, stage=None, expected=None):
    report = {}
    for key in keys or SF_LABELS:
        try:
            report[key] = probe_item(key, stage, expected)
        except FileNotFoundError:
            report[key] = ("missing", "未安装" if key != "calibration" else "缺少校准")
        except (KeyError, ValueError, TypeError, SyntaxError):
            report[key] = ("warn", "数据损坏")
        except (OSError, subprocess.SubprocessError) as error:
            report[key] = ("warn", "检测失败")
            print(f"{SF_LABELS[key]}  {error}")
    return report


def publish_items(items):
    print("SF_ITEMS " + json.dumps(items, ensure_ascii=False), flush=True)


def stage_path():
    return Path(__file__).resolve().parent if "__file__" in globals() else None


def inspect_app(items=None):
    items = items or scan_items(APP_ROWS)
    if items["version"][0] == "warn":
        print("Controller Utils 版本信息损坏或不兼容，已保留原版。")
        return "blocked"
    app = BASE / "app"
    if items["version"][0] == "missing" and app.exists() and any(app.iterdir()):
        print("原版目录不完整且无版本信息，请先核对安装目录。")
        return "blocked"
    failed = [SF_LABELS[k] for k in APP_ROWS if items[k][0] != "ok"]
    if failed:
        print("需要安装或修复 Controller Utils v0.4.2。" + "、".join(failed))
        return "install"
    print("通过  Controller Utils v0.4.2、相机组件、驱动和校准文件")
    return "ready"


def device_repairs(items):
    return [name for name, _ in DEVICES if items[Path(name).name][0] == "missing"]


def inspect_devices():
    return device_repairs(scan_items(["uhid", "uinput"]))


def inspect():
    print("正在检查 Steam Frame…")
    items = scan_items(stage=stage_path())
    publish_items(items)
    if any(items[k][0] != "ok" for k in ("host", "manager")):
        raise RuntimeError("无法确认头显系统或用户服务，请检查登录目标和用户名。")
    plan = inspect_app(items)
    if any(items[key][0] == "warn" for key in ("uhid", "uinput")):
        print("设备或权限记录异常，请核对后重新检查。")
        return "blocked", []
    devices = device_repairs(items)
    if plan == "ready" and devices:
        plan = "access"
    return plan, devices


def owns_instance_lock(proc, lock):
    """Match the kernel's live flock, not just the PID left in app.lock."""
    for fd in (proc / "fdinfo").iterdir():
        try:
            lines = fd.read_text().splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            fields = line.split()
            if (len(fields) < 7 or fields[0] != "lock:" or
                    fields[2:6] != ["FLOCK", "ADVISORY", "WRITE", proc.name]):
                continue
            major, minor, inode = fields[6].split(":")
            if (int(inode) == lock.st_ino and os.makedev(int(major, 16), int(minor, 16)) == lock.st_dev):
                return True
    return False


def is_background_owner(proc, lock):
    original = BASE / "app/controller-utils"
    return (proc.stat().st_uid == os.getuid() and not original.is_symlink()
            and (proc / "exe").samefile(original)
            and (proc / "cmdline").read_bytes().split(b"\0")[1:] == [b"--background", b""]
            and owns_instance_lock(proc, lock))


def handoff_background():
    """Temporarily yield the stock instance to the PC build without changing autostart."""
    import fcntl
    import select

    path = BASE / "app-data/app.lock"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as stream:
        lock = os.fstat(fd)
        if not stat.S_ISREG(lock.st_mode) or lock.st_uid != os.getuid() or lock.st_nlink != 1:
            raise RuntimeError("无法核实 Controller Utils 的实例锁，已停止启动。")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            pass
        raw = stream.read(64)
        if not raw.isdigit() or int(raw) <= 1:
            raise RuntimeError("Controller Utils 正在启动，请稍后重连。")
        pid = int(raw)
        process = os.pidfd_open(pid)
        try:
            if not is_background_owner(Path("/proc") / str(pid), lock):
                raise RuntimeError("其他 Controller Utils 实例正在使用中，请在头显退出后重连。")
            # The upstream SignalQueue handles SIGTERM by closing the app normally.
            signal.pidfd_send_signal(process, signal.SIGTERM)
            watcher = select.poll()
            watcher.register(process, select.POLLIN)
            if not watcher.poll(8000):
                raise RuntimeError("原版 Controller Utils 未及时退出，请稍后重连。")
            return True
        finally:
            os.close(process)


def authorize():
    # Only the password response is consumed here. Never forward the control stream to sudo.
    print("SF_SUDO", flush=True)
    password = sys.stdin.buffer.readline()
    if not password or password == b"\n":
        raise RuntimeError("已取消 sudo 授权。")
    result = subprocess.run(["sudo", "-S", "-p", "", "-v"], input=password, timeout=30)
    if result.returncode:
        raise RuntimeError("sudo 授权失败，请检查头显用户密码和 sudo 权限。")
    print("通过  sudo 授权")


def write_receipt(path, data):
    STATE.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE, delete=False) as output:
        json.dump(data, output)
    os.replace(output.name, path)


def app_digest():
    return hashlib.sha256((BASE / "app/controller-utils").read_bytes()).hexdigest()


def install(uninstall=False):
    # Use the bundled upstream verifier, pinned release and the matching OS channel.
    receipt = STATE / "installed.json"
    fresh = not any(os.path.lexists(BASE / name) for name in ("app", "controller-utils", "native-driver"))
    if uninstall:
        if not receipt.is_file() or not (BASE / "app/controller-utils").is_file():
            print("保留  未找到本应用首次安装 Controller Utils 的记录。")
            return
        installed = json.loads(receipt.read_bytes())
        binary = BASE / "app/controller-utils"
        if (binary.is_symlink() or binary.parent.is_symlink() or installed["digest"] != app_digest()
                or installed["file"] != [binary.stat().st_ino, binary.stat().st_mtime_ns]):
            raise RuntimeError("Controller Utils 已更改，已保留现有安装。")
        channel = installed["channel"]
    bootstrap = runpy.run_path(str(Path(__file__).with_name("bootstrap.py")))
    if not uninstall:
        channel = bootstrap["frame_channel"]()
    if channel not in ("stable", "beta") or bootstrap["frame_setting"]("tracked-variant") != "vr":
        raise RuntimeError("自动安装支持 Steam Frame 的 Stable 和 Beta 分支。其他分支请使用上游交互安装器。")
    with tempfile.TemporaryDirectory(prefix="frame-puck-install-") as temp:
        work = Path(temp)
        key = work / "public.pem"
        key.write_text(bootstrap["PUBLIC_KEY"])
        print(f"正在下载并验证 Controller Utils v{VERSION} · {channel} …")
        manifest = bootstrap["fetch_manifest"](work, key, channel, "v" + VERSION)
        archive = bootstrap["fetch_bundle"](work, manifest)
        package = bootstrap["unpack_package"](work, manifest, archive)
        print("通过  发布签名与安装包校验。Steam 和 SteamVR 将重启。")
        authorize()
        # Keep the same parent for sudo's non-TTY timestamp during the signed installer.
        installer = package / "install.py"
        previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        original = sys.argv
        try:
            sys.argv = [str(installer)] + (["--uninstall"] if uninstall else [])
            runpy.run_path(str(installer))["main"]()
        finally:
            sys.argv = original
            signal.signal(signal.SIGHUP, previous)
        if uninstall:
            receipt.unlink(missing_ok=True)
            print("完成  已通过上游卸载器移除 Controller Utils，保留校准数据。")
        else:
            if fresh:
                info = (BASE / "app/controller-utils").stat()
                write_receipt(receipt, {"digest": app_digest(), "channel": channel,
                                        "file": [info.st_ino, info.st_mtime_ns]})
            print("完成  Controller Utils 安装")


def device_stamp(path):
    info = path.stat()
    return [Path("/proc/sys/kernel/random/boot_id").read_text().strip(), info.st_dev, info.st_ino]


def acl(path):
    return subprocess.check_output(["getfacl", "-cnEp", str(path)], text=True, timeout=8).strip()


def acl_entry(text, prefix):
    return next((line[len(prefix):] for line in text.splitlines() if line.startswith(prefix)), None)


def restore_devices():
    authorized = False
    for name, _ in DEVICES:
        path = Path(name)
        receipt = STATE / (path.name + ".json")
        if not receipt.is_file():
            continue
        saved = json.loads(receipt.read_bytes())
        if not path.exists() or path.is_symlink() or not path.is_char_device() or device_stamp(path) != saved["device"]:
            print(f"跳过  {name} 已重建，旧授权已失效。")
            receipt.unlink()
            continue
        current = acl(path)
        if current == saved["before"]:
            receipt.unlink()
            continue
        if current != saved.get("after"):
            raise RuntimeError(f"{name} 权限在授权后有其他变更，请重启头显以释放临时权限。")
        if not authorized:
            authorize()
            authorized = True
        prefix = f"user:{os.getuid()}:"
        old = acl_entry(saved["before"], prefix)
        mask = acl_entry(saved["before"], "mask::")
        if any(value and not re.fullmatch(r"[r-][w-][x-]", value) for value in (old, mask)):
            raise RuntimeError("设备权限记录无效。")
        args = ["-m", prefix + old] if old else ["-x", prefix[:-1]]
        if mask:
            args += ["-m", "mask::" + mask]
        else:
            args += ["-x", "mask::"]
        subprocess.run(["sudo", "-n", "setfacl", "-n", *args, name], check=True, timeout=15)
        if acl(path) != saved["before"]:
            raise RuntimeError(f"{name} 权限恢复校验失败。")
        receipt.unlink()
        print(f"完成  已恢复 {name} 原权限")


def repair_devices(devices):
    for name in devices:
        path = Path(name)
        if not path.exists():
            subprocess.run(["sudo", "-n", "modprobe", path.name], check=True, timeout=15)
            subprocess.run(["udevadm", "settle", "--timeout=5"], check=True, timeout=8)
        if path.is_symlink() or not path.is_char_device():
            raise RuntimeError(f"{name} 不是预期的字符设备。")
        if not all(shutil.which(tool) for tool in ("getfacl", "setfacl")):
            raise RuntimeError("头显缺少 ACL 工具，可跳过并在原生模式使用单次授权。")
        before = acl(path)
        stamp = device_stamp(path)
        access = "rw" if name == "/dev/uhid" else "w"
        receipt = STATE / (path.name + ".json")
        write_receipt(receipt, {"device": stamp, "before": before, "after": None})
        subprocess.run(["sudo", "-n", "setfacl", "-m", f"u:{os.getuid()}:{access}", name],
                       check=True, timeout=15)
        write_receipt(receipt,
                      {"device": stamp, "before": before, "after": acl(path)})
        print(f"完成  已为当前用户设置 {name} 临时权限")


def revoke_pairing(digest):
    # Match only the exact RSA key and machine label registered by this app.
    path = Path.home() / ".ssh/authorized_keys"
    manual = "无法确认专用授权。请在头显开发者设置中撤销此主机。"
    if (not re.fullmatch(r"[0-9a-f]{64}", digest) or path.is_symlink() or path.parent.is_symlink()
            or not path.is_file() or path.stat().st_uid != os.getuid() or path.stat().st_nlink != 1):
        raise RuntimeError(manual)
    original = path.read_bytes()
    lines = original.splitlines(keepends=True)
    matches = [line for line in lines
               if re.fullmatch(rb"ssh-rsa [A-Za-z0-9+/]+=* FramePuck@[A-Za-z0-9_.-]{1,40}", line.strip())
               and hashlib.sha256(line.strip()).hexdigest() == digest]
    if len(matches) != 1:
        raise RuntimeError(manual)
    lines.remove(matches[0])
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        output.write(b"".join(lines))
    temp = Path(output.name)
    try:
        if path.is_symlink() or path.read_bytes() != original:
            raise RuntimeError(manual)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    print("完成  已撤销本机专用公钥，保留其他主机的授权。")


def clean_bridge():
    print("正在清理 Frame Puck 桥接配置…")
    binary = BASE / "app/controller-utils-pc-puck"
    if binary.is_file():
        if binary.is_symlink() or binary.parent.is_symlink() or b"frame-puck-control-v1-" not in binary.read_bytes():
            raise RuntimeError("无法确认专用程序的来源，已保留该文件。")
        binary.unlink()
        print("完成  已移除 Controller Utils 的 PC Puck 专用副本。")
    stage = Path(__file__).resolve().parent
    allowed = {"bundle", "run-frame.sh", "controller-utils-pc-puck-arm64", "control_client.py",
               "native_hid.py", "puck_camera_runtime.py", "frame_camera_worker.py",
               "frame_palm_bootstrap.py", "setup_frame.py", "bootstrap.py"}
    for directory in STATE.glob("session.??????"):
        if directory.is_symlink() or not directory.is_dir() or directory.resolve() == stage:
            continue
        files = list(directory.iterdir())
        if all(p.name in allowed and p.is_file() and not p.is_symlink() for p in files):
            for path in files:
                path.unlink()
            directory.rmdir()
    if probe_item("sessions", stage)[0] != "ok":
        print("保留  仍有无法确认来源的会话或临时文件，请查看会话文件状态。")
    else:
        print("完成  已清理头显桥接程序和残留会话。")


def clean_frame(options):
    if platform.machine() != "aarch64" or os.geteuid() == 0:
        raise RuntimeError("请以普通用户连接 ARM64 Steam Frame。")
    choices = set(options)
    if "sf_pair" in choices:
        digest = options[-1]
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("无法验证待撤销的专用公钥。")
        choices.remove(digest)
    if not choices or not choices <= {"sf_bridge", "sf_acl", "sf_app", "sf_pair"}:
        raise ValueError("请确认清理范围。")
    if "sf_acl" in choices:
        restore_devices()
        print("完成  设备权限记录已检查。无记录的旧版临时授权可通过重启释放。")
    if "sf_bridge" in choices:
        clean_bridge()
    if "sf_app" in choices:
        install(uninstall=True)
    if "sf_pair" in choices:
        revoke_pairing(digest)


def main():
    while True:
        plan, devices = inspect()
        if plan == "ready":
            print("通过  头显环境可用，正在启动追踪服务。")
            return
        while True:
            print("SF_WAIT " + plan, flush=True)
            command = sys.stdin.buffer.readline()
            if not command.startswith(b"audit_"):
                break
            key = command[6:].strip().decode("ascii")
            if key not in SF_LABELS:
                raise ValueError("未知检查项")
            publish_items(scan_items([key], stage_path()))
        if not command:
            sys.exit(1)
        if command == b"skip\n" and plan == "access":
            print("已跳过设备授权，部分输入功能可能需要单次授权。")
            return
        if command != b"configure\n" or plan == "blocked":
            continue
        try:
            if plan == "install":
                install()
                devices = inspect_devices()
            else:
                authorize()
            repair_devices(devices)
            print("配置命令执行完毕，正在重新检查。")
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError,
                tarfile.TarError) as error:
            print(f"配置失败  {error}")


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["audit"]:
            key = sys.argv[2]
            if key != "all" and key not in SF_LABELS:
                raise ValueError("未知检查项")
            publish_items(scan_items(None if key == "all" else [key], stage_path(),
                                     sys.argv[3] if len(sys.argv) > 3 else None))
        elif sys.argv[1:] == ["handoff"]:
            if handoff_background():
                print("resume")
        elif sys.argv[1:] == ["identity"]:
            try:
                data = json.loads((BASE / "app-data/camera-calibration.json").read_bytes())
                serial = data["device"]["device_serial_number"]
                if isinstance(serial, str) and serial:
                    print("SF_ID " + hashlib.sha256(serial.encode()).hexdigest())
            except (OSError, ValueError, KeyError, TypeError):
                pass
        elif sys.argv[1:2] == ["cleanup"]:
            try:
                clean_frame(sys.argv[2:])
            finally:
                publish_items(scan_items(stage=stage_path()))
        else:
            main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError, tarfile.TarError) as error:
        sys.exit(f"头显操作失败  {error}")
