using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

namespace HeadLab
{
    static class Program
    {
        static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
        static readonly string Libraries = Path.Combine(Root, "win-x64");

        [DllImport("user32.dll")]
        static extern bool SetProcessDpiAwarenessContext(IntPtr context);

        [STAThread]
        static int Main()
        {
            AppDomain.CurrentDomain.AssemblyResolve += (s, e) => {
                var name = new AssemblyName(e.Name).Name;
                if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms")
                    return null;
                return Assembly.LoadFrom(Path.Combine(Libraries, name + ".dll"));
            };
            try {
                try { SetProcessDpiAwarenessContext(new IntPtr(-4)); }
                catch (EntryPointNotFoundException) { }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Run();
                return 0;
            } catch (Exception ex) {
                MessageBox.Show(Window.Say("Не удалось запустить MAEST Head Lab.", "Could not start MAEST Head Lab.") + "\n" + ex.GetBaseException().Message,
                                "MAEST Head Lab", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        static void Run()
        {
            var db = Environment.GetEnvironmentVariable("HEADLAB_DB") ?? @"data\lab.sqlite";
            var key = Encoding.UTF8.GetBytes(Path.GetFullPath(Path.Combine(Root, db)).ToUpperInvariant());
            string name;
            using (var sha = SHA256.Create())
                name = @"Local\MAEST-Head-Lab-" + BitConverter.ToString(sha.ComputeHash(key));
            bool first;
            using (var activate = new EventWaitHandle(false, EventResetMode.AutoReset, name, out first)) {
                if (!first) { activate.Set(); return; }
                CoreWebView2Environment.SetLoaderDllFolderPath(Libraries);
                var temp = Path.GetFullPath(Path.GetTempPath());
                var profile = Path.Combine(temp, "MAEST-WebView-" + Guid.NewGuid().ToString("N"));
                try {
                    using (var form = new Window(Root, profile)) {
                        var handle = form.Handle;
                        var listener = ThreadPool.RegisterWaitForSingleObject(activate, (state, timeout) => {
                            if (!form.IsDisposed && form.IsHandleCreated)
                                form.BeginInvoke((Action)(() => {
                                    if (form.WindowState == FormWindowState.Minimized)
                                        form.WindowState = FormWindowState.Normal;
                                    form.Activate();
                                }));
                        }, null, Timeout.Infinite, false);
                        try { Application.Run(form); }
                        finally { listener.Unregister(null); }
                    }
                } finally {
                    var folder = new DirectoryInfo(profile);
                    if (String.Equals(folder.Parent.FullName, temp.TrimEnd(Path.DirectorySeparatorChar),
                                      StringComparison.OrdinalIgnoreCase) &&
                        folder.Name.StartsWith("MAEST-WebView-", StringComparison.Ordinal)) {
                        for (int i = 0; i < 80 && Directory.Exists(profile); i++) {
                            try {
                                folder.Refresh();
                                if ((folder.Attributes & FileAttributes.ReparsePoint) != 0) break;
                                folder.Delete(true);
                            } catch (IOException) { Thread.Sleep(100); }
                              catch (UnauthorizedAccessException) { Thread.Sleep(100); }
                        }
                    }
                }
            }
        }
    }
}
