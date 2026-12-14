// Windows-only smoke test of the built form, hosted in a disposable process.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Automation;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class VerifyDesktop
{
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static readonly string Root = Directory.GetCurrentDirectory();
    static Form window;
    static CoreWebView2 core;
    static Process browser;
    static string temp;
    static int result = 1;
    static bool restart;

    [DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr context);

    [STAThread]
    static int Main(string[] args)
    {
        temp = Path.GetDirectoryName(Environment.GetEnvironmentVariable("HEADLAB_DB"));
        if (!File.Exists(Path.Combine(temp, "desktop-test.marker"))) return 2;
        restart = args[0] == "restart";
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        Application.EnableVisualStyles();
        CoreWebView2Environment.SetLoaderDllFolderPath(Path.Combine(Root, "win-x64"));
        var assembly = Assembly.LoadFrom(Path.Combine(Root, "MAEST Head Lab.exe"));
        window = (Form)Activator.CreateInstance(assembly.GetType("HeadLab.Window"),
            BindingFlags.NonPublic | BindingFlags.Instance, null,
            new object[] { Root, Path.Combine(temp, "view-" + args[0]) }, null);
        window.StartPosition = FormStartPosition.Manual;
        window.WindowState = FormWindowState.Normal;
        window.Location = new System.Drawing.Point(-5000, 0);
        using (var display = System.Drawing.Graphics.FromHwnd(IntPtr.Zero)) {
            var scale = display.DpiX / 96.0;
            window.ClientSize = new System.Drawing.Size((int)(1366 * scale), (int)(768 * scale));
        }
        window.Shown += Test;
        using (window) Application.Run(window);
        // The test profile stays locked until this window's WebView2 exits.
        using (browser) {
            if (browser != null && !browser.WaitForExit(15000))
                throw new TimeoutException("WebView2 did not release the test profile");
        }
        return result;
    }

    static Task<string> Js(string code) { return core.ExecuteScriptAsync(code); }

    static async Task Wait(string condition, int seconds = 15)
    {
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed.TotalSeconds < seconds) {
            if (await Js("!!(" + condition + ")") == "true") return;
            await Task.Delay(100);
        }
        throw new Exception(condition + " / " + await Js(
            "JSON.stringify({url:location.href, text:document.body.innerText.slice(-420)})"));
    }

    static async Task Click(string action)
    {
        var target = "document.querySelector('[data-act=\"" + action + "\"]')";
        await Wait(target + " && !" + target + ".disabled");
        await core.CallDevToolsProtocolMethodAsync("Runtime.evaluate",
            Json.Serialize(new { expression = target + ".click()", userGesture = true }));
    }

    static async Task SelectFiles(string input, params string[] files)
    {
        var doc = Json.Deserialize<dynamic>(await core.CallDevToolsProtocolMethodAsync("DOM.getDocument", "{}"));
        int root = doc["root"]["nodeId"];
        var node = Json.Deserialize<dynamic>(await core.CallDevToolsProtocolMethodAsync("DOM.querySelector",
            Json.Serialize(new { nodeId = root, selector = "#" + input })));
        int id = node["nodeId"];
        await core.CallDevToolsProtocolMethodAsync("DOM.setFileInputFiles", Json.Serialize(new { nodeId = id, files }));
    }

    static async Task Capture(string name)
    {
        await Wait("document.fonts.status === 'loaded' && !document.querySelector('#loadingWave')");
        await Task.Delay(500);
        using (var file = File.Create(Path.Combine(temp, name + ".png")))
            await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, file);
        Console.WriteLine("Captured " + name + " " + await Js("[innerWidth,innerHeight,devicePixelRatio]"));
    }

    static async Task SaveAs(string name)
    {
        string output = Path.Combine(temp, name);
        int pid = Process.GetCurrentProcess().Id;
        IntPtr owner = window.Handle;
        await Task.Run(async () => {
            var host = AutomationElement.FromHandle(owner);
            for (int i = 0; i < 120; i++) {
                await Task.Delay(100);
                var filter = new AndCondition(
                    new PropertyCondition(AutomationElement.ProcessIdProperty, pid),
                    new PropertyCondition(AutomationElement.ClassNameProperty, "#32770"));
                var dialog = host.FindFirst(TreeScope.Children, filter) ??
                    AutomationElement.RootElement.FindFirst(TreeScope.Children, filter);
                if (dialog == null) continue;
                var edit = dialog.FindFirst(TreeScope.Descendants, new AndCondition(
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit),
                    new PropertyCondition(AutomationElement.AutomationIdProperty, "1001")));
                var ok = dialog.FindFirst(TreeScope.Descendants, new AndCondition(
                    new PropertyCondition(AutomationElement.ClassNameProperty, "Button"),
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button),
                    new PropertyCondition(AutomationElement.AutomationIdProperty, "1")));
                if (edit == null || ok == null) continue;
                var value = (ValuePattern)edit.GetCurrentPattern(ValuePattern.Pattern);
                value.SetValue(output);
                await Task.Delay(200);
                if (value.Current.Value != output || File.Exists(output))
                    throw new Exception("Unexpected save destination");
                ((InvokePattern)ok.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
                break;
            }
        });
        for (int i = 0; i < 100 && !File.Exists(output); i++) await Task.Delay(100);
        if (!File.Exists(output)) throw new Exception("Save As failed " + name);
        Console.WriteLine("Saved " + name);
    }

    static async void Test(object sender, EventArgs args)
    {
        try {
            var view = (WebView2)window.Controls[0];
            for (int i = 0; i < 200 && view.CoreWebView2 == null; i++) await Task.Delay(100);
            core = view.CoreWebView2;
            browser = Process.GetProcessById((int)core.BrowserProcessId);
            core.DownloadStarting += (s, e) => Console.WriteLine("Download " + Path.GetExtension(e.ResultFilePath));
            core.PermissionRequested += (s, e) => Console.WriteLine("Permission " + e.PermissionKind);
            await Wait("typeof loaded !== 'undefined' && loaded", 35);
            Console.WriteLine("WebView2 " + core.Environment.BrowserVersionString);
            if (!core.Profile.IsInPrivateModeEnabled) throw new Exception("Expected private profile");
            if (!restart) {
                await Capture("empty");
                await Click("help");
                await Wait("document.querySelector('#helpDialog[open] [role=tab][aria-selected=true]')");
                await Capture("help");
                await Js("document.querySelector('#helpDialog [role=tab]:last-child').click()");
                await Wait("document.querySelector('#helpDialog [role=tabpanel]:not([hidden])').innerText.includes('GET-MODEL.cmd')");
                await Click("closeHelp");
                await Wait("!document.querySelector('#helpDialog').open");
                Console.WriteLine("PASS desktop help and topic navigation");
                await Click("addgenre");
                await Js("document.querySelector('#newgenre').value='Звук'");
                await Click("confirmgenre");
                await Wait("!dirty && !saveTask && kinds.length === 1");
                Console.WriteLine("Saved genre");
                await Click("unmarked");
                await Wait("page === 'annotate' && document.querySelector('.start [data-act=import]')");
                string track = Path.Combine(temp, "Artist - Pulse.wav");
                await SelectFiles("files", track, track);
                await Wait("!importing && items.length === 1 && document.querySelector('#wave')");
                await Click("decide:0:yes");
                await Wait("!dirty && !saveTask");
                await Js("audio.muted=true; audio.currentTime=36; void audio.play()");
                await Wait("audio.currentTime>36.1");
                await Js("audio.pause()");
                Console.WriteLine("Imported, deduplicated, labelled and played after seek");
                await Click("tab:2");
                await Js("const memoEl=document.querySelector('#memo');memoEl.value='Сохранить при выходе';memoEl.dispatchEvent(new Event('input',{bubbles:true}))");
            } else {
                await Wait("items[0]?.note === 'Сохранить при выходе' && items[0].marks[0] === 'yes'");
                foreach (var page in new[] {"annotate","genres","train","analyze","export"}) {
                    await Click(page);
                    if (page == "train") await Wait("readiness && !readiness.ready");
                    await Capture(page);
                }
                await SelectFiles("headUpload", Path.Combine(temp, "head.zip"));
                await Wait("run?.imported", 60);
                await Js("document.querySelector('a[href$=\"head.zip\"]').click()");
                await SaveAs("roundtrip.zip");
                await Click("analyze");
                await Wait("document.querySelector('#runPick option[value=\"\"]')");
                if (await Js("installed()") == "true") {
                    await Click("infer");
                    await Wait("result?.original.length === 519 && result.custom.length === 2", 180);
                    Console.WriteLine("519 original and 2 fixture outputs");
                }
                await Click("backup");
                await SaveAs("backup.json");
                await Wait("document.querySelector('#failure').hidden");
            }
            result = 0;
            window.Close();
        } catch (Exception error) {
            Console.Error.WriteLine(error);
            result = 1;
            // Return to Main so the failed test also waits for its WebView2.
            Application.ExitThread();
        }
    }
}
