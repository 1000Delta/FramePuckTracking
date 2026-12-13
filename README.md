# PC Puck 直连与 Steam Frame 红外追踪

Steam Controller (2026) 的 Puck 留在 Windows PC 上，Steam Input 照常从 Puck 收取按键。Windows 桥接程序从同一个 Puck 读取 IMU，并根据 Frame 的请求控制红外灯。头显运行带桥接支持的 Controller Utils v0.4.2，用内置相机和手柄 IMU 解算位姿，在头显本地显示手柄模型。

桥接通过 SSH 反向端口转发，可以和 Steam Link 视频共用 Frame 的 6 GHz 直连或普通局域网。这里的端口只绑定在两端的 `127.0.0.1`。默认输入发往 PC，送往头显的报告仅保留 IMU 和时钟。位姿用于头显内的模型显示，当前没有 PC SteamVR 位姿驱动。

## Windows 一体版

使用原生 SC 串流时，如果触摸板仍在操作 Windows，可为本 EXE 设置 Steam 库游戏手柄布局，发往 Frame 后点击「启动 Steam 前台接收器（实验）」并保持其在前台。切走后桌面映射可能恢复。该功能不独占 HID，也不会在 Frame 上创建第二台手柄。

双击 `FramePuckTracking.exe`。控制台、配置 PC、配置头显和 Steam Input 接收器采用 Windows 原生 XAML Islands，和本地桥接一起打包为单个 x64 桌面程序。PC 需要 Windows 10 2004 或更新版本和桌面 Steam，头显需要开启开发者模式。若之前手动运行旧版，请先退出旧的 SSH 转发和桥接。

首次启动自动检查本机，打开 **配置 PC** 可复检。缺少 Windows OpenSSH 时，点「安装系统 OpenSSH 客户端」并批准 Windows 管理员提示。程序只添加系统客户端功能，完成后自动复检。无需手动安装 Python、编译器或第三方 SSH。缺少 Steam 时可点「打开 Steam」前往官方下载页。

在 **配置头显 → SSH 密钥** 中，断开头显后可从下拉框选择已有密钥，也可点「浏览…」指定本机私钥文件。点「验证并保存」后，程序记住当前连接和密钥路径。验证失败会保留上次保存的设置。直接连接成功也会保存选择。要恢复默认行为，选「自动」再验证保存。密码登录不使用此选项。

**配置 PC** 分开显示「当前头显授权密钥」和「应用专用密钥」。前者显示实际登录成功的密钥名，后者只检查本程序生成的密钥对。使用已有 SSH 配置时，专用密钥显示「未创建」也能正常连接。

在 **配置 PC** 中，桌面和开始菜单快捷方式可以分别点「创建」。程序会检查目标并复用现有快捷方式，保留同名但指向其他程序的文件。Windows 快捷方式与 Steam 库中的非 Steam 游戏条目独立。

选择自动开发者配对时，点「配置 PC」可以提前生成专用密钥，也可在首次连接时自动生成。每次连接都会检查 Controller Utils v0.4.2、相机文件与输入设备权限，启动后还会验证控制接口。缺少组件时按提示点「安装并配置」，仅缺权限时点「配置设备权限」。在掩码框输入头显用户的 sudo 密码并点「授权并继续」。下方记录显示检查、执行和复检结果。重新打开软件后，连接头显即可重新检查。

安装或修复 Controller Utils 需要头显能访问上游下载源，支持 SteamOS Stable 与 Beta，会重启头显 Steam 和 SteamVR。若已有其他版本，请先核对版本。设备权限按当前用户临时授予，头显重启或设备节点重建后可能需要重新授权。点「暂时跳过」可以先使用追踪，原生路由仍支持单次授权。

1. 插入 Puck 并唤醒手柄。Steam Controller 区域显示设备状态和红外回读值。
2. 在 Steam Frame 区域选择连接方式。「开发者模式主机配对」使用头显 IP 或主机名，在头显「设置 → 开发者 → 配对新主机」批准显示的 PC 名称后，即可用应用专用密钥重连。「输入密码连接」使用头显开发者设置中的用户密码，默认用户名为 `steamos`。在独立密码框中输入，每次连接单独验证。首次 SSH 登录会显示主机指纹供核对。已有密钥的用户可继续使用「已有 SSH 配置」。
3. 日常定位选择「自动追踪」，在头显中启用追踪并完成对准。「红外常亮」将灯设为 50%，「关闭红外」设为 0%；两种手动模式均暂停光学追踪并保留 SSH 连接。也可在未连接头显时操作手柄红外灯。切回自动或退出时，程序尝试恢复手动操作前的亮度。
4. 点「断开头显」可更换连接或重新连接。每次连接会加载 Win App 携带的头显组件，断开时停止本次追踪服务。若原版 Controller Utils 已在后台自动运行，连接时会让它正常退出，断开后再恢复。如果是手动打开的前台实例，请先在头显退出该实例再重连。

连接后，Windows 窗口的 **Controller Utils** 区域会读取头显当前的追踪开关、追踪红外亮度和位置平滑时间。可以直接开关追踪、按 10% 调节亮度，或按 10 ms 调节平滑。自动追踪有活动会话时，可以点「重新对准朝向」校正手柄方向，或点「重新定位手柄」重新开始光学捕获。后者需要把手柄放进头显相机视野。按钮对应头显面板的 Realign 和 Restart Tracking，作用范围是手柄模型。PC 与头显使用同一份设置，通过已有 SSH 连接传递命令和回执。

水平朝向偏了时，双手正常握住手柄，将它放在头显前方，让相机连续看见双手和红外灯。追踪程序会间歇采样双手朝向，与同一时刻的 IMU 姿态比较，逐步校正水平角度。遮挡期间使用 IMU。初始偏差很大或要指定正前方时，水平持握、看向手柄指向的方向，点「重新对准朝向」，并让双手继续留在视野内。下一次有效双手观测会登记本次对准的偏移。

## 逐项检测

**配置 PC** 在启动和进入页面时检查本机。**配置头显** 可以在断开状态下点「只读检测全部」，或点任意一行右侧的刷新按钮，只检查该项。使用当前登录设置，密码登录会要求验证身份。只读检测不注册新主机、不上传安装包、不启动追踪。已连接时直接使用当前 SSH 会话。

| 指示灯 | 含义 |
|---|---|
| 绿 | 此项校验通过，右侧显示具体状态 |
| 红 | 未安装、缺失或未授权。可选项缺失不影响其他模式 |
| 黄 | 文件不完整、版本不符、检测失败或有残留 |
| 灰 | 尚未检测、检测中、未运行或采用默认设置 |

安装、授权或清理中断后，先点「检测全部」或「只读检测全部」。按缺失项目重新配置或选择清理，避免重复删除已保留的组件。每行的结果来自最近一次检测，单项刷新不会更新其他行。原版已安装、PC Puck 桥接版未安装是只清理桥接后的正常状态。

## 清理配置

先把输入切回 PC 并断开头显。每次打开清理页都会恢复下表中的默认选择。

1. 在 **配置头显 → 选择头显清理项** 中确认目标，勾选专用桥接程序和残留文件，点「确认清理」。清理后不要重新启动桥接。
2. 在 **配置 PC → 选择本机清理项** 勾选需要处理的内容，核对头显地址，点「检查并清理 PC」。软件通过 SSH 实时检查该头显。只有确认桥接服务、专用程序和残留会话都已清除后，才执行所选的 PC 清理项。
3. 若有残留、头显离线、登录失败或状态不明，弹窗会停止本次 PC 清理。点「取消」返回，或点「前往配置头显」先处理头显，再重新发起 PC 清理。检查期间也可取消。本机不会自动续上次的清理操作。
4. 如需解除两端配对，先撤销头显授权，再删除 PC 密钥。配对已撤销时，在「配置头显」改选密码或可用的 SSH 配置，直接回到 PC 页发起检查，无需点击「连接头显」。

| 位置 | 默认选中 | 需主动勾选 |
|---|---|---|
| PC | 当前用户桌面与开始菜单中直接指向当前 EXE、无参数的快捷方式，Steam 输入接收器登记缓存 | 重置连接与输入偏好，删除专用配对密钥 |
| Steam Frame | 专用桥接程序、临时服务残留的会话文件 | 恢复临时设备权限，卸载本应用首次安装的 Controller Utils，撤销此电脑的专用配对授权 |

保留 Windows OpenSSH、Steam、用户在 Steam 库中添加的非 Steam 游戏、通用 SSH 配置、头显系统依赖和校准数据。Steam 库条目可在 Steam 中单独移除。

## 在 PC 和 Frame 之间切换手柄输入

两种模式的端到端链路、双端状态回执、故障排查和系统变更记录见[手柄输入切换技术文档](docs/input-routing.md)。

在控制台 **Steam Controller → 手柄输入** 右侧的下拉框选择设备身份。偏好会保存在本机，Windows 的「发往 Frame」和头显的 **Input to Frame** 都使用这项选择。要更换类型，先点「发往 PC」或 **Input to PC**，再选另一项。

**原生 Steam Controller** 直接从活动 Puck 读取 HID 报告。Frame 通过临时回环 SSH 转发和 `/dev/uhid` 创建有线 SC 2026，Steam 可加载 Triton 布局。选择「自动追踪」、连接头显并唤醒手柄后即可发往 Frame。按提示在 Win App 的授权窗口输入头显用户的 sudo 密码；程序只提权打开设备，随后降权处理输入。保持 PC Steam 快捷方式在前台仅适用于下面的通用模式。原生模式期间 PC 游戏仍可能读到实体手柄。返回 PC 或退出应用时会释放原生设备和转发端口。

**通用手柄（Steam Input）** 使用以下步骤。

1. 将同一份 `FramePuckTracking.exe` 添加为 Steam 库的「非 Steam 游戏」，在快捷方式的控制器设置里启用 Steam Input 并使用「游戏手柄」布局。双击 EXE 启动连接管理窗口。程序读取当前账号为该快捷方式分配的 ID；如果 Steam 尚未写入快捷方式文件，从库中启动一次也可以登记。
2. 连接头显，选择「自动追踪」，戴上头显并唤醒手柄。在 PC 窗口点「发往 Frame」，或在头显 Controller Utils 面板底部点 **Input to Frame**。PC 会通过 Steam 启动前台接收器。接收器读取 Steam Input 游戏手柄布局输出的 XInput 按键、摇杆和扳机，桥接同时保留 Puck 的专用输入和 IMU。Frame 为本地游戏提供 Linux 虚拟手柄 **Frame Puck Gamepad**。
3. 在头显点 **Input to PC** 或在接收器点「返回 PC」可结束转发。接收器失焦时暂停发送按键，回到前台后继续。头显短暂丢失姿态或手柄采样时会释放按键，恢复后继续使用同一个虚拟手柄。关闭接收器或断开连接会结束本次路由。检测到多个 XInput 手柄时，在 Steam Controller 上按一次 A，或在接收器里选择对应槽位。
4. 这是 Steam 前台布局的切换。直接读取物理 HID、在后台轮询全局手柄的 PC 软件，以及把头显手柄再次送回 PC 的串流软件，仍可能收到输入。Frame 虚拟手柄提供标准游戏手柄控制和额外按钮；触控板连续坐标及 IMU 随桥接报告供 Controller Utils 使用，游戏震动回传尚未实现。

### Windows 构建与 GitHub Releases

日常验证在本机运行 `pwsh -File .\verify-local.ps1`。脚本依次运行回归测试、在 `build/xaml-dist/` 生成测试版、核对嵌入组件、从 EXE 启动系统 SSH 自检并输出 SHA-256。现有 `dist/` 程序保持不变。完成本地验证后，推送 `v*` 版本标签或正式发布 GitHub Release 才会触发 [Package Windows desktop](https://github.com/1000Delta/FramePuckTracking/actions/workflows/package.yml)。普通分支推送和 PR 不会构建。Linux ARM64 作业先从固定上游提交编译头显组件，Windows x64 作业再测试并打包。下载 **FramePuckTracking-windows-x64**，解压后用 `Get-FileHash .\FramePuckTracking.exe` 核对同目录的 SHA-256 校验文件。

准备 Visual Studio 2022 的 C++ 桌面工具、Windows SDK 10.0.19041 或更新版本、PowerShell 7、x64 Python 和 PyInstaller。先把头显构建结果放到 `build/controller-utils-pc-puck-arm64`，保留 `build/controller-utils-v0.4.2` 下的相机脚本、安装包验证脚本和许可文件。关闭旧版后，在项目目录执行 `pwsh -File .\build-windows.ps1`。脚本编译 C++/WinRT 界面，再将 XAML、桥接和头显组件打包到 `dist/FramePuckTracking.exe`。

GitHub Releases 可直接分发该 EXE。用户把文件放在固定路径，升级时覆盖同名程序即可保留 Steam 快捷方式。运行桌面版无需注册应用包或导入开发者证书。下载的新文件仍可能出现 SmartScreen 提示。面向公众发布时可用受信任的代码签名服务签署最终 EXE，再计算校验和并上传。[微软 SmartScreen 声誉说明](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

## 1. 检查 PC 端（命令行）

需要 Windows、与系统架构一致的 Python 3.10 或更新版本以及桌面 Steam。程序调用 Steam 随附的 `SDL3.dll`。如果 Steam 安装路径没有自动找到，可用 `--sdl` 指定 DLL。

把 Puck 插在 PC 上，按 Steam 键唤醒手柄。确认手柄状态灯为白色后，在 PowerShell 运行下面的探针。

```powershell
cd .\FramePuckTracking
python .\bridge.py list
python .\bridge.py probe --seconds 3
```

`list` 显示 Puck 的 HID 槽位。`probe` 读取序列号、点亮并回读红外灯亮度，再检查 IMU 时间戳是否更新。退出时尝试恢复原红外灯亮度和探针启用的 IMU 状态。用 `--path` 可以从 `list` 的输出指定某个 HID 槽位，适用于同时有多个手柄经 Puck 连接的情况。测试时可打开 Steam 的手柄输入测试，确认操作仍能到达 PC。

## 2. 准备 Frame 端

在 Frame 上安装 [Controller Utils v0.4.2](https://github.com/kallupx/controller-utils/releases/tag/v0.4.2)。改版复用这一版本的相机组件和资源。如果解压后的目录里已有 `build/controller-utils-pc-puck`，就可以把 ARM64 文件与启动脚本直接传到 Frame。

```powershell
scp .\run-frame.sh .\build\controller-utils-pc-puck frame:~/
```

从源码构建时，`build-frame.sh` 固定到上游提交 `0505d0942c9df5bdcf15b112fc1ce046d3af72cc`。Ubuntu 24.04 ARM64 与上游发布使用的环境一致，需要 Git、G++、Make、Python 3、`pkg-config` 以及 json-c、OpenSSL、libcurl、libsystemd、Boost、EGL、OpenGL、Cairo 和 Fontconfig 的开发包。可以在已有工具链的 Frame 上构建，也可在兼容环境构建后把二进制传到 Frame。若已有上游 Git 仓库，可将它的路径作为 `build-frame.sh` 的参数。

```sh
cd ~/FramePuckTracking
sh ./build-frame.sh
```

## 3. 通过串流使用的网络启动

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

Frame 端补丁基于 [Controller Utils](https://github.com/kallupx/controller-utils/tree/v0.4.2)，上游代码许可见 [UPSTREAM-LICENSE](UPSTREAM-LICENSE)。
