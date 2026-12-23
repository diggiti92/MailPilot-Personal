// SPDX-License-Identifier: AGPL-3.0-only
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("MailPilot Personal")]
[assembly: AssemblyProduct("MailPilot Personal")]

class Launcher {
    [STAThread]
    static int Main(string[] args) {
        try {
            var root = AppDomain.CurrentDomain.BaseDirectory;
            string command = "-B bootstrap.py";
            if (args.Length == 1 && (args[0] == "--registry" || args[0] == "--check-qt"))
                command += " " + args[0];
            var info = new ProcessStartInfo(Path.Combine(root, "runtime", "pythonw.exe"), command);
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            using (var app = Process.Start(info)) {
                app.WaitForExit();
                return app.ExitCode;
            }
        } catch (Exception error) {
            MessageBox.Show(error.Message, "MailPilot Personal", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
