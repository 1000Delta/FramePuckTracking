# Frame Puck Tracking

一个 Windows 桌面应用，让 Steam Controller（2026）的 Puck 留在 PC 上，也能在 Steam Frame 中看到跟随手柄移动、显示按键和摇杆动作的模型。游戏输入可以在 PC 和头显之间切换。

**只需一个 `FramePuckTracking.exe`。** 应用内置头显桥接组件，负责检查、配置和启动。无需安装 Python 或手动运行脚本。

## 快速开始

准备好 Windows 10 2004 或更新版本的 x64 电脑、桌面 Steam 和已开启开发者模式的 Steam Frame。确保 PC 能通过网络连接头显。

1. 从 [GitHub Actions 的成功构建](https://github.com/1000Delta/FramePuckTracking/actions/workflows/package.yml) 下载 `FramePuckTracking-windows-x64`，解压后把 EXE 放到固定目录。下载附件需要登录 GitHub，旧构建可能不含最新功能。
2. 插入 Puck，按 Steam 键唤醒手柄，双击 EXE。打开 **配置 PC**，如果缺少 Windows OpenSSH，按提示安装。
3. 打开 **配置头显**，选择开发者配对、密码登录或已有 SSH 配置，点击「连接头显」。首次使用按提示完成授权和配置。安装或修复 Controller Utils 会重启头显上的 Steam 和 SteamVR。
4. 在 **控制台** 选择「自动追踪」，戴上头显，让相机看到手柄。方向有偏差时，水平握住手柄朝向正前方，点击「重新对准朝向」。

## 切换游戏输入

- **在这台 PC 上玩，或把这台 PC 的游戏串流到 Frame**，保持默认的「发往 PC」。游戏直接读取手柄，头显模型仍显示按键和摇杆动作。
- **在 Frame 上运行游戏**，选择「原生 Steam Controller」并点击「发往 Frame」。也可从头显里的 Controller Utils 面板切换。

连接头显后可[开启 SteamVR 串流自动切换](doc/input-routing.md#steamvr-串流自动切换)。如果触摸板仍在操作 PC 桌面，可启用[可选的 Steam 前台接收器](doc/input-routing.md#原生模式的输入链路)。

## 更多说明

- [连接与密钥](doc/input-routing.md#pc-检查和依赖管理) · [逐项检测](doc/input-routing.md#逐项检测) · [清理配置](doc/input-routing.md#清理两端配置)
- [输入模式、串流与故障排查](doc/input-routing.md)
- [源码构建与手动调试](doc/development.md)

Frame 端补丁基于 [Controller Utils](https://github.com/kallupx/controller-utils/tree/v0.4.2)，上游代码许可见 [UPSTREAM-LICENSE](UPSTREAM-LICENSE)。
