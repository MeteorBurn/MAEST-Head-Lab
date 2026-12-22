using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace HeadLab
{
    sealed class Window : Form
    {
        const string Origin = "https://headlab.invalid/";

        // The system language counts only until the page reports the project language.
        static bool english = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName != "ru";

        internal static string Say(string russian, string translated)
        {
            return english ? translated : russian;
        }

        [DllImport("dwmapi.dll")]
        static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            // Windows without an attribute returns an error code and keeps its own title bar.
            int dark = 1, caption = 0x181614; // #141618, the menu background, as 0x00BBGGRR.
            DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int));    // Immersive dark mode.
            DwmSetWindowAttribute(Handle, 35, ref caption, sizeof(int)); // Caption color, Windows 11.
        }

        internal readonly WebView2 View = new WebView2();
        readonly Worker worker;
        bool checking, closing, ready, selecting;
        string[] selected;
        CancellationTokenSource scan;
        int selection;
        int downloads;

        internal Window(string root, string profile)
        {
            Text = "MAEST Head Lab";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            BackColor = Color.FromArgb(11, 11, 12);
            StartPosition = FormStartPosition.CenterScreen;
            var area = Screen.PrimaryScreen.WorkingArea;
            using (var display = Graphics.FromHwnd(IntPtr.Zero)) {
                var scale = display.DpiX / 96.0;
                ClientSize = new Size((int)(Math.Min(1480, area.Width / scale - 64) * scale),
                                      (int)(Math.Min(940, area.Height / scale - 100) * scale));
                MinimumSize = new Size((int)(365 * scale), (int)(440 * scale));
                if (area.Width / scale < 1550 || area.Height / scale < 960)
                    WindowState = FormWindowState.Maximized;
            }
            worker = new Worker(root);
            View.CreationProperties = new CoreWebView2CreationProperties {
                UserDataFolder = profile, IsInPrivateModeEnabled = true
            };
            View.DefaultBackgroundColor = BackColor;
            View.Dock = DockStyle.Fill;
            Controls.Add(View);
            Shown += Initialize;
            FormClosing += BeforeClose;
            FormClosed += (s, e) => { View.Dispose(); worker.Dispose(); };
        }

        async void Initialize(object sender, EventArgs args)
        {
            try {
                await View.EnsureCoreWebView2Async(null);
                if (closing) return;
                var core = View.CoreWebView2;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.AreBrowserAcceleratorKeysEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.IsZoomControlEnabled = false;
                core.Settings.IsSwipeNavigationEnabled = false;
                core.Settings.AreHostObjectsAllowed = false;
                core.Settings.IsPasswordAutosaveEnabled = false;
                core.Settings.IsGeneralAutofillEnabled = false;
                core.NewWindowRequested += (s, e) => e.Handled = true;
                core.NavigationStarting += (s, e) => e.Cancel = e.Uri != Origin;
                core.NavigationCompleted += async (s, e) => {
                    if (!e.IsSuccess) return;
                    ready = true;
                    try {
                        english = await core.ExecuteScriptAsync("document.documentElement.lang") == "\"en\"";
                    } catch (Exception) { } // The window is closing.
                };
                core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += Resource;
                core.WebMessageReceived += Transfer;
                core.DownloadStarting += (s, e) => e.Cancel = true;
                using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("files.js")))
                    await core.AddScriptToExecuteOnDocumentCreatedAsync(reader.ReadToEnd());
                if (!closing) core.Navigate(Origin);
            } catch (Exception error) {
                if (closing) return;
                MessageBox.Show(this, Say("Не удалось открыть интерфейс. Проверьте WebView2 Runtime.",
                                          "Could not open the interface. Check the WebView2 Runtime.") + "\n" +
                                error.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
            }
        }

        static string Header(CoreWebView2WebResourceRequest request, string name)
        {
            return request.Headers.Contains(name) ? request.Headers.GetHeader(name) : null;
        }

        static string Problem(Exception error)
        {
            return Convert.ToBase64String(Encoding.UTF8.GetBytes(
                Worker.Json().Serialize(new { detail = error.Message })));
        }

        async void Resource(object sender, CoreWebView2WebResourceRequestedEventArgs e)
        {
            var request = e.Request;
            var environment = View.CoreWebView2.Environment;
            if (!request.Uri.StartsWith(Origin, StringComparison.Ordinal) || closing) {
                e.Response = environment.CreateWebResourceResponse(null, 403, "Forbidden", "");
                return;
            }
            using (var deferral = e.GetDeferral()) {
                try {
                    string text = null;
                    if (request.Content != null)
                        using (var reader = new StreamReader(request.Content, Encoding.UTF8))
                            text = reader.ReadToEnd();
                    var reply = await worker.Send(new Uri(request.Uri).PathAndQuery, request.Method,
                        text, Header(request, "If-Match"), Header(request, "Range"));
                    if (closing) return;
                    Stream content = reply.path == null
                        ? (Stream)new MemoryStream(Convert.FromBase64String(reply.body))
                        : new FileStream(reply.path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
                    e.Response = environment.CreateWebResourceResponse(content, reply.status,
                        ((HttpStatusCode)reply.status).ToString(), reply.headers);
                } catch (Exception error) {
                    if (closing) return;
                    e.Response = environment.CreateWebResourceResponse(
                        new MemoryStream(Convert.FromBase64String(Problem(error))), 500,
                        "Error", "Content-Type: application/json; charset=utf-8");
                    if (request.Uri == Origin)
                        BeginInvoke((Action)(() => { MessageBox.Show(this, error.Message, Text); Close(); }));
                }
            }
        }

        sealed class Attachment
        {
            public int id { get; set; }
            public string action { get; set; }
            public int selection { get; set; }
            public int offset { get; set; }
            public int count { get; set; }
            public string url { get; set; }
            public string name { get; set; }
            public string text { get; set; }
        }

        void Transfer(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (closing || e.Source != Origin) return;
            var message = Worker.Json().Deserialize<Attachment>(e.WebMessageAsJson);
            // Modal dialogs must start after WebView2 returns from this callback.
            BeginInvoke((Action)(() => {
                if (closing) return;
                if (message.action == null) Save(message);
                else if (message.action == "cancelScan") {
                    if (scan != null && message.selection == selection) scan.Cancel();
                }
                else if (message.action == "release") {
                    if (message.selection == selection) selected = null;
                } else HandleSelection(message);
            }));
        }

        void Respond(object response)
        {
            if (!closing) View.CoreWebView2.PostWebMessageAsJson(Worker.Json().Serialize(response));
        }

        async void HandleSelection(Attachment message)
        {
            if (selecting || (downloads > 0 && message.action != "link")) {
                Respond(new { message.id, cancelled = true });
                return;
            }
            selecting = true;
            Reply reply;
            try {
                if (message.action == "link") {
                    if (selected == null || message.selection != selection ||
                        message.count < 1 || message.count > 256 || message.offset < 0 ||
                        message.offset > selected.Length - message.count)
                        throw new IOException("Выберите треки заново.");
                    var files = new string[message.count];
                    Array.Copy(selected, message.offset, files, 0, files.Length);
                    reply = await worker.Send("/api/audio", "PUT", files: files);
                } else {
                    string[] paths;
                    if (message.action == "folder") {
                        string folder = LocalPicker.Folder(this);
                        paths = null;
                        if (folder != null) {
                            selection = message.id;
                            selected = null;
                            using (var source = new CancellationTokenSource()) {
                                scan = source;
                                Respond(new { message.id, scanning = true });
                                paths = await Task.Run(() => LocalPicker.Scan(folder, source.Token));
                            }
                        }
                    } else if (message.action == "import" || message.action == "attach") {
                        paths = LocalPicker.Files(this, message.action == "attach");
                    } else throw new IOException("Неизвестная операция.");
                    if (paths == null) {
                        Respond(new { message.id, cancelled = true });
                        return;
                    }
                    if (message.action != "attach") {
                        selected = paths;
                        selection = message.id;
                        Respond(new { message.id, count = paths.Length });
                        return;
                    }
                    reply = await worker.Send("/api/heads", "POST", file: paths[0]);
                }
            } catch (OperationCanceledException) {
                Respond(new { message.id, cancelled = true });
                return;
            } catch (Exception error) {
                reply = new Reply { status = 422, body = Problem(error) };
            } finally {
                scan = null;
                selecting = false;
            }
            Respond(new { message.id, reply.status, reply.body });
        }

        async void Save(Attachment message)
        {
            if (closing || downloads > 0) return;
            downloads++;
            try {
                byte[] bytes;
                string name = message.name;
                if (name == "MAEST-annotations.json" || name == "MAEST-scores.json" || name == "MAEST-changes.json") {
                    bytes = Encoding.UTF8.GetBytes(message.text);
                } else {
                    var match = Regex.Match(message.url ?? "",
                        @"^/api/export/([a-f0-9]{32})/([a-z.-]+)$");
                    if (!match.Success) return;
                    var reply = await worker.Send(message.url, "GET");
                    if (reply.status != 200) throw new IOException("Файл экспорта недоступен.");
                    bytes = reply.path == null ? Convert.FromBase64String(reply.body) : File.ReadAllBytes(reply.path);
                    name = match.Groups[2].Value;
                    if (name == "head.zip") name = "maest-" + match.Groups[1].Value.Substring(0, 8) + ".zip";
                }
                using (var dialog = new SaveFileDialog { FileName = name, RestoreDirectory = true }) {
                    if (dialog.ShowDialog(this) == DialogResult.OK)
                        File.WriteAllBytes(dialog.FileName, bytes);
                }
            } catch (Exception error) {
                MessageBox.Show(this, Say("Не удалось сохранить файл.", "Could not save the file.") +
                                "\n" + error.Message, Text);
            } finally { downloads--; }
        }

        async void BeforeClose(object sender, FormClosingEventArgs e)
        {
            if (closing || !ready) { closing = true; return; }
            e.Cancel = true;
            if (checking) return;
            checking = true;
            try {
                var core = View.CoreWebView2;
                View.Enabled = false;
                if (downloads > 0 || await core.ExecuteScriptAsync(
                    "typeof loaded !== 'undefined' && loaded && (startingTraining || job.status === 'running')") == "true") {
                    MessageBox.Show(this, Say("Дождитесь завершения текущей операции.",
                                              "Wait for the current operation to finish."), Text);
                    return;
                }
                await core.ExecuteScriptAsync("if (typeof stopWork === 'function') stopWork()");
                await core.ExecuteScriptAsync("if (typeof flush === 'function') void flush().catch(fail)");
                while (await core.ExecuteScriptAsync("!!saveTask") == "true") await Task.Delay(50);
                if (await core.ExecuteScriptAsync("dirty") == "true" && !Discard()) return;
            } catch {
                if (!Discard()) return;
            } finally {
                checking = false;
                View.Enabled = true;
            }
            closing = true;
            BeginInvoke((Action)Close);
        }

        bool Discard()
        {
            return MessageBox.Show(this, Say("Не удалось подтвердить сохранение разметки. Закрыть без сохранения?",
                                             "Could not confirm that your labels are saved. Close without saving?"),
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }
    }
}
