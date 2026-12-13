#pragma once
#include <commdlg.h>
#pragma comment(lib, "comdlg32.lib")

#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Data.Json.h>
#include <winrt/Windows.UI.Xaml.h>
#include <winrt/Windows.UI.Xaml.Automation.h>
#include <winrt/Windows.UI.Xaml.Controls.h>
#include <winrt/Windows.UI.Xaml.Controls.Primitives.h>
#include <winrt/Windows.UI.Xaml.Markup.h>
#include <winrt/Windows.UI.Xaml.Media.h>
#include <winrt/Windows.UI.Xaml.Shapes.h>
#include <deque>
#include "Layout.h"

using namespace winrt;
using namespace Windows::UI::Xaml;
using namespace Windows::UI::Xaml::Controls;
using namespace Windows::Data::Json;

struct ControlPanel {
    FrameworkElement root{nullptr};
    std::deque<hstring> actions;
    hstring phase, last, previousKeys, resultAction;
    double revision = 0;
    bool updating = false, initialized = false, receiver = false;
    const wchar_t* methods[3] = {L"devkit", L"password", L"ssh"};
    const wchar_t* modes[3] = {L"auto", L"on", L"off"};

    template<typename T = FrameworkElement> T find(const wchar_t* name) {
        return root.FindName(name).as<T>();
    }
    void show(const wchar_t* name, bool visible) {
        find(name).Visibility(visible ? Visibility::Visible : Visibility::Collapsed);
    }
    void label(const wchar_t* name, hstring const& value) {
        find<Button>(name).Content(box_value(value));
    }
    void text(const wchar_t* name, hstring const& value) {
        auto block = find<TextBlock>(name);
        if (block.Text() != value) block.Text(value);
    }
    void page(bool setup, bool pc = false) {
        show(L"home", !setup && !pc);
        show(L"pcPage", pc);
        show(L"setupPage", setup);
        for (auto name : {L"console", L"configurePage", L"pcTab"}) {
            bool selected = wcscmp(name, pc ? L"pcTab" : setup ? L"configurePage" : L"console") == 0;
            find<Button>(name).Background(Media::SolidColorBrush(
                selected ? Windows::UI::Color{255,36,75,78} : Windows::UI::Color{0,0,0,0}));
        }
    }
    void methodFields() {
        int index = find<ComboBox>(L"method").SelectedIndex();
        show(L"pairHint", index == 0);
        show(L"user", index == 1);
        show(L"profile", index == 2);
        show(L"address", index == 2);
        show(L"target", index != 2);
        show(L"keyOptions", index != 1);
        text(L"keyHint", index == 0 ? L"自动使用应用专用密钥。手动选择时仅使用已授权的密钥，不会重新配对。"
                                     : L"自动沿用 SSH 配置，也可指定一把密钥。只保存文件路径。");
    }
    hstring chosenKey() {
        auto box = find<ComboBox>(L"identity");
        if (box.SelectedIndex() <= 0 || find<ComboBox>(L"method").SelectedIndex() == 1) return {};
        return unbox_value<hstring>(box.SelectedItem());
    }
    void selectKey(hstring const& path) {
        auto box = find<ComboBox>(L"identity");
        if (path.empty()) { box.SelectedIndex(0); return; }
        for (uint32_t i = 1; i < box.Items().Size(); ++i) {
            if (unbox_value<hstring>(box.Items().GetAt(i)) == path) {
                box.SelectedIndex(i);
                return;
            }
        }
        box.Items().Append(box_value(path));
        box.SelectedIndex(box.Items().Size()-1);
    }
    void browseKey() {
        wchar_t path[32768]{};
        OPENFILENAMEW dialog{sizeof(dialog)};
        dialog.hwndOwner = GetActiveWindow();
        dialog.lpstrTitle = L"选择已授权的 SSH 私钥文件";
        dialog.lpstrFilter = L"所有文件\0*.*\0\0";
        dialog.lpstrFile = path;
        dialog.nMaxFile = ARRAYSIZE(path);
        dialog.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_DONTADDTORECENT;
        if (GetOpenFileNameW(&dialog)) selectKey(hstring(path));
    }
    const wchar_t* choices[8] = {L"pc_links", L"pc_cache", L"pc_prefs", L"pc_key",
                                 L"sf_bridge", L"sf_acl", L"sf_app", L"sf_pair"};
    bool choosingPC = false;

    bool selected(const wchar_t* name) {
        auto box = find<CheckBox>(name);
        auto value = box.IsChecked();
        return box.IsEnabled() && value && value.Value();
    }

    void components(bool pc, JsonArray const& values, bool enabled) {
        auto rows = find<StackPanel>(pc ? L"pcRows" : L"sfRows").Children();
        for (uint32_t i = 0; i < values.Size(); ++i) {
            auto item = values.GetObjectAt(i);
            if (rows.Size() == i) {
                auto layout = root.Resources().Lookup(box_value(L"ComponentRow")).as<DataTemplate>();
                auto row = layout.LoadContent().as<Grid>();
                auto title = item.GetNamedString(L"title");
                row.Children().GetAt(1).as<TextBlock>().Text(title);
                auto button = row.Children().GetAt(3).as<Button>();
                auto hint = L"单独检测 " + title;
                Automation::AutomationProperties::SetName(button, hint);
                ToolTipService::SetToolTip(button, box_value(hint));
                auto id = item.GetNamedString(L"id");
                button.Click([this, pc, id](auto&&, auto&&) { enqueue(pc ? L"pc_check" : L"sf_check", id); });
                if (pc && (id == L"links" || id == L"menu")) {
                    auto create = row.Children().GetAt(4).as<Button>();
                    Automation::AutomationProperties::SetName(create, L"创建" + title);
                    create.Click([this, id](auto&&, auto&&) { enqueue(L"create_link", id); });
                }
                rows.Append(row);
            }
            auto cells = rows.GetAt(i).as<Grid>().Children();
            auto state = item.GetNamedString(L"state");
            auto detail = item.GetNamedString(L"detail");
            auto status = cells.GetAt(2).as<TextBlock>();
            if (status.Text() != detail || !status.Tag() || unbox_value<hstring>(status.Tag()) != state) {
                Windows::UI::Color color = state == L"ok" ? Windows::UI::Color{255,100,221,155} :
                    state == L"missing" ? Windows::UI::Color{255,255,116,121} :
                    state == L"warn" ? Windows::UI::Color{255,251,191,104} : Windows::UI::Color{255,158,175,196};
                auto brush = Media::SolidColorBrush(color);
                cells.GetAt(0).as<Shapes::Ellipse>().Fill(brush);
                status.Foreground(brush);
                status.Text(detail);
                status.Tag(box_value(state));
            }
            cells.GetAt(3).as<Button>().IsEnabled(enabled);
            auto id = item.GetNamedString(L"id");
            if (pc && (id == L"links" || id == L"menu")) {
                auto create = cells.GetAt(4).as<Button>();
                create.Visibility(state == L"missing" ? Visibility::Visible : Visibility::Collapsed);
                create.IsEnabled(enabled);
            }
        }
    }

    void enqueue(hstring const& name, hstring const& item = {}) {
        JsonObject request;
        if (name == L"pc_check" || name == L"save_identity" || name == L"create_link" ||
            name == L"form_changed" || name == L"pc_configure" || name == L"install_ssh")
            resultAction = name;
        if (!item.empty()) request.SetNamedValue(L"item", JsonValue::CreateStringValue(item));
        if (name == L"clear_pc" || name == L"cleanup") {
            choosingPC = name == L"clear_pc";
            show(L"pcOptions", choosingPC);
            show(L"sfOptions", !choosingPC);
            find<CheckBox>(L"sf_pair").IsEnabled(find<ComboBox>(L"method").SelectedIndex() == 0 && chosenKey().empty());
            for (int i=0; i<8; ++i) find<CheckBox>(choices[i]).IsChecked(i == 0 || i == 1 || i == 4);
            find<Button>(L"confirm").IsEnabled(true);
        }
        if (name == L"confirm") {
            for (int i=0; i<8; ++i)
                if ((i < 4) == choosingPC && selected(choices[i]))
                    request.SetNamedValue(choices[i], JsonValue::CreateBooleanValue(true));
        }
        if (name == L"pc_check" || name == L"save_identity" ||
            ((name == L"connect" || name == L"pc_configure" || name == L"cleanup" || name == L"clear_pc" || name == L"sf_check")
            && phase == L"offline")) {
            auto index = find<ComboBox>(L"method").SelectedIndex();
            if (index < 0) return;
            request.SetNamedValue(L"method", JsonValue::CreateStringValue(methods[index]));
            request.SetNamedValue(L"identity", JsonValue::CreateStringValue(chosenKey()));
            for (auto field : {L"profile", L"address", L"user", L"target"})
                request.SetNamedValue(field, JsonValue::CreateStringValue(find<TextBox>(field).Text()));
        }
        if (name == L"authorize") {
            auto box = find<PasswordBox>(L"password");
            request.SetNamedValue(L"password", JsonValue::CreateStringValue(box.Password()));
            box.Password(L"");
        }
        request.SetNamedValue(L"action", JsonValue::CreateStringValue(name));
        actions.push_back(request.Stringify());
    }
    hstring next() {
        if (actions.empty()) return {};
        auto command = std::move(actions.front());
        actions.pop_front();
        return command;
    }
    void init(bool steam = false) {
        receiver = steam;
        root = Markup::XamlReader::Load(steam ? receiverLayout : mainLayout).as<FrameworkElement>();
        if (steam) {
            find<Button>(L"back").Click([this](auto&&, auto&&){ enqueue(L"return"); });
            find<ComboBox>(L"slot").SelectionChanged([this](auto&&, auto&&) {
                auto picker = find<ComboBox>(L"slot");
                if (updating || picker.SelectedIndex() < 0) return;
                auto choice = unbox_value<hstring>(picker.SelectedItem());
                JsonObject request;
                request.SetNamedValue(L"slot", JsonValue::CreateNumberValue(
                    picker.SelectedIndex() == 0 ? 0 : choice.back() - L'0'));
                actions.push_back(request.Stringify());
            });
            return;
        }
        page(false);
        find<Button>(L"console").Click([this](auto&&, auto&&){ page(false); });
        find<Button>(L"pcTab").Click([this](auto&&, auto&&){ page(false, true); enqueue(L"pc_check"); });
        find<Button>(L"configurePage").Click([this](auto&&, auto&&){ page(true); });
        find<Button>(L"browseKey").Click([this](auto&&, auto&&){ browseKey(); });
        find<Button>(L"testKey").Click([this](auto&&, auto&&){ enqueue(L"pc_check", L"auth"); });
        find<ComboBox>(L"identity").SelectionChanged([this](auto&&,auto&&){
            if (!updating && initialized) enqueue(L"form_changed");
        });
        for (auto name : {L"connect", L"configure", L"skip", L"check", L"route_pc", L"route_frame", L"focus_receiver", L"vr_auto",
                          L"tracking", L"acquire", L"recenter", L"brightness_down", L"brightness_up",
                          L"steam", L"pc_configure", L"pc_check", L"sf_check", L"install_ssh", L"clear_pc", L"save_identity",
                          L"cleanup", L"confirm", L"cancel", L"dismiss", L"go_frame", L"smoothing_down", L"smoothing_up"}) {
            find<Button>(name).Click([this,name](auto&&, auto&&){
                if (!initialized) return;
                if (wcscmp(name, L"connect") == 0 && phase != L"offline") enqueue(L"disconnect");
                else if (wcscmp(name, L"configure") == 0 && phase == L"password") enqueue(L"authorize");
                else enqueue(name);
            });
        }
        auto changed = [this](auto&&,auto&&) {
            bool any = false;
            for (int i=0; i<8; ++i) if ((i < 4) == choosingPC && selected(choices[i])) any = true;
            find<Button>(L"confirm").IsEnabled(any);
        };
        for (auto name : choices) {
            find<CheckBox>(name).Checked(changed);
            find<CheckBox>(name).Unchecked(changed);
        }
        for (auto item : {L"开发者模式主机配对", L"输入密码连接", L"已有 SSH 配置"})
            find<ComboBox>(L"method").Items().Append(box_value(hstring(item)));
        for (auto item : {L"自动追踪", L"红外常亮", L"关闭红外"})
            find<ComboBox>(L"mode").Items().Append(box_value(hstring(item)));
        for (auto item : {L"通用手柄（Steam Input）", L"原生 Steam Controller"})
            find<ComboBox>(L"device").Items().Append(box_value(hstring(item)));
        find<ComboBox>(L"method").SelectionChanged([this](auto&&,auto&&){
            methodFields();
            if (!updating && initialized) { selectKey(L""); enqueue(L"form_changed"); }
        });
        for (auto field : {L"profile", L"address", L"user", L"target"})
            find<TextBox>(field).TextChanging([this,field](auto&&,auto&&){
                if (!updating && initialized && phase == L"offline") {
                    if (wcscmp(field, L"address") != 0) selectKey(L"");
                    enqueue(L"form_changed");
                }
            });
        find<ComboBox>(L"mode").SelectionChanged([this](auto&&,auto&&){
            int index = find<ComboBox>(L"mode").SelectedIndex();
            if (!updating && index >= 0) enqueue(modes[index]);
        });
        find<ComboBox>(L"device").SelectionChanged([this](auto&&,auto&&){
            if (!updating) enqueue(find<ComboBox>(L"device").SelectedIndex() == 1 ? L"native" : L"generic");
        });
    }
    void update(hstring const& data) {
        if (data.empty() || last == data) return;
        last = data;
        auto state = JsonObject::Parse(data);
        updating = true;
        if (receiver) {
            text(L"status", state.GetNamedString(L"status"));
            bool focus = state.GetNamedBoolean(L"focusOnly");
            text(L"receiverHint", focus ? L"保持前台以使用 Steam 游戏手柄布局。无法阻止其他程序直接读取手柄。" : L"保持此窗口在前台以转发输入。");
            label(L"back", focus ? L"关闭接收器，保留原生 SC" : L"返回 PC");
            auto picker = find<ComboBox>(L"slot");
            auto slots = state.GetNamedArray(L"choices");
            show(L"slot", slots.Size() > 1);
            picker.Items().Clear();
            picker.Items().Append(box_value(L"自动识别"));
            picker.SelectedIndex(0);
            for (auto value : slots) {
                picker.Items().Append(box_value(L"XInput " + to_hstring(int(value.GetNumber()))));
                if (state.GetNamedNumber(L"slot") == value.GetNumber())
                    picker.SelectedIndex(picker.Items().Size()-1);
            }
            updating = false;
            return;
        }
        show(L"focus_receiver", state.GetNamedBoolean(L"focusAvailable"));
        label(L"vr_auto", state.GetNamedBoolean(L"vrAuto") ? L"关闭 SteamVR 串流自动切换" : L"开启 SteamVR 串流自动切换");
        find<Button>(L"vr_auto").IsEnabled(state.GetNamedString(L"phase") == L"ready");
        text(L"vrNote", state.GetNamedString(L"vrNote"));
        show(L"vrNote", !state.GetNamedString(L"vrNote").empty());
        label(L"focus_receiver", state.GetNamedBoolean(L"focusActive") ? L"关闭 Steam 前台接收器" : L"启动 Steam 前台接收器（实验）");
        auto confirm = state.GetNamedString(L"confirm");
        auto step = state.GetNamedString(L"cleanupStep");
        bool blocked = step == L"blocked", checking = step == L"verify";
        bool prompt = !step.empty() && !blocked;
        bool newBlocker = blocked && find(L"cleanupBlocker").Visibility() != Visibility::Visible;
        show(L"prompt", prompt);
        show(L"pages", !prompt);
        show(L"navigation", !prompt);
        show(L"pcOptions", step == L"clear_pc");
        show(L"sfOptions", step == L"cleanup");
        show(L"confirm", !checking);
        show(L"verifying", checking);
        text(L"promptTitle", checking ? L"检查头显清理状态" : L"确认清理范围");
        label(L"confirm", step == L"clear_pc" ? L"检查并清理 PC" : L"确认清理");
        find<ScrollViewer>(L"mainView").IsEnabled(!blocked);
        show(L"cleanupBlocker", blocked);
        text(L"blockReason", blocked ? confirm : L"");
        if (newBlocker) find<Button>(L"dismiss").Focus(FocusState::Programmatic);
        text(L"warning", confirm);
        text(L"pcPuck", state.GetNamedString(L"sc"));
        bool canAudit = state.GetNamedBoolean(L"canAudit");
        components(true, state.GetNamedArray(L"pcItems"), !state.GetNamedBoolean(L"pcBusy"));
        components(false, state.GetNamedArray(L"sfItems"), canAudit);
        auto checked = state.GetNamedString(L"sfChecked");
        text(L"sfChecked", checked.empty() ? hstring(L"只读检测不会安装组件或启动桥接。") : L"最近检查  " + checked);
        find<Button>(L"sf_check").IsEnabled(canAudit);
        text(L"pcResult", state.GetNamedString(L"pcResult"));
        auto info = state.GetNamedString(L"keyInfo");
        for (auto name : {L"keyInfo", L"pcKeyInfo"}) { text(name, info); show(name, !info.empty()); }
        text(L"keyResult", state.GetNamedString(L"pcResult"));
        show(L"keyResult", resultAction == L"save_identity");
        text(L"linkResult", state.GetNamedString(L"pcResult"));
        show(L"linkResult", resultAction == L"create_link");
        find<Button>(L"pc_check").IsEnabled(!state.GetNamedBoolean(L"pcBusy"));
        find<Button>(L"testKey").IsEnabled(!state.GetNamedBoolean(L"pcBusy"));
        show(L"install_ssh", state.GetNamedBoolean(L"sshMissing"));
        for (auto name : {L"pc_configure", L"install_ssh", L"clear_pc", L"cleanup", L"save_identity", L"browseKey"})
            find<Button>(name).IsEnabled(state.GetNamedBoolean(L"maintenance"));
        auto paths = state.GetNamedArray(L"identities");
        auto serialized = paths.Stringify();
        bool resetForm = !initialized || revision != state.GetNamedNumber(L"revision");
        if (resetForm || serialized != previousKeys) {
            auto selection = resetForm ? state.GetNamedString(L"identity") : chosenKey();
            previousKeys = serialized;
            auto box = find<ComboBox>(L"identity");
            box.Items().Clear();
            box.Items().Append(box_value(L"自动"));
            for (auto value : paths) box.Items().Append(box_value(value.GetString()));
            selectKey(selection);
        }
        if (!initialized || revision != state.GetNamedNumber(L"revision")) {
            revision = state.GetNamedNumber(L"revision");
            for (auto field : {L"profile", L"address", L"user", L"target"})
                find<TextBox>(field).Text(state.GetNamedString(field));
            for (int i=0; i<3; ++i)
                if (state.GetNamedString(L"method") == methods[i]) find<ComboBox>(L"method").SelectedIndex(i);
            initialized = true;
        }
        for (int i=0; i<3; ++i)
            if (state.GetNamedString(L"mode") == modes[i]) find<ComboBox>(L"mode").SelectedIndex(i);
        find<ComboBox>(L"device").SelectedIndex(state.GetNamedBoolean(L"native") ? 1 : 0);
        find<ComboBox>(L"device").IsEnabled(state.GetNamedBoolean(L"picker"));
        for (auto name : {L"sc",L"sf",L"route",L"settings",L"light",L"smooth",L"feedback",L"setup"})
            text(name, state.GetNamedString(name));
        show(L"feedback", !state.GetNamedString(L"feedback").empty());
        for (auto name : {L"connect",L"route_pc",L"route_frame",L"tracking",L"brightness_up",
                          L"brightness_down",L"smoothing_up",L"smoothing_down"})
            find<Button>(name).IsEnabled(state.GetNamedBoolean(name));
        for (auto name : {L"acquire", L"recenter"}) find<Button>(name).IsEnabled(state.GetNamedBoolean(L"align"));
        label(L"tracking", state.GetNamedBoolean(L"enabled") ? L"关闭追踪" : L"开启追踪");
        bool focusPassword = phase != L"password";
        phase = state.GetNamedString(L"phase");
        bool offline = phase == L"offline", password = phase == L"password";
        show(L"keyLocked", !offline);
        bool access = phase == L"access", install = phase == L"install", ready = phase == L"ready";
        for (auto name : {L"profile",L"address",L"target",L"user",L"method",L"identity"})
            find<Control>(name).IsEnabled(offline && !state.GetNamedBoolean(L"pcBusy"));
        label(L"connect", offline ? L"连接头显" : phase == L"login" ? L"取消连接" : L"断开头显");
        find<Shapes::Ellipse>(L"dot").Fill(Media::SolidColorBrush(ready ? Windows::UI::Color{255,99,225,194}
            : offline ? Windows::UI::Color{255,136,153,172} : Windows::UI::Color{255,244,187,104}));
        if (state.GetNamedBoolean(L"showSetup")) page(true);
        show(L"progress", state.GetNamedBoolean(L"busy"));
        show(L"password", password);
        if (!password) find<PasswordBox>(L"password").Password(L"");
        else if (focusPassword) find<PasswordBox>(L"password").Focus(FocusState::Programmatic);
        show(L"configure", install || access || password);
        label(L"configure", password ? L"授权并继续" : install ? L"安装并配置" : L"配置设备权限");
        show(L"check", ready || access || install || phase == L"blocked");
        label(L"check", ready ? L"重连并检查" : L"重新检查");
        show(L"skip", password || access);
        label(L"skip", password ? L"取消授权" : L"暂时跳过");
        auto log = state.GetNamedString(L"log");
        if (find<TextBlock>(L"log").Text() != log) {
            text(L"log", log);
            auto viewer = find<ScrollViewer>(L"records");
            viewer.UpdateLayout();
            viewer.ChangeView(nullptr, box_value(viewer.ScrollableHeight()).as<Windows::Foundation::IReference<double>>(), nullptr, true);
        }
        updating = false;
    }
};
