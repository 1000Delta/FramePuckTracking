#pragma once

#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Data.Json.h>
#include <winrt/Windows.UI.Xaml.h>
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
    hstring phase, last;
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
    }
    const wchar_t* choices[8] = {L"pc_links", L"pc_cache", L"pc_prefs", L"pc_key",
                                 L"sf_bridge", L"sf_acl", L"sf_app", L"sf_pair"};
    bool choosingPC = false;

    bool selected(const wchar_t* name) {
        auto box = find<CheckBox>(name);
        auto value = box.IsChecked();
        return box.IsEnabled() && value && value.Value();
    }

    void enqueue(hstring const& name) {
        JsonObject request;
        if (name == L"clear_pc" || name == L"cleanup") {
            choosingPC = name == L"clear_pc";
            show(L"pcOptions", choosingPC);
            show(L"sfOptions", !choosingPC);
            find<CheckBox>(L"sf_pair").IsEnabled(find<ComboBox>(L"method").SelectedIndex() == 0);
            for (int i=0; i<8; ++i) find<CheckBox>(choices[i]).IsChecked(i == 0 || i == 1 || i == 4);
            find<Button>(L"confirm").IsEnabled(true);
        }
        if (name == L"confirm") {
            for (int i=0; i<8; ++i)
                if ((i < 4) == choosingPC && selected(choices[i]))
                    request.SetNamedValue(choices[i], JsonValue::CreateBooleanValue(true));
        }
        if ((name == L"connect" || name == L"pc_configure" || name == L"cleanup" || name == L"clear_pc")
            && phase == L"offline") {
            auto index = find<ComboBox>(L"method").SelectedIndex();
            if (index < 0) return;
            request.SetNamedValue(L"method", JsonValue::CreateStringValue(methods[index]));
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
        for (auto name : {L"connect", L"configure", L"skip", L"check", L"route_pc", L"route_frame",
                          L"tracking", L"acquire", L"recenter", L"brightness_down", L"brightness_up",
                          L"steam", L"pc_configure", L"pc_check", L"install_ssh", L"clear_pc",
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
        find<ComboBox>(L"method").SelectionChanged([this](auto&&,auto&&){ methodFields(); });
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
        text(L"pcStatus", state.GetNamedString(L"pcStatus"));
        text(L"pcResult", state.GetNamedString(L"pcResult"));
        find<Button>(L"pc_check").IsEnabled(!state.GetNamedBoolean(L"pcBusy"));
        show(L"install_ssh", state.GetNamedBoolean(L"sshMissing"));
        for (auto name : {L"pc_configure", L"install_ssh", L"clear_pc", L"cleanup"})
            find<Button>(name).IsEnabled(state.GetNamedBoolean(L"maintenance"));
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
        bool access = phase == L"access", install = phase == L"install", ready = phase == L"ready";
        for (auto name : {L"profile",L"address",L"target",L"user",L"method"}) find<Control>(name).IsEnabled(offline);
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
