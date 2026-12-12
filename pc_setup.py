"""Local environment checks and app-scoped configuration changes."""
import ctypes
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from frame_pairing import CLIENT_KEY, ensure_key, frame_host, system_directory, ssh_tool, pairing_digest, selected_key
from input_route import CONFIG_DIR, SHORTCUT, is_shortcut, library_shortcut
from windows_hid import steam_sdl, steam_file
from frame.setup_frame import arm_binary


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


PC_LABELS = {
    "steam": "桌面 Steam", "sdl": "SDL3 手柄接口", "ssh": "Windows OpenSSH", "keygen": "SSH 密钥工具",
    "askpass": "授权窗口", "binary": "内置 ARM64 桥接程序", "auth": "当前头显授权密钥", "pair": "应用专用密钥（可选）",
    "shortcut": "Steam 库快捷方式（通用模式）", "cache": "接收器登记缓存",
    "links": "桌面快捷方式", "menu": "开始菜单快捷方式",
    "connection": "本机连接设置", "preference": "输入偏好",
}


def pc_item(key):
    if key == "steam":
        path = steam_file("steam.exe")
        with path.open("rb") as source:
            return ("ok", "已安装") if source.read(2) == b"MZ" else ("warn", "文件异常")
    if key == "sdl":
        library = ctypes.CDLL(str(steam_sdl()))
        for symbol in ("SDL_hid_init", "SDL_hid_open_path", "SDL_hid_read_timeout",
                       "SDL_hid_get_feature_report", "SDL_hid_send_feature_report"):
            getattr(library, symbol)
        return "ok", "可用"
    if key in ("ssh", "keygen"):
        folder = system_directory() / "OpenSSH"
        if key == "ssh":
            result = subprocess.run([str(folder / "ssh.exe"), "-V"], capture_output=True, timeout=8,
                                    creationflags=subprocess.CREATE_NO_WINDOW, check=True)
            if b"OpenSSH" not in result.stderr + result.stdout:
                return "warn", "版本异常"
        else:
            with tempfile.TemporaryDirectory() as temp:
                subprocess.run([str(folder / "ssh-keygen.exe"), "-q", "-t", "ed25519", "-N", "",
                                "-f", str(Path(temp) / "test")], input=b"", capture_output=True,
                               timeout=8, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        return "ok", "已安装"
    if key == "askpass":
        path = Path(getattr(sys, "_MEIPASS", Path(__file__).parent / "build")) / "FrameAskPass.exe"
        with path.open("rb") as source:
            if source.read(2) != b"MZ" or path.stat().st_size < 1024:
                return "warn", "文件异常"
        return "ok", "已内置"
    if key == "binary":
        path = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "build/controller-utils-pc-puck-arm64"
        return ("ok", "已内置") if arm_binary(path) else ("warn", "文件不完整")
    if key == "auth":
        return "idle", "待验证"
    if key == "pair":
        public = CLIENT_KEY.with_suffix(".pub")
        if not CLIENT_KEY.exists() and not public.exists():
            return "idle", "未创建"
        if not CLIENT_KEY.is_file() or not public.is_file():
            return "warn", "密钥对不完整"
        pairing_digest()
        return "ok", "密钥对匹配"
    if key == "shortcut":
        return ("ok", "已添加") if library_shortcut() else ("missing", "未检测到")
    if key in LINK_FOLDERS:
        count = windows_links(item=key)
        return ("ok", f"已创建 · {count}") if count else ("missing", "未创建")
    paths = {"connection": CONNECTION, "preference": PREFERENCE, "cache": SHORTCUT}
    path = paths[key]
    if path.with_suffix(".tmp").exists():
        return "warn", "写入中断 · 需复查"
    if not path.exists():
        return "idle", "默认设置" if key == "preference" else "未保存"
    data = json.loads(path.read_bytes())
    if key == "cache":
        if not is_shortcut(data["id"]) or Path(data["exe"]) != Path(sys.executable):
            return "warn", "登记已失效"
    elif key == "connection":
        if not (isinstance(data, dict) and data.get("method", "ssh") in ("devkit", "password", "ssh")
                and all(isinstance(data.get(k), str) for k in ("profile", "address"))):
            return "warn", "连接参数不完整"
        if data.get("identity") and data.get("method") != "password":
            try:
                selected_key(data["identity"])
            except (ValueError, TypeError, OSError, RuntimeError):
                return "warn", "已选密钥不可用"
    elif data not in ("generic", "native"):
        return "warn", "偏好无效"
    return "ok", "已保存"


def inspect_pc(item="all"):
    report = {}
    for key in PC_LABELS if item == "all" else [item]:
        try:
            report[key] = pc_item(key)
        except FileNotFoundError:
            report[key] = ("missing", "未安装")
        except (KeyError, ValueError, TypeError):
            report[key] = ("warn", "数据不完整")
        except (OSError, AttributeError, subprocess.SubprocessError):
            report[key] = ("warn", "检测失败")
    return report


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
    if settings.get("identity"):
        selected_key(settings["identity"])
    elif settings["method"] == "devkit":
        ensure_key(CLIENT_KEY)
    save_connection(CONNECTION, settings)
    return "本机设置已保存。请在「配置头显」连接并检查 Steam Frame。"


PC_CHOICES = {"pc_cache", "pc_links", "pc_prefs", "pc_key"}
LINK_FOLDERS = {"links": "DesktopDirectory", "menu": "Programs"}


def windows_links(*, item=None, remove=False, create=False):
    if (create and (remove or item not in LINK_FOLDERS)) or (item is not None and item not in LINK_FOLDERS):
        raise ValueError("无效的快捷方式位置")
    if not getattr(sys, "frozen", False):
        if create:
            raise OSError("请从正式 EXE 创建快捷方式。")
        return 0
    system = system_directory()
    # Only shortcuts launching this exact EXE without extra arguments.
    script = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$count = 0
foreach ($folder in 'DesktopDirectory','Programs') {
    if ($env:FRAME_PUCK_FOLDER -and $folder -ne $env:FRAME_PUCK_FOLDER) { continue }
    $root = [Environment]::GetFolderPath($folder)
    if (-not $root -or -not (Test-Path -LiteralPath $root)) { throw 'Missing shell folder' }
    foreach ($file in Get-ChildItem -LiteralPath $root -File -Filter '*.lnk') {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $link = $shell.CreateShortcut($file.FullName)
        if ($link.TargetPath -eq $env:FRAME_PUCK_EXE -and !$link.Arguments) {
            if ($env:FRAME_PUCK_REMOVE -eq '1') { Remove-Item -LiteralPath $file.FullName }
            $count++
        }
    }
    if ($env:FRAME_PUCK_CREATE -eq '1' -and $count -eq 0) {
        $dest = Join-Path $root 'Frame Puck Tracking.lnk'
        if (Test-Path -LiteralPath $dest) { exit 17 }
        $temp = Join-Path $root ([guid]::NewGuid().ToString() + '.lnk')
        try {
            $link = $shell.CreateShortcut($temp)
            $link.TargetPath = $env:FRAME_PUCK_EXE
            $link.WorkingDirectory = [IO.Path]::GetDirectoryName($env:FRAME_PUCK_EXE)
            $link.Description = 'Frame Puck Tracking'
            $link.IconLocation = $env:FRAME_PUCK_EXE + ',0'
            $link.Save()
            $check = $shell.CreateShortcut($temp)
            if ($check.TargetPath -ne $env:FRAME_PUCK_EXE -or $check.Arguments) { throw 'Invalid link' }
            [IO.File]::Move($temp, $dest)
            $count++
        } finally {
            if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
        }
    }
}
$count
"""
    import os
    result = subprocess.run([str(system / "WindowsPowerShell/v1.0/powershell.exe"),
                             "-NoProfile", "-NonInteractive", "-Command", script],
                            env=dict(os.environ, FRAME_PUCK_EXE=str(Path(sys.executable).resolve()),
                                     FRAME_PUCK_FOLDER=LINK_FOLDERS.get(item, ""),
                                     FRAME_PUCK_CREATE="1" if create else "0",
                                     FRAME_PUCK_REMOVE="1" if remove else "0"),
                            cwd=system, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode == 17:
        raise OSError("同名快捷方式已存在且目标不同，已保留。请先重命名旧快捷方式。")
    if result.returncode:
        raise OSError("无法处理 Windows 快捷方式，请检查桌面和开始菜单权限。")
    return int(result.stdout.strip())


def clear_links():
    return windows_links(remove=True)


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
        if path in (CONNECTION, PREFERENCE, SHORTCUT):
            path.with_suffix(".tmp").unlink(missing_ok=True)
    return "已处理 · " + "、".join(results) + "。"
