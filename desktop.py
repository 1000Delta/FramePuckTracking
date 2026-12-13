import ctypes
import json
import os
import queue
import subprocess
import sys
import time
import threading

from desktop_backend import ControllerWorker, FrameConnection, check_authorization
from frame_pairing import identity_choices
from frame.setup_frame import SF_LABELS
from input_route import InputLease, receiver, shortcut_id
from native_route import NativeRoute
from vr_link import VRLink
import pc_setup


CONFIG = pc_setup.CONNECTION
METHODS = {"devkit": "开发者模式主机配对", "password": "输入密码连接", "ssh": "已有 SSH 配置"}
GENERIC = "通用手柄（Steam Input）"
NATIVE = "原生 Steam Controller"
INPUT_PREF = CONFIG.with_name("input-device.json")


def component_rows(labels, values, checking=None):
    rows = []
    for key, title in labels.items():
        state, detail = values.get(key, ("idle", "未检测"))
        if checking in ("all", key):
            state, detail = "idle", "检测中…"
        rows.append(dict(id=key, title=title, state=state, detail=detail))
    return rows


def load_connection():
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        if isinstance(data, dict) and all(isinstance(data.get(k), str) for k in ("profile", "address")):
            method = data.get("method", "ssh")
            return (data["profile"], data["address"], method if isinstance(method, str) and method in METHODS else "ssh",
                    data.get("target") or data["address"] or "frame.local", data.get("user") or "steamos",
                    data.get("identity", "") if method != "password" and isinstance(data.get("identity"), str) else "")
    except (OSError, ValueError):
        pass
    return "frame", "", "devkit", "frame.local", "steamos", ""


def connection_form(request):
    form = {k: request.get(k, "").strip() for k in ("method", "profile", "address", "target", "user", "identity")}
    if form["method"] == "password":
        form["identity"] = ""
    return form


def device_text(message):
    if "SDL3.dll was not found" in message:
        return "未找到 Steam 的 SDL3，请打开「配置 PC」检查。"
    if "No matching Puck" in message:
        return "未检测到 Puck，请将接收器插入 PC。"
    if "no controller is sending" in message:
        return "已检测到 Puck，按 Steam 键唤醒手柄。"
    return message


def connection_error(message):
    if "remote port forwarding failed" in message:
        return "头显转发端口已被占用。请关闭旧版 SSH 转发，再点连接。"
    if "Host key verification failed" in message:
        return "主机密钥验证失败。请先在 Windows OpenSSH 中核对并信任这台头显。"
    if "Permission denied" in message:
        return "SSH 连接被拒绝，请检查网络权限、SSH 用户和密钥。"
    return message


class Window:
    """Controller and connection state for the native XAML control panel."""

    def __init__(self):
        self.profile, self.address, self.method, self.target, self.login, self.identity = load_connection()
        self.identities = [self.identity] if self.identity else []
        self.key_info = ""
        self.mode = "auto"
        self.sc = "正在检测 Puck…"
        self.sf = "未连接"
        self.settings = "连接头显后可用"
        self.feedback = ""
        self.route_message = ""
        self.vr_link = None
        self.vr_note = ""
        self.setup_status = "连接头显后自动检查组件和设备权限。"
        self.log = []
        self.open_setup = False
        self.events = queue.Queue()
        self.worker = ControllerWorker(self.events)
        self.link = self.port = self.control_state = None
        self.route = self.route_ack = self.lease = self.native = None
        self.focus_note = ""
        self.closing = self.control_busy = self.skipped = False
        self.phase = "offline"
        self.reconnect = "--connect" in sys.argv
        try:
            native = json.loads(INPUT_PREF.read_text(encoding="utf-8")) == "native"
        except (OSError, ValueError):
            native = False
        self.input_method = NATIVE if native else GENERIC
        self.pending = None
        self.revision = 0
        self.pc_busy = False
        self.ssh_missing = False
        self.pc_items = {}
        self.sf_items = {}
        self.pc_checking = self.sf_checking = None
        self.sf_checked = ""
        self.pc_result = ""
        self.worker.start()
        self.pc_task("pc_check")

    def pc_task(self, action, settings=None, item="all"):
        if item != "all" and item not in pc_setup.PC_LABELS:
            return
        self.pc_busy = True
        self.pc_checking = item
        form = connection_form(settings) if isinstance(settings, dict) else dict(
            profile=self.profile, address=self.address, method=self.method,
            target=self.target, user=self.login, identity=self.identity)
        if item in ("auth", "all"):
            self.key_info = "正在核对当前头显的密钥授权…"
        self.pc_result = "正在安装 Windows OpenSSH 客户端，请确认管理员授权…" if action == "install_ssh" else "正在处理…"

        def work():
            cleared = False
            keys = info = None
            saved = False
            auth = None
            try:
                if action in ("pc_check", "save_identity", "pc_configure") and item in ("auth", "all"):
                    keys = identity_choices(form["profile"], form["identity"])
                    try:
                        auth, info = check_authorization(form, keys)
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        auth = ("warn", "无法验证")
                        info = str(error) if isinstance(error, ValueError) else "请检查头显连接和系统 SSH 配置。"
                if action == "install_ssh":
                    result = pc_setup.install_ssh()
                elif action == "create_link":
                    pc_setup.windows_links(item=item, create=True)
                    result = pc_setup.PC_LABELS[item] + "已就绪。"
                elif action == "save_identity":
                    if auth[0] != "ok":
                        raise ValueError("密钥未验证，未更改保存的连接设置。")
                    pc_setup.save_connection(CONFIG, form)
                    saved = True
                    result = "已验证并保存。后续连接将使用此选择。"
                elif action == "pc_configure":
                    if form["identity"] and auth[0] != "ok":
                        raise ValueError("所选密钥未通过验证，未覆盖已保存的连接。")
                    result = pc_setup.configure_pc(form)
                    saved = True
                    keys = identity_choices(form["profile"], form["identity"])
                elif action == "clear_pc":
                    result = pc_setup.clear_pc(settings)
                    cleared = "pc_prefs" in settings
                else:
                    result = "检查完成。"
            except Exception as error:
                result = f"操作失败 · {error}"
            try:
                status = pc_setup.inspect_pc(item)
                if action == "save_identity":
                    status.update(pc_setup.inspect_pc("connection"))
            except Exception as error:
                status = {}
                result = f"本机检查失败 · {error}"
            if auth is not None:
                status["auth"] = auth
            if item in ("auth", "all"):
                self.events.put(("keys", (keys, info or "", form if saved else None)))
            self.events.put(("pc_done", (status, result, cleared, pc_setup.ssh_missing())))

        threading.Thread(target=work, daemon=True).start()

    def maintenance_available(self):
        return not (self.pc_busy or self.link or self.native or self.lease or self.reconnect)

    def reset_frame_items(self):
        self.sf_items.clear()
        self.sf_checked = ""
        self.sf_checking = None

    def audit_frame(self, form):
        item = form.get("item", "all")
        if self.sf_checking or (item != "all" and item not in SF_LABELS):
            return
        if self.link and self.phase in ("ready", "install", "access", "blocked") and not self.link.cancel.is_set():
            self.sf_checking = item
            if self.phase == "ready":
                self.link.commands.put("audit_" + item)
            else:
                self.setup_state("working")
                self.link.setup_actions.put("check" if item == "all" else "audit_" + item)
        elif self.maintenance_available():
            self.sf_checking = item
            self.phase = "login"
            self.setup_status = self.sf = "正在只读检查头显…"
            self.link = FrameConnection(self.events, form["profile"].strip(), form["address"].strip(), None,
                                        form["method"], form["target"].strip(), form["user"].strip() or "steamos",
                                        operation="audit", item=item, identity_file=form.get("identity", ""))
            self.link.start()

    def audit_failed(self):
        keys = SF_LABELS if self.sf_checking == "all" else [self.sf_checking]
        for key in keys:
            if key:
                self.sf_items[key] = ("warn", "未能确认")
        self.sf_checking = None

    def confirmation(self):
        if not self.pending:
            return ""
        action = self.pending["action"]
        target = self.pending["target"]
        if self.pending["method"] == "ssh":
            target = self.pending["profile"] + " " + self.pending["address"]
        if action == "clear_pc":
            return f"确认后将检查头显 {target.strip()}。仅在头显桥接已清理时，才会清理下列本机项目。"
        if action == "verify":
            return f"正在检查头显 {target.strip()}，尚未清理 PC。"
        if action == "blocked":
            return f"头显 {target.strip()} · {self.pending['reason']}"
        return f"头显 {target.strip()} · 将单独连接并只清理勾选的项目。"

    def verify_before_pc_cleanup(self, choices):
        form = self.pending
        form.update(action="verify", choices=choices)
        self.phase = "login"
        self.sf = "正在只读检查头显桥接状态…"
        self.link = FrameConnection(self.events, form["profile"].strip(), form["address"].strip(), None,
                                    form["method"], form["target"].strip(), form["user"].strip() or "steamos",
                                    operation="verify", identity_file=form.get("identity", ""))
        self.link.start()

    def finish_verification(self, error):
        link, self.link = self.link, None
        self.phase = "offline"
        self.sf = "未连接"
        form, self.pending = self.pending, None
        if self.closing or link.cancel.is_set() or not form or form["action"] != "verify":
            self.pc_result = "已取消检查，本机未清理。"
            return
        if not link.verified or error:
            reason = connection_error(error) if error else "未收到头显的清理状态。"
            self.record(reason)
            self.pc_result = "未能确认头显桥接已清理，本机未清理。"
            form.update(action="blocked", reason=reason[:300])
            self.pending = form
            return
        self.record("已确认头显桥接已清理。")
        self.pc_task("clear_pc", form["choices"])

    def record(self, text):
        self.log.append(time.strftime("%H:%M:%S  ") + text[:800])
        self.log = self.log[-40:]

    def setup_state(self, phase):
        self.phase = phase
        message = {
            "login": "正在连接并上传检查组件…",
            "checking": "正在检查头显环境…",
            "install": "需要安装或修复 Controller Utils v0.4.2。安装会重启头显的 Steam 和 SteamVR，并配置相机、输入服务和设备规则。",
            "access": "设备权限不足。配置将按需加载输入模块，并为当前用户授权到设备节点重建或头显重启为止。",
            "blocked": "当前版本无法自动配置。请查看执行记录，处理后重新检查。",
            "password": "请输入当前头显用户的 sudo 密码。密码仅用于本次操作。",
            "working": "正在执行，请查看下方记录…",
            "starting": "正在启动追踪服务并验证控制接口…",
            "ready": "追踪服务和控制接口可用。" if self.skipped else "检查通过，追踪服务和控制接口可用。",
            "offline": "已断开，下次连接将重新检查。"
        }[phase]
        if phase == "checking" and self.link and self.link.operation != "connect":
            message = "正在清理头显，请查看执行记录…"
        self.setup_status = message
        if phase in ("install", "access", "blocked", "password"):
            self.open_setup = True
            self.sf = "等待 sudo 授权" if phase == "password" else "需要配置头显"
        elif phase == "ready" and self.skipped:
            self.setup_status = "已跳过设备授权。若要配置全部输入功能，请重连并检查。"
        elif phase != "offline":
            self.sf = message
        self.record(self.setup_status)

    def setup_action(self, action, password):
        if not self.link or self.link.cancel.is_set():
            return
        if self.phase == "ready" and action == "check":
            self.reconnect = True
            self.toggle()
            return
        if self.phase == "password":
            if action not in ("authorize", "skip"):
                return
            if action == "authorize" and (not password or any(c in password for c in "\r\n\0")):
                self.setup_status = "请输入有效的 sudo 密码。"
                return
            action = "" if action == "skip" else password
        elif self.phase not in ("install", "access", "blocked"):
            return
        elif action == "skip":
            self.skipped = True
        self.setup_state("working")
        if action != "skip":
            self.reset_frame_items()
        self.link.setup_actions.put(action)

    def change_mode(self):
        mode = self.mode
        self.worker.mode = mode
        if mode != "auto" and self.link and self.route in ("preparing", "frame", "native_frame"):
            self.link.commands.put("route_pc")
            self.stop_route()
        self.sc = "正在读取手柄状态…" if mode == "auto" else "正在设置红外灯…"


    def save_input_method(self):
        value = "native" if self.input_method == NATIVE else "generic"
        try:
            INPUT_PREF.parent.mkdir(parents=True, exist_ok=True)
            tmp = INPUT_PREF.with_suffix(".tmp")
            tmp.write_text(json.dumps(value), encoding="utf-8")
            tmp.replace(INPUT_PREF)
            self.pc_items.update(pc_setup.inspect_pc("preference"))
            self.feedback = ("选择「发往 Frame」后生效。" if value == "generic" else
                              "发往 Frame 时按提示授权。原生模式下 PC 软件仍可能读取实体手柄。")
        except OSError:
            self.feedback = "本次选择已生效，偏好保存失败。"

    def picker_locked(self):
        active = self.route in ("preparing", "returning", "frame", "native_frame")
        return self.control_busy or self.native is not None or active

    def snapshot(self):
        locked = self.picker_locked()
        enabled, live, light, smooth = self.control_state or (False, False, 0, 0)
        can = self.control_state is not None and not self.control_busy
        can_route = can and self.route is not None
        opening, self.open_setup = self.open_setup, False
        busy = self.phase in ("working", "checking", "starting", "login")
        return dict(sc=self.sc, sf=self.sf, phase=self.phase, busy=busy,
                    pcItems=component_rows(pc_setup.PC_LABELS, self.pc_items, self.pc_checking),
                    sfItems=component_rows(SF_LABELS, self.sf_items, self.sf_checking),
                    sfChecked=self.sf_checked,
                    canAudit=not self.sf_checking and (self.maintenance_available() or
                             bool(self.phase in ("ready", "install", "access", "blocked") and self.link
                                  and not self.link.cancel.is_set())),
                    pcResult=self.pc_result, pcBusy=self.pc_busy,
                    identity=self.identity, identities=self.identities, keyInfo=self.key_info,
                    sshMissing=self.ssh_missing,
                    maintenance=self.maintenance_available(), revision=self.revision, confirm=self.confirmation(),
                    cleanupStep=self.pending["action"] if self.pending else "",
                    profile=self.profile, address=self.address, method=self.method,
                    target=self.target, user=self.login, mode=self.mode,
                    native=self.input_method == NATIVE, picker=not locked and not self.pc_busy,
                    connect=self.port is not None and not self.pending and not (self.link and self.link.cancel.is_set())
                            and (not self.pc_busy or self.link is not None),
                    settings=self.settings, feedback=self.feedback, route=self.route_message or "当前：PC",
                    focusAvailable=self.route == "native_frame" and self.native is not None,
                    vrAuto=self.vr_link is not None, vrNote=self.vr_link.status if self.vr_link else self.vr_note,
                    focusActive=self.native is not None and self.lease is not None,
                    route_pc=can_route and self.route not in ("pc", "returning"),
                    route_frame=can_route and self.mode == "auto" and not locked and self.lease is None,
                    tracking=can, enabled=enabled, align=can and enabled and live and self.mode == "auto",
                    light=f"{light}%" if self.control_state else "—",
                    smooth=f"{smooth} ms" if self.control_state else "—",
                    brightness_down=can and light > 0, brightness_up=can and light < 100,
                    smoothing_down=can and smooth > 0, smoothing_up=can and smooth < 150,
                    setup=self.setup_status, showSetup=opening, log="\n".join(self.log)[-6000:])

    def dispatch(self, request):
        action = request.get("action")
        if self.pending:
            if self.pending["action"] == "verify":
                if action == "cancel":
                    self.link.cancel.set()
                    self.sf = "正在取消检查…"
                return
            if self.pending["action"] == "blocked":
                if action in ("dismiss", "go_frame"):
                    self.pending = None
                    self.open_setup = action == "go_frame"
                    if self.open_setup:
                        self.setup_status = "先检查连接设置，再选择下方的「选择头显清理项」。请勿先点「连接头显」，以免重新部署桥接。"
                return
            if action == "cancel":
                self.pending = None
                return
            if action != "confirm" or not self.maintenance_available():
                return
            action = self.pending["action"]
            allowed = pc_setup.PC_CHOICES if action == "clear_pc" else FrameConnection.CHOICES
            choices = {name for name in allowed if request.get(name) is True}
            if not choices:
                return
            if action == "clear_pc":
                self.verify_before_pc_cleanup(choices)
                return
            request, self.pending = self.pending, None
            request["choices"] = choices
        elif action in ("clear_pc", "cleanup"):
            if self.maintenance_available():
                self.pending = request.copy()
            return
        if action == "pc_check" and not self.pc_busy:
            self.pc_task(action, request if "method" in request else None, request.get("item", "all"))
        elif action == "create_link" and not self.pc_busy and request.get("item") in pc_setup.LINK_FOLDERS:
            self.pc_task(action, item=request["item"])
        elif action == "save_identity" and self.maintenance_available():
            self.pc_task(action, connection_form(request), "auth")
        elif action == "sf_check":
            self.audit_frame(request)
        elif action == "form_changed" and not self.link:
            self.reset_frame_items()
            self.key_info = ""
            self.pc_items.pop("auth", None)
        elif action == "install_ssh" and self.ssh_missing and self.maintenance_available():
            self.pc_task(action)
        elif action == "steam":
            try:
                pc_setup.steam_sdl()
                os.startfile("steam://open/games")
            except OSError:
                os.startfile("https://store.steampowered.com/about/")
        elif action in ("connect", "cleanup", "pc_configure") and self.maintenance_available():
            if action != "pc_configure" and not self.port:
                self.setup_status = "本机桥接端口不可用，请重启应用。"
                return
            form = connection_form(request)
            if action == "pc_configure":
                self.pc_task(action, form)
            else:
                self.method, self.identity = form["method"], form["identity"]
                self.profile, self.address = form["profile"], form["address"]
                self.target, self.login = form["target"], form["user"]
                if self.identity and "sf_pair" in request.get("choices", ()):
                    self.setup_status = "请使用自动配对方式撤销本应用的专用授权。"
                    return
                self.toggle(action, request.get("choices"))
        elif action == "vr_auto":
            self.vr_note = ""
            if self.vr_link:
                self.vr_link = None
            elif self.phase == "ready" and self.link and self.link.headset_id:
                try:
                    self.vr_link = VRLink(self.link.headset_id)
                except OSError:
                    self.vr_note = "未找到本机 Steam，未启用自动切换。"
            else:
                self.vr_note = "请连接头显并确认设备校准信息可用。"
        elif action == "focus_receiver" and self.route == "native_frame" and self.native:
            self.focus_note = ""
            if self.lease:
                self.lease.close()
                self.lease = None
            else:
                try:
                    self.lease = InputLease(focus_only=True)
                except (OSError, ValueError) as error:
                    self.focus_note = str(error)
        elif action == "disconnect" and self.link:
            self.toggle()
        elif action in ("configure", "check", "skip", "authorize"):
            self.setup_action(action, request.get("password", ""))
        elif action in ("auto", "on", "off"):
            self.mode = action
            self.change_mode()
        elif action in ("generic", "native") and not self.picker_locked():
            self.input_method = NATIVE if action == "native" else GENERIC
            self.save_input_method()
        elif action in ("tracking", "recenter", "acquire", "route_pc", "route_frame",
                        "brightness_up", "brightness_down", "smoothing_up", "smoothing_down"):
            if self.vr_link and action in ("route_pc", "route_frame"):
                self.vr_link.manual()
            self.send_control(action)

    def send_control(self, command):
        if not self.link or self.link.cancel.is_set() or self.control_busy or not self.control_state:
            return
        if command == "tracking":
            command = "disable" if self.control_state[0] else "enable"
        self.control_busy = True
        self.feedback = "等待头显确认…"

        self.link.commands.put(command)

    def control_reply(self, command, fields):
        if command not in ("status","route_error","route_active","route_native_active","route_restored"):
            self.control_busy = False
        if (len(fields) in (5, 6) and fields[0] in ("ok", "inactive")
                and fields[1] in ("0", "1") and fields[2] in ("0", "1")
                and fields[3].isdigit() and fields[4].isdigit()):
            enabled, live = fields[1] == "1", fields[2] == "1"
            light, smooth = int(fields[3]), int(fields[4])
            self.control_state = (enabled, live, light, smooth)
            state = ("追踪会话已连接" if live else "等待追踪会话") if enabled else "追踪已关闭"
            self.settings = state
            next_route = fields[5] if len(fields) == 6 else None
            if self.route != next_route:
                self.route_ack = None
                if next_route == "pc" and self.route == "returning":
                    self.feedback = "已返回 PC，可以更换 Frame 手柄类型。"
            self.route = next_route
            if fields[0] == "inactive":
                self.feedback = "当前没有追踪会话。请戴上头显、唤醒手柄并选择自动追踪。"
            elif command != "status" and not command.startswith("route_"):
                self.feedback = {"recenter": "已请求重新对准。请水平持握，让手柄朝向正前方。",
                                   "acquire": "已开始重新定位。请将手柄置于相机视野内，按头显提示操作。"
                                   }.get(command, "头显已确认设置。")
        elif command == "status" and self.route in ("frame", "native_frame", "preparing"):
            self.settings = "等待头显状态更新…"
        else:
            self.control_state = None
            self.route = None
            self.stop_route()
            self.settings = "控制接口暂无响应。请确认头显运行的是此版本的追踪程序。"
            if command != "status":
                self.feedback = "未收到操作确认。"


    def stop_route(self):
        self.worker.pc_overlay = False
        self.focus_note = ""
        self.worker.native_overlay = None
        if self.native:
            self.native.cancel.set()
            if not self.native.is_alive():
                self.native = None

        self.worker.input_receiver = None
        self.worker.forward_slot = None
        if self.lease:
            self.lease.close()
            self.lease = None

    def sync_route(self):
        state = self.route
        if not self.link or self.link.cancel.is_set() or self.closing:
            self.stop_route()
            return
        if state not in ("preparing", "frame", "native_frame"):
            self.stop_route()
        self.worker.pc_overlay = state == "pc" and self.native is None
        now = time.monotonic()
        if self.lease:
            self.lease.heartbeat(self.worker.a_pressed_at)
        if state == "preparing" and not self.route_ack:
            try:
                if self.input_method == NATIVE:
                    if not self.native:
                        if not self.link.native_context:
                            raise OSError("请重新连接头显以加载原生手柄组件。")
                        if self.mode != "auto":
                            raise OSError("请先选择自动追踪。")
                        slot = self.worker.sample_slot if now - self.worker.sample_time < 2 else None
                        self.native = NativeRoute(self.link.native_context, slot)
                        self.native.start()
                        self.feedback = "正在连接原生手柄，请在授权窗口输入头显密码（如有提示）。"
                    if not self.native.is_alive():
                        raise OSError(self.native.error or "原生连接结束，请重试。")
                    if self.native.ready.is_set():
                        self.route_ack = "route_native_active"
                elif not self.lease:
                    if now - self.worker.sample_time > 2 or self.mode != "auto":
                        raise OSError("请戴上头显、唤醒手柄并选择自动追踪，再切到 Frame。")
                    self.lease_slot = self.worker.sample_slot
                    self.lease = InputLease()
                if self.lease and self.lease.error:
                    raise OSError(self.lease.error)
                if self.lease and self.lease.sample() is not None:
                    self.route_ack = "route_active"
                elif self.lease and now - self.lease.started > 65:
                    raise OSError("Steam 接收器启动超时，请检查 Steam 是否正在运行。")
            except (OSError, ValueError) as error:
                self.feedback = str(error)
                self.stop_route()
                self.route_ack = "route_error"
            if self.route_ack:
                self.link.commands.put(self.route_ack)
        elif state == "native_frame":
            if not self.native or not self.native.is_alive():
                self.worker.native_overlay = None
                if self.route_ack != "route_pc":
                    self.feedback = (self.native.error if self.native else None) or "原生手柄已断开。"
                    self.route_ack = "route_pc"
                    self.link.commands.put("route_pc")
            elif self.route_ack != "route_pc":
                self.worker.native_overlay = self.native
                if self.lease:
                    error = self.lease.error
                    alive = self.lease.receiver_alive()
                    if error or (not alive and now - self.lease.started > 60):
                        self.focus_note = error or "Steam 前台接收器未响应。"
                        self.lease.close()
                        self.lease = None
                    elif alive:
                        self.focus_note = {1: "前台接收器正在等待 XInput。", 2: "前台接收器已检测到 XInput。"}.get(
                            self.lease.memory[50], "接收器失焦，PC 可能恢复桌面操作。")
                    else:
                        self.focus_note = "正在启动 Steam 前台接收器…"
                self.feedback = "Frame 正在接收原生 HID 输入。" + self.focus_note
        elif state == "frame":
            if self.lease and not self.lease.error and self.lease.receiver_alive():
                self.worker.forward_slot = self.lease_slot
                self.worker.input_receiver = self.lease
            elif self.route_ack != "route_pc":
                self.feedback = (self.lease.error if self.lease else None) or "输入流已中断，正在返回 PC。"
                self.stop_route()
                self.route_ack = "route_pc"
                self.link.commands.put("route_pc")
        elif state == "returning" and not self.native and self.route_ack != "route_restored":
            self.route_ack = "route_restored"
            self.link.commands.put(self.route_ack)
        label = {None: "", "pc": "当前：PC · 本地或串流", "frame": "当前：Frame", "preparing": "等待接收器 · 可按 A 识别",
                 "returning": "正在恢复 PC…", "unavailable": "切换失败", "no_gamepad": "头显输入不可用"}
        label["native_frame"] = "当前：Frame · 原生 SC"
        if state == "preparing" and self.input_method == NATIVE:
            label["preparing"] = "正在连接原生 SC…"
        self.route_message = label.get(state, "")

    def toggle(self, operation="connect", choices=None):
        if self.link:
            self.stop_route()
            self.control_state = None
            self.sf = "正在断开…"
            self.link.cancel.set()
            return
        self.skipped = False
        self.reset_frame_items()
        self.setup_state("login")
        self.link = FrameConnection(self.events, self.profile.strip(), self.address.strip(), self.port,
                                    self.method, self.target.strip(), self.login.strip() or "steamos",
                                    operation=operation, choices=choices, identity_file=self.identity)
        self.link.start()

    def refresh(self):
        while not self.events.empty():
            key, value = self.events.get_nowait()
            if key == "keys":
                keys, self.key_info, saved = value
                if keys is not None:
                    self.identities = keys
                if saved:
                    self.profile, self.address, self.method = saved["profile"], saved["address"], saved["method"]
                    self.target, self.login, self.identity = saved["target"], saved["user"], saved["identity"]
            elif key == "pc_done":
                self.pc_busy = False
                report, self.pc_result, cleared, self.ssh_missing = value
                self.pc_items.update(report)
                self.pc_checking = None
                if cleared:
                    self.profile, self.address, self.method, self.target, self.login, self.identity = load_connection()
                    self.identities = []
                    self.key_info = ""
                    self.revision += 1
                    self.input_method = GENERIC
                    self.mode = "auto"
                    self.change_mode()
                    self.log.clear()
                    self.feedback = ""
                    self.sf = "未连接"
                    self.setup_status = "连接头显后自动检查组件和设备权限。"
            elif key == "sc":
                self.sc = device_text(value)
            elif key == "port":
                self.port = value
            elif key == "auth" and self.link and not self.link.cancel.is_set():
                self.sf = value
                self.record(value)
            elif key == "items" and self.link and not self.link.cancel.is_set():
                self.sf_items.update(value)
                scope = SF_LABELS[next(iter(value))] if len(value) == 1 else "全部检测"
                self.sf_checked = time.strftime("%H:%M:%S") + " · " + scope
                self.sf_checking = None
            elif key == "audit_error":
                self.audit_failed()
            elif key == "setup" and self.link and not self.link.cancel.is_set():
                self.setup_state(value)
            elif key == "log":
                self.record(value)
            elif key == "connected" and self.link and not self.link.cancel.is_set():
                self.setup_state("ready")
                self.sf = f"已连接 {value}  ·  头显追踪程序已运行"

                self.settings = "正在读取头显设置…"
                try:
                    pc_setup.save_connection(CONFIG, dict(profile=self.link.profile, address=self.link.address,
                                                          method=self.link.method, user=self.link.user,
                                                          target=self.link.target, identity=self.link.identity_file))
                    self.pc_items.update(pc_setup.inspect_pc("connection"))
                except OSError:
                    self.sf = self.sf + "（连接配置保存失败）"
            elif key == "control" and self.link and not self.link.cancel.is_set():
                self.control_reply(*value)
            elif key == "disconnected":
                if self.link.operation == "verify":
                    self.finish_verification(value)
                    continue
                if self.link.operation == "audit":
                    canceled = self.link.cancel.is_set()
                    self.link = None
                    self.phase, self.sf = "offline", "未连接"
                    if canceled or value or self.sf_checking:
                        self.audit_failed()
                        self.setup_status = "已取消检查。" if canceled else "检查失败 · " + connection_error(value)
                    else:
                        self.setup_status = "只读检查完成。点击「连接头显」可按需配置并启动桥接。"
                    self.record(self.setup_status)
                    continue
                self.sf_checking = None
                if self.link.operation == "connect":
                    failed = value and self.phase in ("starting", "ready")
                    for name in ("service", "control"):
                        self.sf_items[name] = ("warn", "连接异常") if failed else ("idle", "已断开")
                    if self.phase == "starting" and value:
                        self.sf_items["bridge"] = ("warn", "启动失败 · 请复查")
                if self.link.cancel.is_set() and self.phase in ("working", "starting", "checking", "password"):
                    self.reset_frame_items()
                cleaning = self.link.operation != "connect" and not self.link.cancel.is_set()
                self.setup_state("offline")
                self.link = None
                self.route = self.route_ack = None
                self.vr_link = None
                self.vr_note = ""
                self.route_message = ""
                self.stop_route()
                self.control_state = None
                self.control_busy = False
                self.settings = "连接头显后可用"
                self.feedback = ""

                self.sf = "未连接"
                if cleaning:
                    self.setup_status = "清理未完成，请查看执行记录。" if value else "所选项目处理完毕。各项处理结果见执行记录。"
                    self.open_setup = True
                if value:
                    reason = connection_error(value)
                    if self.method == "password" and "Permission denied (" in value:
                        reason = "密码登录失败，请检查头显用户名和开发者模式密码。"
                    self.sf = "已断开 · " + reason
                    if not cleaning:
                        self.setup_status = "连接或启动失败，请查看执行记录。"
                    self.record(reason)
                    self.open_setup = True
        if self.reconnect and self.port and not self.link and not self.closing:
            self.reconnect = False
            self.toggle()
        self.sync_route()
        if self.vr_link and self.link and not self.link.cancel.is_set() and not self.closing:
            self.vr_link.poll(time.monotonic())
            command = self.vr_link.command(self.route, self.control_busy or not self.control_state,
                                           self.input_method)
            if command and self.mode == "auto":
                self.send_control(command)

    def close(self):
        self.closing = True
        if self.link:
            self.link.cancel.set()
        self.worker.stop_requested.set()
        self.stop_route()
        while self.link or self.worker.is_alive() or self.native or self.pc_busy:
            self.refresh()
            time.sleep(.05)



def main():
    if sys.argv[1:] == ["--check-ssh"]:
        # Exercise the inherited DLL search path from inside the frozen EXE.
        try:
            pc_setup.verify_clients()
        except Exception:
            sys.exit(1)
        return
    from xaml_host import run
    if getattr(sys, "frozen", False) and (game := shortcut_id()):
        receiver(game)
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, "Local\\FramePuckTracking.Desktop")
    if mutex and ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "控制窗口已经打开。", "Frame Puck Tracking", 0x40)
        return
    app = Window()
    try:
        def tick(request):
            if request:
                app.dispatch(request)
            app.refresh()
            return app.snapshot()
        run(tick)
    finally:
        app.close()


if __name__ == "__main__":
    main()
