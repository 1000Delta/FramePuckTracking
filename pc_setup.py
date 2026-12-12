"""Local environment checks and app-scoped configuration changes."""
import ctypes
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from frame_pairing import CLIENT_KEY, ensure_key, frame_host, system_directory, ssh_tool
from input_route import CONFIG_DIR, SHORTCUT, saved_shortcut
from windows_hid import steam_sdl


CONNECTION = CONFIG_DIR / "connection.json"
PREFERENCE = CONFIG_DIR / "input-device.json"


def verify_clients():
    with tempfile.TemporaryDirectory() as work:
        for command in ([ssh_tool(), "-V"], [ssh_tool("ssh-keygen"), "-q", "-t", "ed25519", "-N", "",
                                              "-f", str(Path(work) / "test")]):
            subprocess.run(command, input=b"", capture_output=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW, check=True)


def ssh_missing():
    try:
        ssh_tool()
        return False
    except OSError:
        return True


def install_ssh():
    if not ssh_missing():
        return "系统已提供 OpenSSH 客户端，无需重复安装。"
    # Only the system DISM process is elevated. Its path and arguments are fixed.
    system = system_directory()
    powershell = system / "WindowsPowerShell/v1.0/powershell.exe"
    script = r"""
$ErrorActionPreference = 'Stop'
try {
    $dism = Join-Path ([Environment]::SystemDirectory) 'dism.exe'
    $process = Start-Process -FilePath $dism -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList '/Online /Add-Capability /CapabilityName:OpenSSH.Client~~~~0.0.1.0 /NoRestart'
    exit $process.ExitCode
} catch {
    if ($_.Exception.NativeErrorCode -eq 1223 -or $_.Exception.InnerException.NativeErrorCode -eq 1223) { exit 1223 }
    exit 1
}
"""
    result = subprocess.run([str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                            cwd=system, stdin=subprocess.DEVNULL, capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=900)
    if result.returncode == 1223:
        return "已取消 Windows 管理员授权。"
    if result.returncode == 3010:
        return "Windows 需要重启才能完成 OpenSSH 安装。请重启后复查。"
    if result.returncode:
        raise OSError(f"安装 OpenSSH 失败（0x{result.returncode & 0xffffffff:08X}）。请检查 Windows 更新服务，或在系统「可选功能」中安装 OpenSSH 客户端。")
    verify_clients()
    return "已安装并验证 Windows OpenSSH 客户端。"


def inspect_pc():
    checks = []
    try:
        library = ctypes.CDLL(str(steam_sdl()))
        for symbol in ("SDL_hid_init", "SDL_hid_open_path", "SDL_hid_read_timeout",
                       "SDL_hid_get_feature_report", "SDL_hid_send_feature_report"):
            getattr(library, symbol)
        checks.append("通过   Steam 和 SDL3 手柄接口")
    except (OSError, AttributeError):
        checks.append("需处理   请安装或更新桌面 Steam，再重新检查。")
    try:
        ssh = Path(ssh_tool())
        version = subprocess.run([str(ssh), "-V"], capture_output=True, timeout=8,
                                 creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        if b"OpenSSH" not in version.stderr + version.stdout:
            raise OSError("SSH 版本检查失败")
        checks.append("通过   系统 OpenSSH 和配对工具")
    except (OSError, subprocess.SubprocessError) as error:
        checks.append(f"需处理   SSH 检查失败，{error}")
    try:
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent / "build"))
        if not (root / "FrameAskPass.exe").is_file():
            raise OSError("缺少授权窗口")
        binary = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "build/controller-utils-pc-puck-arm64"
        with binary.open("rb") as source:
            header = source.read(20)
        if header[:4] != b"\x7fELF" or header[18:20] != b"\xb7\0":
            raise OSError("头显程序架构错误")
        checks.append("通过   授权窗口和 ARM64 头显程序")
    except OSError as error:
        checks.append(f"需处理   {error}，请重新下载完整的 EXE。")
    if CLIENT_KEY.is_file() and CLIENT_KEY.with_suffix(".pub").is_file():
        checks.append("已有   本机开发者配对密钥")
    else:
        checks.append("可选   首次开发者配对时创建本机密钥")
    shortcut = saved_shortcut()
    if shortcut:
        checks.append("已登记   通用模式的 Steam 快捷方式")
    else:
        checks.append("可选   通用模式需要将当前 EXE 添加为非 Steam 游戏，启用游戏手柄布局后从库启动一次。")
    return "\n".join(checks)


def save_connection(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(settings), encoding="utf-8")
    temporary.replace(path)


def configure_pc(settings):
    try:
        steam_sdl()
    except OSError:
        raise OSError("请先安装或更新桌面 Steam。") from None
    ssh_tool()
    if settings["method"] in ("devkit", "password"):
        frame_host(settings["target"])
    if settings["method"] == "devkit":
        ensure_key(CLIENT_KEY)
    save_connection(CONNECTION, settings)
    return "本机设置已保存。请在「配置头显」连接并检查 Steam Frame。"


PC_CHOICES = {"pc_cache", "pc_links", "pc_prefs", "pc_key"}


def clear_links():
    if not getattr(sys, "frozen", False):
        return 0
    system = system_directory()
    # Only shortcuts launching this exact EXE without extra arguments.
    script = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$count = 0
foreach ($folder in 'DesktopDirectory','Programs') {
    $root = [Environment]::GetFolderPath($folder)
    if (-not $root -or -not (Test-Path -LiteralPath $root)) { continue }
    foreach ($file in Get-ChildItem -LiteralPath $root -File -Filter '*.lnk') {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $link = $shell.CreateShortcut($file.FullName)
        if ($link.TargetPath -eq $env:FRAME_PUCK_EXE -and !$link.Arguments) {
            Remove-Item -LiteralPath $file.FullName
            $count++
        }
    }
}
$count
"""
    import os
    result = subprocess.run([str(system / "WindowsPowerShell/v1.0/powershell.exe"),
                             "-NoProfile", "-NonInteractive", "-Command", script],
                            env=dict(os.environ, FRAME_PUCK_EXE=str(Path(sys.executable).resolve())),
                            cwd=system, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise OSError("无法清理 Windows 快捷方式，请检查当前用户的桌面和开始菜单权限。")
    return int(result.stdout.strip())


def clear_pc(choices):
    if not choices or not set(choices) <= PC_CHOICES:
        raise ValueError("请选择有效的本机清理项。")
    files = []
    results = []
    if "pc_cache" in choices:
        files.append(SHORTCUT)
        results.append("接收器缓存")
    if "pc_prefs" in choices:
        files.extend([CONNECTION, PREFERENCE])
        results.append("连接与输入偏好")
    if "pc_key" in choices:
        public = CLIENT_KEY.with_suffix(".pub")
        if CLIENT_KEY.is_symlink() or public.is_symlink():
            raise OSError("配对密钥是符号链接，已停止清理。")
        if CLIENT_KEY.exists():
            result = subprocess.run([ssh_tool("ssh-keygen"), "-y", "-P", "", "-f", str(CLIENT_KEY)],
                                    stdin=subprocess.DEVNULL, capture_output=True, check=True,
                                    timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.stdout.split()[:2] != public.read_bytes().split()[:2]:
                raise OSError("配对密钥不匹配，已停止清理。")
        files.extend([CLIENT_KEY, public])
        results.append("本机专用密钥")
    if "pc_links" in choices:
        results.append(f"Windows 快捷方式 {clear_links()} 个")
    for path in files:
        path.unlink(missing_ok=True)
    return "已处理 · " + "、".join(results) + "。"
