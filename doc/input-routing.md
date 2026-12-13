# Steam Frame 与 PC Puck 手柄桥接

2026-12-12 在 Windows PC、Steam Controller（2026）、USB Puck 和 Steam Frame 上实测。实体手柄始终与 PC 上的 Puck 配对。

**结论**　Frame 上的 Steam 客户端能将经 PC 转发的实体手柄识别到 Triton（Steam Controller 2026）设备族，并加载该型号的布局。一体化 Win App 已接入有线 SC 身份和通用虚拟手柄两种方式，PC 与头显上的输入目标按钮都会使用 Windows 选定的类型。

## 最终交付方案（2026-12-13）

Windows 交付 **FramePuckTracking.exe**，一个 x64 桌面程序。Win32 窗口通过 XAML Islands 承载原生控件，C++/WinRT 实现控制台、配置页和 Steam 前台接收器。Python 负责 HID 采样、SSH、配置与路由状态机。PyInstaller 将界面 DLL、授权窗口、ARM64 追踪程序、头显脚本和许可文件装进同一个 EXE。用户可直接运行，主机无需安装 Python、注册 UWP 包或信任自签名证书。

控制台和「配置头显」共用当前连接。窗口通过进程内回调把按钮动作交给后端，并按状态刷新。通用输入使用 Steam 从原路径启动的第二个接收器进程，因此更新时建议退出软件并在原位置替换 EXE。头显使用独立 SSH 反向转发，视频串流和输入切换可以共用网络。

### GitHub 构建与下载

项目在 [1000Delta/FramePuckTracking](https://github.com/1000Delta/FramePuckTracking)。

日常验证在本机运行 `pwsh -File .\verify-local.ps1`。脚本依次运行回归测试、在 `build/xaml-dist/` 生成测试版、核对嵌入组件、从 EXE 启动系统 SSH 自检并输出 SHA-256。现有 `dist/` 程序保持不变。完成本地验证后，推送 `v*` 版本标签或正式发布 GitHub Release 才会触发 [Package Windows desktop](https://github.com/1000Delta/FramePuckTracking/actions/workflows/package.yml)。普通分支推送和 PR 不会构建。

1. Linux ARM64 作业检出 Controller Utils v0.4.2，校验固定提交，应用项目补丁并编译。核对 ELF 的 AArch64 标记后，把可执行文件、配套相机脚本、安装包验证器和 OpenVR 许可交给 Windows 作业。
2. Windows x64 作业运行回归测试，使用 MSVC 编译 XAML 界面，调用 PyInstaller 生成 EXE。再逐字节核对内嵌的界面 DLL、授权程序与 ARM64 二进制，确认没有捆绑 OpenSSH 程序和同名加密库，再从打包后的 EXE 调用系统 SSH 和临时密钥生成测试，最后计算 SHA-256。
3. 在成功运行的 Artifacts 下载 **FramePuckTracking-windows-x64**，解压后核对 `Get-FileHash .\FramePuckTracking.exe` 与同目录的 `.sha256` 文件。中间产物 `frame-arm64` 供打包使用。工作流只上传构建产物。对外发布可另行把 EXE 和校验文件附到 GitHub Release。

当前构建生成未签名桌面程序。SHA-256 用于核对文件完整性。Windows 仍可能对新下载的 EXE 提示 SmartScreen。若引入公开可信的代码签名，应先签名再计算校验值。[微软 SmartScreen 说明](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

## PC 检查和依赖管理

运行环境为 Windows 10 2004 或更新的 x64 系统、桌面 Steam、USB Puck 和已开启开发者模式的 Steam Frame。用户无需安装 Python、编译器或独立 SSH 工具包。源码仓库不存放预编译文件，`build/` 与 `dist/` 只用于本地生成物。Actions 分别构建 ARM64 和 Windows 组件。

1. 打开 EXE 时自动检查 PC，进入 **配置 PC** 会再查一次。检查项包括 Steam 的 SDL3 接口、Puck 活动状态、Windows 系统目录下的 OpenSSH 客户端及密钥工具、程序自带的密码窗口与 ARM64 组件、配对密钥和 Steam 快捷方式。Puck 待唤醒时，按手柄 Steam 键。
2. 缺少 SSH 时点击「安装系统 OpenSSH 客户端（需管理员授权）」。Windows 取得管理员确认后，由系统 DISM 添加 [OpenSSH.Client](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse) 可选功能。参数为 `/Online /Add-Capability /CapabilityName:OpenSSH.Client~~~~0.0.1.0 /NoRestart`。只安装客户端，保持 SSH 服务端和防火墙设置不变。安装后自动复检，显示取消、待重启或失败码。安装受网络或更新策略限制时，可在 Windows「可选功能」处理后复查。
3. 若查不到 Steam，点击「打开 Steam」进入官方下载页。通用输入模式还需要在 Steam 库添加当前 EXE 为非 Steam 游戏并启用游戏手柄布局，启动一次后重新检查。原生模式可跳过该步骤。
4. 在「配置头显」填写连接方式和目标。回到「配置 PC」点「配置 PC」可保存当前选项，选择开发者配对且密钥为「自动」时生成专用密钥。也可以直接连接，首次配对会按需生成密钥，成功后保存连接参数。登录密码和 sudo 密码不写入配置文件。

### 选择密钥和创建 Windows 快捷方式

在 **配置头显 → SSH 密钥** 中，断开头显后可从下拉框选择已有密钥，也可点「浏览…」指定本机私钥文件。点「验证并保存」后，程序记住当前连接和密钥路径。验证失败会保留上次保存的设置。直接连接成功也会保存选择。要恢复默认行为，选「自动」再验证保存。密码登录不使用此选项。

**配置 PC** 分开显示「当前头显授权密钥」和「应用专用密钥」。前者显示实际登录成功的密钥名，后者只检查本程序生成的密钥对。使用已有 SSH 配置时，专用密钥显示「未创建」也能正常连接。

在 **配置 PC** 中，桌面和开始菜单快捷方式可以分别点「创建」。程序会检查目标并复用现有快捷方式，保留同名但指向其他程序的文件。Windows 快捷方式与 Steam 库中的非 Steam 游戏条目独立。

- 下拉框汇总上次的选择、SSH 配置声明的身份文件、应用专用密钥，以及用户 `~/.ssh` 中存在配套私钥的公钥。候选文件只用于列出选项，不会逐把尝试登录。
- 「已有 SSH 配置」的自动模式交由系统 OpenSSH 选择身份。指定密钥时解析别名、用户名、端口和主机身份，再隔离其他身份文件。需要代理或自定义 SSH 选项时用「自动」。开发者配对模式下指定已有密钥会跳过新主机注册。
- 验证使用一次只读 SSH 登录，要求主机指纹已受信任，关闭端口转发。通过 SSH 认证结果确认实际使用的公钥指纹，并与头显当前用户授权列表中的其他公钥指纹比对。其他匹配只代表公钥已登记。头显离线或主机身份未确认时显示警告。
- `connection.json` 的 `identity` 保存最近一次连接选择的文件路径，空值代表自动。程序不复制私钥，也不保存 SSH 调试输出。连接、只读检查和清理共用这项选择。文件移动后需重新选择。清理时重置偏好只会移除路径记录，不删除用户选用的外部密钥。

## 逐项检测

**配置 PC** 在启动和进入页面时检查本机。**配置头显** 可以在断开状态下点「只读检测全部」，或点任意一行右侧的刷新按钮，只检查该项。使用当前登录设置，密码登录会要求验证身份。只读检测不注册新主机、不上传安装包、不启动追踪。已连接时直接使用当前 SSH 会话。

| 指示灯 | 含义 |
|---|---|
| 绿 | 此项校验通过，右侧显示具体状态 |
| 红 | 未安装、缺失或未授权。可选项缺失不影响其他模式 |
| 黄 | 文件不完整、版本不符、检测失败或有残留 |
| 灰 | 尚未检测、检测中、未运行或采用默认设置 |

安装、授权或清理中断后，先点「检测全部」或「只读检测全部」。按缺失项目重新配置或选择清理，避免重复删除已保留的组件。每行的结果来自最近一次检测，单项刷新不会更新其他行。原版已安装、PC Puck 桥接版未安装是只清理桥接后的正常状态。

PC 分开验证桌面 Steam、SDL3 导出、系统 SSH、临时密钥生成、授权程序、ARM64 二进制、配对密钥对、Steam 库登记、接收器缓存、Windows 快捷方式和两份偏好文件。检查缓存时不以其内容替代 Steam 库检查。写入中断留下的临时文件会显示警告。

头显端逐项检查版本、ELF 架构和文件边界、脚本语法、校准结构、驱动、相机与输入服务配置、设备规则、快捷方式和实际设备访问权限。专用桥接程序与本机内置版本进行 SHA-256 比对。另查服务状态、控制回执和残留会话。完整检测中单项异常不会阻止其他检查。检测到不兼容或未知来源的安装时保留原版文件。检查不保证每个文件的全部字节均完好，也不替代实际追踪测试。

## 清理两端配置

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

### 清理实现与保护范围

1. PC 只检查当前用户桌面和开始菜单 Programs 根目录下的普通 `.lnk`。删除专用密钥前会校验公私钥匹配。重置偏好、删除快捷方式、接收器缓存和删除密钥均可单独选择。
2. 每次确认清理 PC 时，`desktop_backend.py` 以 `verify` 模式运行只读 SSH 检查，禁用端口转发，不上传文件，也不新建配对。按当前表单核实 ARM64、SteamOS VR 和普通用户身份，检查 `frame-puck-live.service`、`controller-utils-pc-puck` 和 `session.*`。只接受 `SF_BRIDGE_ABSENT` 与退出码 0 的组合。取消、断线和未通过检查均丢弃本次清理请求。保留的配对、Controller Utils、授权记录及系统依赖不会阻止 PC 清理。
3. 头显清理使用独立 SSH 会话。桥接服务仍在运行时会停止清理。开发者模式只用已有配对密钥登录。清理专用副本时检查桥接标识，残留会话目录只能包含已知文件。执行记录逐项显示结果，清理会话不启动追踪。
4. 勾选恢复权限后读取 `~/.local/share/frame-puck-tracking/` 内的授权记录。核对启动 ID、设备号、inode 和当前 ACL，再按需请求 sudo，恢复后复检。设备已重建时丢弃失效记录。权限被其他程序改动时停止恢复。旧版没有记录的临时授权可通过重启头显释放。
5. 卸载 Controller Utils 需要本应用首次安装的 `installed.json` 记录。主程序哈希、inode 和修改时间匹配后，才下载并验证对应的上游包并调用卸载器。操作可能要求 sudo，会重启头显 Steam 和 SteamVR。无记录、原有或已更换的版本会保留。
6. 撤销头显授权仅限开发者配对方式且密钥选择为「自动」。PC 核对密钥对后传递公钥与主机标签的摘要。头显仅移除当前用户 `authorized_keys` 中唯一匹配的 `FramePuck@主机名` 记录。遇到系统托管、名称变更或不能唯一匹配时，保留原文件并提示在头显开发者设置中撤销。

## 连接与配置 Steam Frame（2026-12-13 更新）

1. 在头显开启开发者模式。Windows 打开 **配置头显**，选择主机配对、密码登录或已有 SSH 配置，点「连接头显」。控制台和配置页共用同一条连接。
2. 每次登录后，程序在启动桥接前运行 `frame/setup_frame.py`。它检查 ARM64、用户服务管理器、Controller Utils 版本、相机运行时与校准文件，并以当前用户实际打开 `/dev/uhid` 和 `/dev/uinput` 测试权限。重连时重新探测，执行记录按时间显示每一步和错误。
3. 缺少 Controller Utils 或同版本安装不完整时，点「安装并配置」。头显使用随包的上游 `bootstrap.py` 从 GitHub 获取 SteamOS Stable 或 Beta 对应的 v0.4.2，验证发布签名、包大小及 SHA-256 后再运行安装器。安装会重启头显 Steam 和 SteamVR。若检测到其他版本则显示版本冲突，保留现有安装。
4. 仅输入设备不可用时，点「配置设备权限」。在掩码框输入当前头显用户的 sudo 密码，点「授权并继续」。密码通过本轮 SSH 标准输入交给 `sudo -S`，应用随即清空输入框。若密码不正确或授权取消，查看执行记录后可重试。「暂时跳过」保留原生模式单次授权路径，通用模式仍需 `/dev/uinput` 可写。
5. 配置完成后程序复检，再启动专用 Controller Utils 并请求 `status`。收到控制接口回执后，回到「控制台」切换输入。需要主动复查时点「重连并检查」，这会结束当次输入转发并重新连接。

### 重连时的 Controller Utils 实例交接

原版和 PC 桥接版共用 `~/.local/share/controller-utils/app-data/app.lock`。SteamVR 自动启动原版后，即使相机、设备权限和 sudo 全部通过，桥接版仍可能因原版持锁而报告 `Controller Utils is already starting`。报错中的“正在启动”也可能指一个已稳定运行的原版后台进程。

- 启动前，`frame/setup_frame.py` 尝试非阻塞获取排他锁。空闲锁文件中的旧 PID 不会触发任何进程操作。若锁被占用，检查当前用户、原版可执行文件身份、唯一参数 `--background` 和内核记录的写锁。前台、未知或不匹配的实例保留，由用户退出后重连。
- 匹配时通过 pidfd 发送原版支持的 SIGTERM，等待最多 8 秒让它正常退出。全程保留锁文件、校准、原版自启动和 SteamVR 注册。仅在本轮确实暂停过原版时，SSH 退出流程才会在停止本轮桥接之后通过临时用户服务恢复原版后台运行。只读检查和清理不会触发交接。
- 2026-12-13 实机验证了连接、断开与二次重连。两次连接都由桥接版持锁并返回控制状态，断开时桥接服务停止，原版重新持锁。验证期间手柄待唤醒，未复验光学定位。

## 在正式应用切换

游戏在连接 Puck 的 PC 上运行时，本地游玩和串流到 Frame 都选「发往 PC」。不需要启动前台接收器。游戏在 Frame 上运行时再切到「发往 Frame」。

1. 连接头显，唤醒 PC 上与 Puck 配对的手柄，选择「自动追踪」。
2. 在控制台 **Steam Controller → 手柄输入** 右侧的下拉框选择「原生 Steam Controller」或「通用手柄（Steam Input）」。选择保存在当前用户的 `%LOCALAPPDATA%\FramePuckTracking\input-device.json`。升级旧配置时默认通用手柄。
3. 在 PC 点「发往 Frame」，或在头显点 **Input to Frame**。原生模式使用实体描述符和原始输入报告，通用模式使用 Steam 快捷方式的 XInput 布局。原生模式下 PC 游戏也可能读到实体输入。
4. 需要授权时，Windows 会显示「Steam Frame · 原生手柄授权」。密码窗口通过当前连接目标的 SSH 会话向 sudo 提交密码。Frame 只提权打开 `/dev/uhid`，随后将进程切回当前 SSH 用户。授权取消或连接失败时，PC 窗口显示原因，可返回 PC 再次选择。
5. 在任一端返回 PC 后即可更换类型，再发往 Frame。原生模式不创建通用 uinput 手柄；路由在原生助手退出后确认恢复为 PC。断开头显或退出程序也会清理原生通道。

正式版使用头显本轮 `session.*` 目录内的 `native_hid.py` 和回环端口 28165，定位控制仍在 28164。Windows 的 `native_route.py` 复用已配置的 SSH 身份参数，并在需要时启动独立授权窗口。删去 Windows 的 `input-device.json` 可恢复默认设备类型。

## 从实体手柄到游戏

手柄始终无线连接插在 PC 上的 USB Puck。Windows 决定用哪种方式提供输入，Frame 上的 Controller Utils 记录当前输入目标。Steam Link 视频和桥接可以共用 6 GHz 直连或局域网，手柄数据由应用自己的 SSH 会话传输。使用哪张网卡取决于连接的头显地址和系统路由。

```mermaid
flowchart LR
    SC["实体 Steam Controller"] --> P["Windows USB Puck"]
    P --> B["Windows HID 桥接"]
    P --> S["PC Steam Input 布局"]
    S --> X["前台 XInput 接收器"]
    X -->|共享内存| B
    B <-->|SSH 28164| C["Frame Controller Utils"]
    CAM["头显相机"] --> C
    C --> M["头显内手柄位姿"]
    C -->|通用模式| U["uinput · Frame Puck Gamepad"]
    P --> N["Windows 原生 HID 中继"]
    N <-->|SSH 28165| H["Frame UHID · 有线 SC 2026"]
    H <-->|hidraw| T["Frame Steam Input · Triton 布局"]
    U --> G["Frame 游戏"]
    T --> G
    W["Windows 面板"] <-->|主 SSH 命令和回执| C
    F["头显面板"] --> C
```

| 当前目标与类型 | PC 侧输入来源 | Frame 游戏可见的设备 | 定位 |
|---|---|---|---|
| PC（启动默认） | PC 游戏照常读取实体手柄 | 桥接释放本轮创建的游戏手柄 | 28164 保留模型按键、摇杆、触控和运动数据，操作层的控件归零 |
| Frame · 通用 | PC Steam 快捷方式布局输出的 XInput，加上指定 Puck 槽位的扩展字段 | Linux 输入设备 `Frame Puck Gamepad` | 定位与游戏输入共用 28164 |
| Frame · 原生 | 活动 Puck 的 HID 描述符、原始报告和部分 Feature 查询 | USB 身份 `28de:1302` 的 `Steam Controller`，由头显 Steam 加载 Triton 布局 | 28164 维持定位，28165 单独承载游戏 HID |

**PC 输入的边界。** 通用模式让 Steam 的前台布局跟随接收器。原生模式直接读取实体 HID，可以在 PC 接收器未占前台时运行。两种模式都没有安装 HidHide 或独占 Puck；直接读物理 HID、后台轮询手柄的 PC 程序仍可能收到输入。若游戏在 PC 上串流到头显，还需考虑串流软件自身的手柄回传。

### 连接、定位与控制命令

1. Windows 通过 Steam 自带的 `SDL3.dll` 枚举 Puck（`28de:1304`），从报告活动判断实体手柄所在槽位。通用输入绑定准备时选定的槽位。原生模式优先复用最近两秒内取得的槽位，否则重新探测。
2. 连接头显可选开发者主机配对、SSH 密码或已有 SSH 配置。首次开发者配对在头显开发者页面批准，在 32000 端口登记 PC 公钥；后续 SSH 登录复用该身份。密码登录和原生模式打开内核设备所需的 sudo 是两次不同用途的授权。
3. 主 SSH 将 Frame 的 `127.0.0.1:28164` 转发给 Windows 的临时回环端口，并上传本轮头显组件。头显启动改版 Controller Utils，返回 `FRAME_PUCK_READY` 和会话目录。此时可以操作面板，游戏手柄仍需单独切换。
4. Frame 的 `RemoteHidTransport` 主动连接 28164。双方用 `H/SCP1` 握手。每帧是一个字节的类型、一个字节的长度和最多 64 字节的数据。`r` 承载输入报告，`G/g` 和 `S/s` 是 Feature 读取、写入及其回执。手柄会话限制可写项目，并在关闭时尝试恢复此前的红外亮度以及本轮启用的传感器设置。
5. Windows 的按钮经主 SSH 的标准输入发送 `<序号> <动作>`。头显的 `control_client.py` 通过同一用户的 Unix 域套接字请求 Controller Utils 执行，返回 `CU_REPLY`、原序号、执行结果、追踪设置及路由状态。Windows 空闲时约每秒查询一次，单次回复期限为 5 秒。头显面板直接调用同一套路由函数。双方都能发起切换、重新定位或对准朝向。

定位独立于游戏手柄类型。头显相机观测红外灯点，结合 IMU 解算手柄位姿。双手和红外灯连续可见时，软件比较同一采样时刻的手掌与 IMU 朝向，逐步修正水平偏移。遮挡时靠 IMU 递推，无法保证长期朝向准确。初始偏差大时水平持握、看向手柄指向的方向，点「重新对准朝向」。位置丢失时让手柄进入相机视野，再点「重新定位手柄」。

### SteamVR 串流自动切换

连接头显后，在控制台点击「开启 SteamVR 串流自动切换」。此选项仅对本次连接有效。开启后，下一次本机向这台 Frame 发起 VRLink 串流时，如果手柄正在发往 Frame，程序会切回 PC。正常结束后会尝试恢复先前的手柄类型，原生模式可能需要重新授权。原本就在 PC 模式时会继续留在 PC。手动切换优先。可选的 Steam 前台接收器需单独开启。

`vr_link.py` 每秒检查本机 Steam 日志目录中 `vrserver.txt` 的新增内容。它匹配 VRLink 会话开始事件、Steam Frame 配置和头显标识摘要，收到关闭事件后处理恢复。头显端通过 SSH 发送校准记录中设备序列号的 SHA-256 摘要，应用不保存序列号。仅启动 SteamVR 不会切换。普通平面 Remote Play、开启前已开始的串流、日志格式变更或异常退出导致缺少结束记录时，请手动选择输入归属。

### PC 本地与串流共用同一模式

桌面端收到 `pc` 回执后，在 28164 的 46 字节追踪报告中设置报告 ID 的最高位。此标记只存在于桥接协议中。Frame 解码后把原始控件保存在 `model_controls`，仅用于生成模型的 `controls` 消息。快捷键、键盘和游戏输入读取清除控件后的报告，传感器时钟与 IMU 保留。标记随包传递，切换瞬间积压的 PC 报告也不会触发头显快捷键。PC 模式不创建远端游戏手柄，也不启动 28165。

### 通用模式的输入链路

将正在使用的同一份 `FramePuckTracking.exe` 加为非 Steam 游戏，为该快捷方式启用 Steam Input 的「游戏手柄」布局。程序从当前 Steam 账号的快捷方式配置读取对应 ID，也可从库里启动一次登记 ID。切换时 Windows 通过 `steam://rungameid/…` 启动接收器，取得该布局输出的 XInput 数据。检测到多个 XInput 槽位时，在实体 SC 上按一次 A，让程序匹配按键上升沿，或在接收器中手动选择。

接收器通过 `Local\FramePuckTracking.Input.v1` 共享内存向主程序提供按键、摇杆、扳机及心跳。随机会话标识和采样序号用于识别本次接收器及完整采样。Windows 将布局对应的字段合入来自选定槽位的报告，保留传感器时间和扩展输入。Frame 端通过 `/dev/uinput` 发布按键、轴、方向帽及同步事件。游戏可读取标准控件和额外按键。连续触控坐标和 IMU 可供 Controller Utils 使用，通用游戏手柄接口只发布其声明的按键和轴。

### 原生模式的输入链路

**可选的 Steam 前台接收器**。按通用模式的说明为同一 EXE 配置 Steam 库快捷方式和游戏手柄布局。原生 SC 已发往 Frame 后，点击「启动 Steam 前台接收器（实验）」。保持接收窗口在前台，Steam 使用该快捷方式的布局。接收器只检查焦点和 XInput 是否可用，不把 XInput 送到头显，也不创建通用手柄。

实测接收器在前台时，触摸板和按键不再操作 PC 桌面，Frame 串流与手柄输入正常。切换窗口后 PC 桌面映射可能恢复。程序不会主动抢回焦点，也不能阻止其他应用直接读取 HID。关闭接收窗口只结束本机接收，切回 PC 或断开连接会同时停止接收器。

原生路由确认后，28164 同时把同一 Puck 槽位的按键、摇杆、扳机、触控板和运动数据交给 Controller Utils 绘制追踪模型。28165 继续独立投递游戏输入，不创建通用 uinput 手柄。中继退出或槽位不匹配时停止原生转发。确认返回 PC 后启用仅供模型显示的报告。

2026-12-13 在头显中验证了原生 SC 模式，模型上的按键和摇杆均能跟随实体手柄变化。

Windows 的 `NativeRoute` 打开选定 HID 槽位、读取实体报告描述符，使用本次连接的 SSH 身份再建立一条反向转发。头显本轮的 `native_hid.py` 连接 `127.0.0.1:28165`，提交随机会话令牌，通过后取得描述符。助手从 `/dev/uhid` 注册一个 `BUS_USB` 的有线 SC 2026。内核绑定 `hid-generic` 并提供 `hidraw`，头显 Steam 可以自行解释按键、触控和运动数据。选择有线身份的原因是实测无线 Puck 身份会触发 Steam 的接收器配对查询并反复重连，型号识别还依赖描述符和初始化请求的应答。

| 方向 | 内容与处理 |
|---|---|
| PC → Frame | 消息前缀为两字节大端长度。`I` 携带实体输入，转发主报告 `0x42/0x45` 及 `0x43/0x44/0x79/0x7b`，由助手注入 UHID。 |
| Steam → Frame 助手 → PC → Steam | GET/SET_REPORT 带请求 ID。PC 查询实体属性、设置及字符串（`0x83/0x89/0xAE`），缓存结果供读取。`0x87` 的设置覆盖只保留在本轮内存中。`0x81` 确认清除映射，虚拟有线设备对 `0xED` 无线配对记录查询提供空结果。未支持的请求返回错误。 |
| Frame → PC | 助手回报内核打开等事件。`O` 输出报告目前只计数，尚未送回实体手柄驱动震动。结束时 `Q` 通知助手退出并注销设备。 |

### 双端切换与返回 PC

| Frame 状态 | 何时进入 | Windows 与头显各自做什么 |
|---|---|---|
| `pc` → `preparing` | 任一面板请求 `route_frame` | 头显登记请求。Windows 从回执读到状态后按本机偏好启动一种接收器。准备中或已激活时重复点击不会再创建一台设备。 |
| `preparing` → `frame` | 通用接收器提供首份有效采样，Windows 回 `route_active` | 头显成功创建 uinput 后才进入 `frame`，Windows 随后允许该槽位的游戏输入通过主通道。创建失败为 `no_gamepad`。 |
| `preparing` → `native_frame` | 中继既收到了 UHID 打开事件，也已转发主输入报告 | Windows 回 `route_native_active`，头显显示原生路由。此分支只创建原生设备。该回执确认设备已被打开且有输入，具体由哪个客户端打开可查 Steam 日志。 |
| 活动状态 → `returning` → `pc` | 任一面板请求 `route_pc`，或活动接收器退出 | 头显先释放通用手柄。Windows 停止转发、关闭共享内存租约或取消原生助手。原生线程退出后才回 `route_restored`，头显确认 `pc`。主 SSH 仍连接时可继续定位或更换类型。 |
| `unavailable` / `no_gamepad` | Windows 准备失败回 `route_error`，或头显创建 uinput 失败 | 查看 Windows 反馈，检查对应设备、权限或 Steam 快捷方式。可从任一面板返回 PC，修正后重试。 |

切到手动红外时，Windows 对准备中或活动的 Frame 路由请求返回 PC。断开头显或退出 Win App 时，程序还会停止输入接收器、关闭 SSH 并清理本次头显服务。主连接已经中断时 PC 会显示断开；重新连接后读取新会话状态。

## 现场排查与复验

| 现象 | 判断与检查 |
|---|---|
| 通用手柄暂时没反应 | 先看 Windows 是否仍显示「当前：Frame」。接收器失去前台或采样超过 250 ms 时，通用按键回到中立值。头显输入中断时也会释放按键。恢复焦点、唤醒手柄并检查 XInput 槽位，原虚拟设备可继续工作。 |
| 通用模式用一会儿回到 PC | 手柄静止与接收器掉线分开判定。Windows 看接收器的独立心跳，超过 10 秒判定失联；接收器要求最近 3 秒有桥接心跳。接收器关闭、报告写入失败也能触发返回。若一直在准备，检查 Steam 快捷方式、前台焦点和槽位，启动等候上限 65 秒。 |
| 原生模式准备失败或意外返回 | 先看授权窗口和 Windows 最近的错误。等待授权连接上限 120 秒；中继启动后，主报告中断超过 5 秒，或 30 秒内未达到「已打开且有主报告」都会结束中继。分别检查 Puck 是否醒着、头显 Steam 是否运行，以及 28165 是否被旧会话占用。 |
| 显示 Virtual Controller，或疑似双输入 | 确认选的是「原生 Steam Controller」且状态已到 `native_frame`。核对本轮 `28DE:1302` 设备和 Steam 的 Triton 布局日志；通用模式预期出现 `Frame Puck Gamepad`。若 PC 游戏也有反应，检查该游戏是否直接读取物理设备，以及串流手柄回传。 |

在 Frame 上用以下只读命令核对本轮切换。先看状态和端口，再用内核身份、输入设备名与 Steam 日志交叉确认。历史日志可能包含已释放设备。

```sh
systemctl --user status frame-puck-live.service --no-pager
ss -ltn | grep -E ':(28164|28165)([[:space:]]|$)'
ls /sys/bus/hid/devices | grep -i '28de:1302'
grep -F 'Frame Puck Gamepad' /proc/bus/input/devices
tail -100 ~/.local/share/Steam/logs/controller.txt | grep -Ei 'via USB|HWID|controller_triton|HID IO failure'
```

通用模式可在 Frame 测试按住及松开 A、肩键，再短暂让 PC 接收器失焦，确认按键释放且路由仍在 Frame。原生模式可从头显发起切换，检查只有一台本轮原生设备、Triton 布局已加载，再从 Windows 返回 PC。反向再测一次 Windows 发起、头显返回。返回后本轮游戏设备与 28165 应消失，保持头显连接时 28164 仍在；最后断开头显，再核对服务和主转发已结束。

## 正式版系统变更与回滚

| 对象 | 何时产生及位置 | 如何退出或恢复 |
|---|---|---|
| Windows 用户配置 | `%LOCALAPPDATA%\FramePuckTracking\` 下的 `connection.json` 保存连接选项，`input-device.json` 保存手柄类型，`steam-receiver.json` 可保存已登记的快捷方式信息。 | 仅恢复默认手柄类型时，退出软件并移除 `input-device.json`；可保留头显连接资料。 |
| 主机配对与 Steam 快捷方式 | 选择开发者配对时使用 `~/.ssh/frame_puck_devkit_rsa` 及公钥，在头显批准主机。通用模式用到用户在 Steam 库添加的非 Steam 快捷方式。 | 日常切回 PC 可保留配对和快捷方式。永久停用时可从 Steam 库移除该快捷方式；要撤销主机访问，在头显撤销对应授权，并确认密钥无其他用途后处理本机副本。 |
| Frame 用户文件及服务 | 每次连接上传至 `~/.local/share/frame-puck-tracking/session.*`，由临时用户服务 `frame-puck-live.service` 运行。启动脚本检查 Controller Utils v0.4.2，再按内容更新并排安装的 `~/.local/share/controller-utils/app/controller-utils-pc-puck`。 | 从 Win App 断开后检查服务和端口。清理脚本按服务运行实例标识停止本轮服务并移除本轮暂存文件。专用二进制可供下次连接复用；选择清理专用桥接程序时仅移除该副本，保留原版 `controller-utils` 和 `optical` 资源。 |
| Controller Utils 安装或修复 | 仅在用户点击安装并授权后，由上游安装器写入应用、相机校准、用户服务配置、SteamVR 驱动注册和所需的 udev、系统更新保留规则。 | 上游安装器在头显用户目录保存旧文件，路径见执行记录。可通过「卸载本应用首次安装的 Controller Utils」调用上游卸载流程，前提是本应用的安装记录与现有文件一致。 |
| 配置页的设备授权 | 仅对检测失败的设备按需加载内核模块，使用 `setfacl` 向当前 UID 授予 `/dev/uhid` 读写权限、`/dev/uinput` 写权限。该用户的其他程序也可使用这些权限。 | 切回 PC 时释放游戏设备。临时 ACL 仍可供重连使用，重启头显或设备节点重建后失效。 |
| 原生模式的单次授权 | 跳过配置且当前用户不可写时，sudo 打开 `/dev/uhid` 文件描述符 3，随后 `setpriv` 切回 SSH 用户并启用 `--no-new-privs`，再运行 Python。 | 原生助手正常退出发出 UHID_DESTROY，异常退出时最后一个描述符关闭也会注销设备。 |
| 异常中断 | 旧 SSH 尚在时可能占用回环端口。正常断开与直接切回 PC 的清理范围不同。 | 先退出持有端口的本轮应用或连接，再查 `ss` 和用户服务。确认本轮已无人使用而服务仍在时，可执行 `systemctl --user stop frame-puck-live.service`。清理暂存文件前核对具体会话目录。 |

## 源码与回归入口

以下路径相对于项目目录 `FramePuckTracking`。正式 EXE 已内嵌头显组件。2026-12-13 的桌面版使用 XAML Islands 将 Windows 原生控件嵌入 Win32 窗口。控制台和 Steam 前台接收器从同一 EXE 启动。主窗口通过进程内回调交换状态和操作，sudo 密码只随提交动作传递。

| 要追踪的行为 | 源码入口 |
|---|---|
| 原生控制台、配置页与接收器 | `xaml/Panel.xaml`、`xaml/Receiver.xaml`、`xaml/Panel.h`、`xaml/Host.cpp` 和 `xaml_host.py`。在 PowerShell 7 运行 `build-windows.ps1` 生成桌面单文件版。 |
| Windows 两端状态同步、设备类型偏好、返回确认 | `desktop.py` 的 `Window.control_reply`、`sync_route`、`stop_route` |
| 登录配对、部署、主 SSH、Puck 采样与选槽 | `frame_pairing.py`、`desktop_backend.py`、`windows_hid.py`、`bridge.py` |
| PC 依赖检查、清理与头显操作 | `pc_setup.py`、`frame/setup_frame.py`、`tests/test_maintenance.py` |
| PC 快捷方式、前台 XInput、共享内存、控件映射 | `input_route.py` 的 `InputLease`、`receiver`、`map_gamepad` |
| 原生中继与 Frame UHID | `native_route.py` 的 `NativeRoute`、`relay`；`frame/native_probe.py` 随正式版部署为 `native_hid.py`。项目根目录的同名 `native_probe.py` 供独立实验使用。 |
| 头显面板、状态机、通用手柄、主通道 | `frame/input-route.patch`、`frame/input_route.cpp`、`frame/desktop_control.cpp`、`frame/control_client.py`、`frame/remote_hid.cpp` |
| 定位校正、头显部署与 EXE 打包 | `frame/heading.patch`、`run-frame.sh`、`FramePuckTracking.spec` |
| 自动回归 | Windows 在项目目录运行 `python -m unittest discover -s tests -v`。`tests/test_pair_route.py` 覆盖安静期间保留路由、原生设备单独创建和等待退出等逻辑。`tests/input_route_test.cpp` 用于 Frame 侧 uinput 事件、按键释放和状态转换验证。 |

## 原生型号识别实验记录

Windows 通过 Steam 自带的 SDL3 打开当前活动的 Puck HID 槽位，读取实物的报告描述符（本机为 278 字节）及原始输入报告。原型绕过 XInput 映射，以便保留触控板和运动传感器字段。实验期间 PC 仍持有手柄，PC 输入独占不属于这次验证。

Windows 监听一个临时回环端口。SSH 将 Frame 的 `127.0.0.1:28165` 反向转发至该端口。Frame 用户进程通过 UHID 创建设备，把输入报告写入内核；Steam 通过 `hidraw` 打开设备。Steam 的属性、字符串与设置读取请求沿同一路径返回 PC。原型缓存来自实物的查询答复，在当前虚拟设备的内存里处理布局清除和设置覆盖。固件、无线配对记录和实体手柄的持久设置均不需要改写。[Linux UHID 接口](https://docs.kernel.org/hid/uhid.html)

| 实验 | Frame 端设备身份 | 实际观察 |
|---|---|---|
| Win App 通用模式 | `BUS_VIRTUAL`，产品名 `Frame Puck Gamepad` | 已实测按键到达 Frame，Steam 按通用手柄处理。 |
| 模拟 Puck 接收器 | USB `28de:1304`，产品名 `Steam Controller Puck` | Steam 进入 Dongle 协议。接收器配对状态查询未获支持，Steam 反复断开重试。 |
| 模拟有线 SC，初版 | USB `28de:1302`，产品名 `Steam Controller` | Steam 读取实体硬件属性并加载 Triton 布局。部分初始化请求返回错误，连接反复重建。 |
| 模拟有线 SC，复测 | 同上，增加会话内设置与映射处理 | 50 秒内仅一次打开，加载 `configset_controller_triton.vdf`。PC 发出 13,172 份 `0x42` 主报告、100 份 `0x7b` 和 14 份 `0x43` 报告。测试按时结束，虚拟设备随即删除。 |

测试用的有线产品 ID 对应 SDL 的 `USB_PRODUCT_VALVE_STEAM_TRITON`。硬件属性实测为 `HWID 74`。上述计数来自同一会话的 PC 中继；Steam 日志独立确认了设备打开与布局选择。[SDL 设备 ID](https://github.com/libsdl-org/SDL/blob/main/src/joystick/usb_ids.h)

## 用独立脚本复现历史实验

1. 将 Puck 留在 Windows PC，唤醒与其配对的手柄。测试时让正式 Win App 的输入目标保持在 PC，以便在 Frame 上区分两种设备。
2. 在项目目录 `FramePuckTracking` 中运行下列命令。将 SSH 别名、地址和主机密钥别名换成已配对的实际值。默认测试 50 秒，`--seconds 120` 可延长到两分钟。测试接收器身份时将 `wired` 换成 `puck`。

   ```powershell
   python native_probe.py frame --address 192.0.2.10 --host-key-alias frame.local --identity wired
   ```

3. 若 SSH 窗口提示 sudo 密码，在该窗口输入头显用户的密码。程序把测试脚本上传到仅该用户可读写的 `/tmp/frame-puck-probe-*.py`。提权的 shell 只负责打开 `/dev/uhid` 并保留文件描述符 3，随即通过 `setpriv` 切回 `steamos` 的 UID、GID 和附属组，使用 `--no-new-privs` 启动 Python。原型会检查自身不以 root 运行。
4. 在 Frame 打开 Steam 的控制器设置，观察设备名并测试左右触控板与陀螺仪。可在第二个普通 SSH 会话查看当前设备和这一轮新增的日志。

   ```sh
   ls -l /dev/hidraw*
   journalctl -k --since '2 minutes ago' --no-pager | grep -i '28de:1302'
   tail -100 ~/.local/share/Steam/logs/controller.txt | grep -Ei 'via USB|HWID|controller_triton|HID IO failure'
   ```

## 独立原型的系统变更与回滚

| 对象 | 本次实际变更 | 结束与核验 |
|---|---|---|
| Frame 内核设备 | 每次临时注册一个 UHID 设备。测得 `hid-generic` 绑定，产生 `/dev/hidraw0`，编号由内核分配。 | 正常结束发出 UHID_DESTROY。异常退出时关闭最后一个 UHID 描述符也会注销设备。可查 `/sys/bus/hid/devices` 中对应 VID/PID 的 `HID_PHYS=frame-puck-probe/slot`。 |
| Frame 权限 | 使用已有 sudo 与 setpriv 打开一次设备；使用系统现有的 hidraw 访问权限。 | 复测结束时 `/dev/uhid` 为 `0600 root:root`。没有添加 udev 规则、用户组、sudoers 条目或设备 ACL。 |
| SSH 与临时文件 | 回环转发 `28165`，每轮生成唯一的助手脚本和会话令牌。 | 控制脚本正常退出会关闭 SSH 并删除本轮脚本。硬中断后先关闭本轮 SSH 窗口，再用 `ss -ltn` 和 `ls /tmp/frame-puck-probe-*.py` 核对。若残留，仅删除已确认属于本轮的文件。 |
| Steam 与 Windows | 客户端正常生成识别日志并加载布局缓存。PC 从现有 SDL3 读取 HID。 | 实验未安装 Windows 驱动、未改写 Steam 配置文件、未更新固件。现有 Win App 继续提供通用路由。 |

## 实机验收与待验证项

Frame 客户端的 Triton 识别和 50 秒持续输入已验证。另用头显自带的 ARM64 Steamworks 库、临时目录及开发测试 App ID 480 调用 Steam Input。初始化成功，独立进程在采样时未枚举到控制器句柄，因此没有取得 `GetInputTypeForHandle` 的返回值。游戏内验收应在实际由 Steam 启动的应用上下文中确认返回 `k_ESteamInputType_SteamController2026`（17），并分别验证左右触控板绑定、运动输入，以及切回 PC 后设备释放。震动回传、游戏级输入验收和长期稳定性仍待验证。[Valve Steam Input API](https://partner.steamgames.com/doc/api/isteaminput#GetInputTypeForHandle)

通用模式实机验收已观察到 A 键和肩键的按下、释放到达 Frame，并可从头显返回 PC。

最终 EXE 实机验收（2026-12-12）。从头显发起原生切换，持续 65 秒以上，Steam 加载 Triton 布局。测试窗口内设备打开 1 次、HID I/O 失败 0 次，只有原生 HID，未出现通用手柄。返回 PC 后状态恢复为 pc，原生设备数量由 1 降为 0，28165 关闭，保持连接的 28164 仍在。
