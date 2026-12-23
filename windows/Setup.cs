using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("MailPilot Personal Setup")]
[assembly: AssemblyProduct("MailPilot Personal")]
[assembly: AssemblyVersion("0.9.1.0")]
[assembly: AssemblyFileVersion("0.9.1.0")]

class Setup {
    private static readonly string Version = Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private const string RunValue = "MailPilotPersonal";

    private sealed class PackageFile {
        internal string Hash;
        internal long Length;
    }

    private static Dictionary<string, PackageFile> ReadManifest() {
        var files = new Dictionary<string, PackageFile>(StringComparer.OrdinalIgnoreCase);
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.sha256"))
        using (var reader = new StreamReader(stream, new UTF8Encoding(false, true))) {
            string line;
            while ((line = reader.ReadLine()) != null) {
                string[] row = line.Split('\t');
                long length;
                if (row.Length != 3 || row[0].Length != 64 ||
                    !long.TryParse(row[1], NumberStyles.None, CultureInfo.InvariantCulture, out length))
                    throw new InvalidDataException("Повреждён манифест установки.");
                ValidateRelativePath(row[2]);
                files.Add(row[2], new PackageFile { Hash = row[0], Length = length });
            }
        }
        if (!files.ContainsKey("MailPilot.exe") || !files.ContainsKey("current.json"))
            throw new InvalidDataException("В установщике отсутствуют файлы запуска.");
        return files;
    }

    private static void ValidateRelativePath(string name) {
        if (name.IndexOfAny(new[] { '\\', ':', '\0' }) >= 0)
            throw new InvalidDataException("Недопустимый путь установки.");
        foreach (string item in name.Split('/'))
            if (item.Length == 0 || item == "." || item == ".." || item.EndsWith(".") || item.EndsWith(" "))
                throw new InvalidDataException("Недопустимый путь установки.");
    }

    private static string FilePath(string root, string relative) {
        string path = Path.GetFullPath(Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar)));
        if (!path.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Файл выходит за пределы папки установки.");
        return path;
    }

    private static void CheckFile(Stream input, PackageFile expected, string name, Stream output) {
        using (var hash = SHA256.Create()) {
            byte[] buffer = new byte[1024 * 1024];
            long length = 0;
            int read;
            while ((read = input.Read(buffer, 0, buffer.Length)) != 0) {
                length += read;
                if (length > expected.Length)
                    throw new InvalidDataException("Размер файла не совпадает: " + name);
                hash.TransformBlock(buffer, 0, read, buffer, 0);
                if (output != null) output.Write(buffer, 0, read);
            }
            hash.TransformFinalBlock(buffer, 0, 0);
            string actual = BitConverter.ToString(hash.Hash).Replace("-", "").ToLowerInvariant();
            if (length != expected.Length || actual != expected.Hash)
                throw new InvalidDataException("Контрольная сумма не совпадает: " + name);
        }
    }

    private static void VerifyPackage(Dictionary<string, PackageFile> manifest, string destination) {
        var pending = new HashSet<string>(manifest.Keys, StringComparer.OrdinalIgnoreCase);
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Read)) {
            foreach (ZipArchiveEntry file in zip.Entries) {
                PackageFile expected;
                if (!pending.Remove(file.FullName) || !manifest.TryGetValue(file.FullName, out expected) || file.Length != expected.Length)
                    throw new InvalidDataException("Неожиданный файл в установщике: " + file.FullName);
                using (var input = file.Open()) {
                    if (destination == null) CheckFile(input, expected, file.FullName, null);
                    else {
                        string path = FilePath(destination, file.FullName);
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                            CheckFile(input, expected, file.FullName, output);
                    }
                }
            }
        }
        if (pending.Count != 0) throw new InvalidDataException("В установщике не хватает файлов.");
    }

    private static string Install(string local) {
        var manifest = ReadManifest();
        string parent = Path.GetFullPath(Path.Combine(local, "Programs"));
        string destination = Path.Combine(parent, "MailPilot-Personal-" + Version);
        if (Directory.Exists(destination)) {
            try {
                foreach (var item in manifest)
                    using (var stream = File.OpenRead(FilePath(destination, item.Key)))
                        CheckFile(stream, item.Value, item.Key, null);
            } catch (IOException error) {
                throw new IOException("В папке этой версии уже есть другая установка. Используйте существующий MailPilot. Папка: " +
                    destination + Environment.NewLine + error.Message, error);
            }
            return destination;
        }

        Directory.CreateDirectory(parent);
        long required = 16L * 1024 * 1024;
        foreach (PackageFile file in manifest.Values) required += file.Length;
        if (new DriveInfo(Path.GetPathRoot(parent)).AvailableFreeSpace < required)
            throw new IOException("Недостаточно свободного места для установки MailPilot.");

        string stage = FilePath(parent, ".mp-" + Guid.NewGuid().ToString("N").Substring(0, 16));
        try {
            Directory.CreateDirectory(stage);
            VerifyPackage(manifest, stage);
            Directory.Move(stage, destination);
            return destination;
        } finally {
            if (Directory.Exists(stage) && !(File.GetAttributes(stage).HasFlag(FileAttributes.ReparsePoint)))
                Directory.Delete(stage, true);
        }
    }

    private static bool CreateShortcut(string app) {
        object shell = null;
        object shortcut = null;
        try {
            var shellType = Type.GetTypeFromProgID("WScript.Shell", true);
            shell = Activator.CreateInstance(shellType);
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string path = Path.Combine(desktop, "MailPilot Personal.lnk");
            shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
            Type shortcutType = shortcut.GetType();
            shortcutType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { Path.Combine(app, "MailPilot.exe") });
            shortcutType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { app });
            shortcutType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            return true;
        } catch (Exception) {
            return false;
        } finally {
            if (shortcut != null) Marshal.FinalReleaseComObject(shortcut);
            if (shell != null) Marshal.FinalReleaseComObject(shell);
        }
    }

    private static bool IsManagedLauncher(string command, string local) {
        if (string.IsNullOrWhiteSpace(command)) return false;
        string launcher = command.Trim();
        if (launcher.Length > 2 && launcher[0] == '"' && launcher[launcher.Length - 1] == '"')
            launcher = launcher.Substring(1, launcher.Length - 2);
        string prefix = Path.Combine(local, "Programs", "MailPilot-Personal-");
        const string suffix = @"\MailPilot.exe";
        if (launcher.Length <= prefix.Length + suffix.Length ||
            !launcher.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) ||
            !launcher.EndsWith(suffix, StringComparison.OrdinalIgnoreCase))
            return false;
        string version = launcher.Substring(prefix.Length, launcher.Length - prefix.Length - suffix.Length);
        return Regex.IsMatch(version, @"\A[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9]+)?\z");
    }

    private static string AutostartCommand(string current, string local, string app, bool enable) {
        return enable || IsManagedLauncher(current, local) ? "\"" + Path.Combine(app, "MailPilot.exe") + "\"" : null;
    }

    private static string InstallForUser(string local, bool enableAutostart) {
        string app = Install(local);
        string current;
        using (var key = Registry.CurrentUser.OpenSubKey(RunKey)) {
            current = key == null ? null : key.GetValue(RunValue, null, RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
        }
        string command = AutostartCommand(current, local, app, enableAutostart);
        if (command != null && command != current)
            using (var key = Registry.CurrentUser.CreateSubKey(RunKey))
                key.SetValue(RunValue, command, RegistryValueKind.String);
        return app;
    }

    [STAThread]
    static int Main(string[] args) {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (args.Length != 0) {
            try {
                if (args.Length == 1 && args[0] == "--verify-only") VerifyPackage(ReadManifest(), null);
                else if (args[0] == "--install" &&
                    (args.Length == 1 || (args.Length == 2 && args[1] == "--enable-autostart"))) {
                    string app = InstallForUser(local, args.Length == 2);
                    Console.WriteLine(app);
                    if (!CreateShortcut(app)) Console.Error.WriteLine("MailPilot Personal установлен. Не удалось создать ярлык на рабочем столе.");
                }
                else if (args.Length == 2 && args[0] == "--test-install") Console.WriteLine(Install(Path.GetFullPath(args[1])));
                else throw new ArgumentException("Используйте --install [--enable-autostart], --verify-only или --test-install <папка>.");
                return 0;
            } catch (Exception error) {
                Console.Error.WriteLine(error.Message);
                return 1;
            }
        }

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        int code = 1;
        bool finished = false;
        using (var form = new Form { Text = "Установка MailPilot Personal " + Version, Width = 540, Height = 180,
            StartPosition = FormStartPosition.CenterScreen, FormBorderStyle = FormBorderStyle.FixedDialog,
            MaximizeBox = false, MinimizeBox = false }) {
            form.Controls.Add(new Label { Left = 20, Top = 20, Width = 485, Height = 50,
                Text = "Устанавливаю MailPilot Personal и проверяю файлы…" });
            form.Controls.Add(new ProgressBar { Left = 20, Top = 80, Width = 485, Style = ProgressBarStyle.Marquee });
            form.FormClosing += (s, e) => { if (!finished) e.Cancel = true; };
            form.Shown += async (s, e) => {
                try {
                    string app = await Task.Run(() => InstallForUser(local, false));
                    string shortcut = CreateShortcut(app) ? "Ярлык MailPilot Personal находится на рабочем столе." : "Запустите MailPilot.exe из папки программы.";
                    MessageBox.Show(form, "MailPilot Personal установлен. " + shortcut + "\n\n" + app +
                        "\n\nОткройте MailPilot Personal, подключите почту и выберите дату первой загрузки.",
                        "MailPilot Personal", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    code = 0;
                } catch (Exception error) {
                    MessageBox.Show(form, "Установка не завершена.\n" + error.Message,
                        "MailPilot Personal", MessageBoxButtons.OK, MessageBoxIcon.Error);
                } finally {
                    finished = true;
                    form.Close();
                }
            };
            Application.Run(form);
        }
        return code;
    }
}
