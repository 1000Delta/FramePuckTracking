using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;

// OpenSSH invokes this window only after negotiating with the specified host.
internal static class FrameAskPass
{
    [STAThread]
    private static int Main(string[] args)
    {
        string lifetime = Environment.GetEnvironmentVariable("FRAME_PUCK_AUTH_LIFETIME");
        string target = Environment.GetEnvironmentVariable("FRAME_PUCK_AUTH_TARGET");
        if (args.Length == 0 || !Directory.Exists(lifetime) || String.IsNullOrEmpty(target))
            return 1;
        string prompt = String.Join(" ", args);
        bool fingerprint = prompt.IndexOf("fingerprint", StringComparison.OrdinalIgnoreCase) >= 0;
        bool sudo = prompt == "Frame UHID sudo password:";
        if (!fingerprint && !prompt.TrimEnd().EndsWith("password:", StringComparison.OrdinalIgnoreCase))
            return 1;
        Application.EnableVisualStyles();
        using (var dialog = new Form())
        using (var timer = new Timer())
        {
            dialog.Text = sudo ? "Steam Frame · 原生手柄授权" :
                fingerprint ? "Steam Frame · 确认主机指纹" : "Steam Frame · 密码连接";
            dialog.AutoScaleMode = AutoScaleMode.Dpi;
            dialog.Font = new Font("Microsoft YaHei UI", 10);
            dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
            dialog.StartPosition = FormStartPosition.CenterScreen;
            dialog.MinimizeBox = dialog.MaximizeBox = false;
            dialog.TopMost = true;
            var layout = new FlowLayoutPanel { Padding = new Padding(16), AutoSize = true,
                FlowDirection = FlowDirection.TopDown, WrapContents = false, Dock = DockStyle.Fill };
            dialog.Controls.Add(layout);
            layout.Controls.Add(new Label { Text = target, AutoSize = true });
            layout.Controls.Add(new Label { MaximumSize = new Size(500, 0), AutoSize = true,
                Text = fingerprint ? "请核对头显的 SSH 主机指纹，然后选择信任。\n" + prompt
                                   : sudo ? "输入头显用户的 sudo 密码，允许本次连接打开 /dev/uhid。"
                                          : "输入在头显开发者设置中为此用户设置的密码。" });
            var password = new TextBox { Width = 335, UseSystemPasswordChar = true };
            if (!fingerprint) layout.Controls.Add(password);
            var buttons = new FlowLayoutPanel { AutoSize = true };
            var ok = new Button { Text = fingerprint ? "信任并继续" : "连接", AutoSize = true, DialogResult = DialogResult.OK };
            var cancel = new Button { Text = "取消", AutoSize = true, DialogResult = DialogResult.Cancel };
            buttons.Controls.Add(ok);
            buttons.Controls.Add(cancel);
            layout.Controls.Add(buttons);
            dialog.AcceptButton = ok;
            dialog.CancelButton = cancel;
            dialog.AutoSize = true;
            dialog.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            dialog.Shown += delegate { if (fingerprint) cancel.Focus(); else password.Focus(); };
            timer.Interval = 250;
            timer.Tick += delegate { if (!Directory.Exists(lifetime)) dialog.DialogResult = DialogResult.Cancel; };
            timer.Start();
            if (dialog.ShowDialog() != DialogResult.OK || !Directory.Exists(lifetime))
                return 1;
            using (var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)))
            {
                output.NewLine = "\n";
                output.WriteLine(fingerprint ? "yes" : password.Text);
            }
            password.Clear();
            return 0;
        }
    }
}
