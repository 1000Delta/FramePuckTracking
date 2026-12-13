# 源码构建与调试

以下步骤面向开发者。使用打包好的 Windows 应用时，无需手动启动桥接或 SSH 转发。

## Windows 构建与 GitHub Releases

日常验证在本机运行 `pwsh -File .\verify-local.ps1`。脚本依次运行回归测试、在 `build/xaml-dist/` 生成测试版、核对嵌入组件、从 EXE 启动系统 SSH 自检并输出 SHA-256。现有 `dist/` 程序保持不变。完成本地验证后，推送 `v*` 版本标签或正式发布 GitHub Release 才会触发 [Package Windows desktop](https://github.com/1000Delta/FramePuckTracking/actions/workflows/package.yml)。普通分支推送和 PR 不会构建。Linux ARM64 作业先从固定上游提交编译头显组件，Windows x64 作业再测试并打包。下载 **FramePuckTracking-windows-x64**，解压后用 `Get-FileHash .\FramePuckTracking.exe` 核对同目录的 SHA-256 校验文件。

准备 Visual Studio 2022 的 C++ 桌面工具、Windows SDK 10.0.19041 或更新版本、PowerShell 7、x64 Python 和 PyInstaller。先把头显构建结果放到 `build/controller-utils-pc-puck-arm64`，保留 `build/controller-utils-v0.4.2` 下的相机脚本、安装包验证脚本和许可文件。关闭旧版后，在项目目录执行 `pwsh -File .\build-windows.ps1`。脚本编译 C++/WinRT 界面，再将 XAML、桥接和头显组件打包到 `dist/FramePuckTracking.exe`。

GitHub Releases 可直接分发该 EXE。用户把文件放在固定路径，升级时覆盖同名程序即可保留 Steam 快捷方式。运行桌面版无需注册应用包或导入开发者证书。下载的新文件仍可能出现 SmartScreen 提示。面向公众发布时可用受信任的代码签名服务签署最终 EXE，再计算校验和并上传。[微软 SmartScreen 声誉说明](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

## 手动调试

先退出一体版，避免多个进程争用手柄和转发端口。

### 1. 检查 PC 端（命令行）

需要 Windows、与系统架构一致的 Python 3.10 或更新版本以及桌面 Steam。程序调用 Steam 随附的 `SDL3.dll`。如果 Steam 安装路径没有自动找到，可用 `--sdl` 指定 DLL。

把 Puck 插在 PC 上，按 Steam 键唤醒手柄。确认手柄状态灯为白色后，在 PowerShell 运行下面的探针。

```powershell
cd .\FramePuckTracking
python .\bridge.py list
python .\bridge.py probe --seconds 3
```

`list` 显示 Puck 的 HID 槽位。`probe` 读取序列号、点亮并回读红外灯亮度，再检查 IMU 时间戳是否更新。退出时尝试恢复原红外灯亮度和探针启用的 IMU 状态。用 `--path` 可以从 `list` 的输出指定某个 HID 槽位，适用于同时有多个手柄经 Puck 连接的情况。测试时可打开 Steam 的手柄输入测试，确认操作仍能到达 PC。

### 2. 准备 Frame 端

在 Frame 上安装 [Controller Utils v0.4.2](https://github.com/kallupx/controller-utils/releases/tag/v0.4.2)。改版复用这一版本的相机组件和资源。如果解压后的目录里已有 `build/controller-utils-pc-puck`，就可以把 ARM64 文件与启动脚本直接传到 Frame。

```powershell
scp .\run-frame.sh .\build\controller-utils-pc-puck frame:~/
```

从源码构建时，`build-frame.sh` 固定到上游提交 `0505d0942c9df5bdcf15b112fc1ce046d3af72cc`。Ubuntu 24.04 ARM64 与上游发布使用的环境一致，需要 Git、G++、Make、Python 3、`pkg-config` 以及 json-c、OpenSSL、libcurl、libsystemd、Boost、EGL、OpenGL、Cairo 和 Fontconfig 的开发包。可以在已有工具链的 Frame 上构建，也可在兼容环境构建后把二进制传到 Frame。若已有上游 Git 仓库，可将它的路径作为 `build-frame.sh` 的参数。

```sh
cd ~/FramePuckTracking
sh ./build-frame.sh
```

### 3. 通过串流使用的网络启动

PC 上开一个 PowerShell 窗口运行桥接，保持它打开。

```powershell
python .\bridge.py serve
```

在第二个窗口使用已配置的 `frame` SSH 别名。保持 SSH 窗口打开。

```powershell
ssh -N -T -o ExitOnForwardFailure=yes -o ServerAliveInterval=5 -o ServerAliveCountMax=2 -R 127.0.0.1:28164:127.0.0.1:28164 frame
```

若要复用 6 GHz 专用无线链路，用下面这条命令替代上一条。按现场读数填写两端的直连 IPv4 地址。`-b` 选择 PC 的直连网卡地址，`HostName` 指向头显的直连接口。

```powershell
$pcDirect = Read-Host 'PC 直连接口 IPv4'
$frameDirect = Read-Host 'Frame 直连接口 IPv4'
ssh -b $pcDirect -o "HostName=$frameDirect" -N -T -o ExitOnForwardFailure=yes -o ServerAliveInterval=5 -o ServerAliveCountMax=2 -R 127.0.0.1:28164:127.0.0.1:28164 frame
```

在 Frame 的 SteamVR 菜单中退出原版 Controller Utils，再从 Frame 的桌面终端启动改版。脚本把 ARM64 文件放到 Controller Utils 的应用目录，以 `controller-utils-pc-puck` 单独启动。如果按第 2 步把二进制和脚本传到了头显用户目录，运行下面的命令。

```sh
sh ~/run-frame.sh ~/controller-utils-pc-puck
```

在 Controller Utils 中开启 **Enable tracking**，戴上头显，按界面提示把手柄拿到相机前完成对准。移动手柄检查头显里的 3D 模型，同时检查 PC 的游戏是否仍收到按钮输入。退出改版即可从原来的应用入口启动蓝牙版。如果修改后安装了别的 Controller Utils 版本，请使用对应版本的追踪组件重新适配。

## 本地验证

```powershell
python -m unittest discover -s tests -v
```

测试覆盖 Windows 补齐的 HID 报告、TCP 分帧、设置范围限制、转发时剥离按钮，以及断线后恢复控制器状态。实机验收应检查头显模型前后移动、遮挡后恢复和 Steam Input 按键输入三项。
