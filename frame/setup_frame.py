"""Preflight and explicitly requested repairs, run as the SSH user before startup."""
import json
import os
from pathlib import Path
import platform
import runpy
import signal
import shutil
import subprocess
import sys
import tarfile
import tempfile


BASE = Path.home() / ".local/share/controller-utils"
VERSION = "0.4.2"
DEVICES = (("/dev/uhid", os.O_RDWR), ("/dev/uinput", os.O_WRONLY))


def inspect_app():
    app = BASE / "app"
    release = app / "release.json"
    if release.is_file():
        try:
            version = json.loads(release.read_bytes())["version"]
        except (KeyError, TypeError, ValueError):
            print("Controller Utils 版本信息损坏，请核对已安装的版本。")
            return "blocked"
        if version != VERSION:
            print(f"当前 Controller Utils 为 {version}，桥接需要 {VERSION}。请核对版本后重新检查。")
            return "blocked"
    elif app.exists() and any(app.iterdir()):
        print("现有 Controller Utils 目录缺少版本信息，请先核对安装目录。")
        return "blocked"
    required = (app / "optical/frame_camera_runtime.py", app / "optical/frame_camera_hook.so",
                app / "optical/frame_input_hook.so", BASE / "app-data/camera-calibration.json")
    missing = [path.name for path in required if not path.is_file()]
    if not os.access(app / "controller-utils", os.X_OK) or missing:
        print("需要安装或修复 Controller Utils v0.4.2。" +
              ("缺少 " + "、".join(missing) if missing else "主程序不可执行。"))
        return "install"
    print("通过  Controller Utils v0.4.2、相机组件和校准文件")
    return "ready"


def inspect_devices():
    repairs = []
    for name, flags in DEVICES:
        try:
            os.close(os.open(name, flags | os.O_NONBLOCK | os.O_NOFOLLOW))
            print(f"通过  {name} 可打开")
        except FileNotFoundError:
            print(f"缺少  {name}，需要加载对应的内核模块。")
            repairs.append(name)
        except PermissionError:
            print(f"待授权  当前用户无法打开 {name}")
            repairs.append(name)
    return repairs


def inspect():
    if platform.machine() != "aarch64" or os.geteuid() == 0:
        raise RuntimeError("请以普通用户连接 ARM64 Steam Frame。")
    subprocess.run(["systemctl", "--user", "show-environment"], stdout=subprocess.DEVNULL,
                   check=True, timeout=8)
    print("通过  ARM64 系统与用户服务管理器")
    plan = inspect_app()
    devices = inspect_devices()
    if plan == "ready" and devices:
        plan = "access"
    return plan, devices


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


def install():
    # Use the bundled upstream verifier, pinned release and the matching OS channel.
    bootstrap = runpy.run_path(str(Path(__file__).with_name("bootstrap.py")))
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
        print("通过  发布签名与安装包校验。准备安装，Steam 和 SteamVR 将重启。")
        authorize()
        # Keep the same parent for sudo's non-TTY timestamp during the signed installer.
        installer = package / "install.py"
        previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        try:
            runpy.run_path(str(installer))["main"]()
        finally:
            signal.signal(signal.SIGHUP, previous)
        print("完成  Controller Utils 安装")


def repair_devices(devices):
    for name in devices:
        path = Path(name)
        if not path.exists():
            subprocess.run(["sudo", "-n", "modprobe", path.name], check=True, timeout=15)
            subprocess.run(["udevadm", "settle", "--timeout=5"], check=True, timeout=8)
        if path.is_symlink() or not path.is_char_device():
            raise RuntimeError(f"{name} 不是预期的字符设备。")
        if not shutil.which("setfacl"):
            raise RuntimeError("头显缺少 setfacl，无法设置临时设备权限。")
        access = "rw" if name == "/dev/uhid" else "w"
        subprocess.run(["sudo", "-n", "setfacl", "-m", f"u:{os.getuid()}:{access}", name],
                       check=True, timeout=15)
        print(f"完成  已为当前用户设置 {name} 临时权限")


def main():
    while True:
        print("正在检查 Steam Frame…")
        plan, devices = inspect()
        if plan == "ready":
            print("通过  头显环境可用，正在启动追踪服务。")
            return
        print("SF_WAIT " + plan, flush=True)
        command = sys.stdin.buffer.readline()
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
    main()
