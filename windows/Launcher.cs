// SPDX-License-Identifier: AGPL-3.0-only
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("MailPilot")]
[assembly: AssemblyProduct("MailPilot")]

class Launcher {
    [STAThread]
    static int Main(string[] args) {
        try {
            var root = AppDomain.CurrentDomain.BaseDirectory;
            string command = "-B bootstrap.py";
            bool work = Array.IndexOf(args, "--work") >= 0;
            bool registry = Array.IndexOf(args, "--registry") >= 0;
            bool test = Array.IndexOf(args, "--check-qt") >= 0;
            if ((test && args.Length != 1) || args.Length != (work ? 1 : 0) + (registry ? 1 : 0) + (test ? 1 : 0))
                throw new ArgumentException("Неверные параметры запуска MailPilot.");
            if (work) {
                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                string profile = Path.Combine(local, "MailPilot", "Profiles", "Work", "v1", "profile.json");
                if (!File.Exists(profile) || File.GetAttributes(profile).HasFlag(FileAttributes.ReparsePoint))
                    throw new InvalidOperationException("Рабочий профиль недоступен. Запуск отменён.");
                command += " --work";
            }
            if (registry) command += " --registry";
            if (test) command += " --check-qt";
            var info = new ProcessStartInfo(Path.Combine(root, "runtime", "pythonw.exe"), command);
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            using (var app = Process.Start(info)) {
                app.WaitForExit();
                return app.ExitCode;
            }
        } catch (Exception error) {
            MessageBox.Show(error.Message, "MailPilot", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
