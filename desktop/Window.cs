using System;
using System.Drawing;
using System.IO;
using System.Net;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace HeadLab
{
    sealed class Window : Form
    {
        const string Origin = "https://headlab.invalid/";
        internal readonly WebView2 View = new WebView2();
        readonly Worker worker;
        bool checking, closing, ready;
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
                core.NavigationCompleted += (s, e) => { if (e.IsSuccess) ready = true; };
                core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += Resource;
                core.WebMessageReceived += Transfer;
                core.DownloadStarting += (s, e) => e.Cancel = true;
                using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("files.js")))
                    await core.AddScriptToExecuteOnDocumentCreatedAsync(reader.ReadToEnd());
                if (!closing) core.Navigate(Origin);
            } catch (Exception error) {
                if (closing) return;
                MessageBox.Show(this, "Не удалось открыть интерфейс. Проверьте WebView2 Runtime.\n" +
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
            public string url { get; set; }
            public string name { get; set; }
            public string text { get; set; }
        }

        async void Transfer(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (closing || e.Source != Origin) return;
            var message = Worker.Json().Deserialize<Attachment>(e.WebMessageAsJson);
            if (message.url != "/api/audio" && message.url != "/api/heads") {
                BeginInvoke((Action)(() => Save(message)));
                return;
            }
            Reply reply;
            try {
                var file = e.AdditionalObjects.Count == 1 ? e.AdditionalObjects[0] as CoreWebView2File : null;
                if (file == null || String.IsNullOrEmpty(file.Path))
                    throw new IOException("Выберите локальный файл.");
                reply = await worker.Send(message.url, message.url == "/api/audio" ? "PUT" : "POST", file: file.Path);
            } catch (Exception error) {
                reply = new Reply { status = 422, body = Problem(error) };
            }
            if (!closing) View.CoreWebView2.PostWebMessageAsJson(Worker.Json().Serialize(
                new { message.id, reply.status, reply.body }));
        }

        async void Save(Attachment message)
        {
            if (closing || downloads > 0) return;
            downloads++;
            try {
                byte[] bytes;
                string name = message.name;
                if (name == "MAEST-annotations.json" || name == "MAEST-scores.json") {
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
                MessageBox.Show(this, "Не удалось сохранить файл.\n" + error.Message, Text);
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
                if (downloads > 0 || await core.ExecuteScriptAsync(
                    "typeof loaded !== 'undefined' && loaded && (importing || analyzing || job.status === 'running')") == "true") {
                    MessageBox.Show(this, "Дождитесь завершения текущей операции.", Text);
                    return;
                }
                View.Enabled = false;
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
            return MessageBox.Show(this, "Не удалось подтвердить сохранение разметки. Закрыть без сохранения?",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }
    }
}
