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
    static bool closeDuringAnalysis;

    [DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr context);

    [STAThread]
    static int Main(string[] args)
    {
        temp = Path.GetDirectoryName(Environment.GetEnvironmentVariable("HEADLAB_DB"));
        if (!File.Exists(Path.Combine(temp, "desktop-test.marker"))) return 2;
        restart = args[0] == "restart";
        closeDuringAnalysis = args[0] == "close-analysis";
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
            "JSON.stringify({url:location.href, text:document.body.innerText.slice(-420), importing:typeof importing !== 'undefined' && !!importing})"));
    }

    static async Task Click(string action)
    {
        var target = "document.querySelector('[data-act=\"" + action + "\"]')";
        await Wait(target + " && !" + target + ".disabled");
        await core.CallDevToolsProtocolMethodAsync("Runtime.evaluate",
            Json.Serialize(new { expression = target + ".click()", userGesture = true }));
    }

    static async Task Pick(string action, string title, string input)
    {
        await Click(action);
        await FileDialog(title, input);
        await Wait("!picking", 60);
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
        await FileDialog(null, output);
        for (int i = 0; i < 100 && !File.Exists(output); i++) await Task.Delay(100);
        if (!File.Exists(output)) throw new Exception("Save As failed " + name);
        Console.WriteLine("Saved " + name);
    }

    static async Task FileDialog(string title, string input)
    {
        int pid = Process.GetCurrentProcess().Id;
        IntPtr owner = window.Handle;
        await Task.Run(async () => {
            var host = AutomationElement.FromHandle(owner);
            // Save As opens only after the worker finishes building the export.
            var timer = Stopwatch.StartNew();
            while (timer.Elapsed.TotalSeconds < (title == null ? 60 : 30)) {
                await Task.Delay(100);
                var filter = new AndCondition(
                    new PropertyCondition(AutomationElement.ProcessIdProperty, pid),
                    new PropertyCondition(AutomationElement.ClassNameProperty, "#32770"));
                var dialog = host.FindFirst(TreeScope.Children, filter) ??
                    AutomationElement.RootElement.FindFirst(TreeScope.Children, filter);
                if (dialog == null || (title != null && dialog.Current.Name != title)) continue;
                if (title == "MAEST Head Lab") {
                    var buttons = dialog.FindAll(TreeScope.Children,
                        new PropertyCondition(AutomationElement.ClassNameProperty, "Button"));
                    if (buttons.Count != 1) continue;
                    ((InvokePattern)buttons[0].GetCurrentPattern(InvokePattern.Pattern)).Invoke();
                    return;
                }
                var ok = dialog.FindFirst(TreeScope.Descendants, new AndCondition(
                    new PropertyCondition(AutomationElement.ClassNameProperty, "Button"),
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button),
                    new PropertyCondition(AutomationElement.AutomationIdProperty, input == null ? "2" : "1")));
                if (ok == null) continue;
                if (input == null) {
                    ((InvokePattern)ok.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
                    Console.WriteLine("PASS native dialog cancel: " + title);
                    return;
                }
                // Windows uses different edit controls for folders, multiple files and Save As.
                var edit = dialog.FindFirst(TreeScope.Descendants, new AndCondition(
                    new PropertyCondition(AutomationElement.ClassNameProperty, "Edit"),
                    new OrCondition(
                        new PropertyCondition(AutomationElement.AutomationIdProperty, "1152"),
                        new PropertyCondition(AutomationElement.AutomationIdProperty, "1148"),
                        new PropertyCondition(AutomationElement.AutomationIdProperty, "1001"))));
                if (edit == null) continue;
                var value = (ValuePattern)edit.GetCurrentPattern(ValuePattern.Pattern);
                value.SetValue(input);
                await Task.Delay(200);
                if (value.Current.Value != input) continue;
                if (title == null && File.Exists(input))
                    throw new Exception("Unexpected save destination");
                if (title == "Добавить папку" && ok.Current.Name.Replace("&", "") != "Выбрать папку")
                    throw new Exception("Wrong folder confirmation label");
                Console.WriteLine("Native dialog: " + title + " / " + ok.Current.Name);
                ((InvokePattern)ok.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
                return;
            }
            throw new Exception("Native file dialog not found: " + (title ?? "Save As " + Path.GetFileName(input)));
        });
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
            if (await Js("document.querySelectorAll('input[type=file]').length") != "0")
                throw new Exception("Browser file inputs active in the desktop window");
            await Js("window.fileClicks=0;document.addEventListener('click',e=>{if(e.target.type==='file'){e.preventDefault();window.fileClicks++}},true)");
            Console.WriteLine("WebView2 " + core.Environment.BrowserVersionString);
            if (!core.Profile.IsInPrivateModeEnabled) throw new Exception("Expected private profile");
            if (closeDuringAnalysis) {
                await Wait("state()[0] === 259 && items[0].marks[0] === 'yes' && items.length <= numRows()");
                await Click("analyze");
                await Wait("document.querySelector('[data-act=infer]:not(:disabled)')");
                await Click("infer");
                await Wait("analyzing && document.querySelector('[data-act=stopAnalysis]')");
                Console.WriteLine("Closing while MAEST is analyzing a track");
            } else if (!restart) {
                await Capture("empty");
                // Exercise the close guard while the launch request is pending. No training request.
                await Js("startingTraining=true");
                window.Close();
                await FileDialog("MAEST Head Lab", "");
                await Js("startingTraining=false");
                Console.WriteLine("PASS close guard while waiting for training acknowledgement");
                await Pick("folder", "Добавить папку", null);
                await Pick("import", "Добавить треки", null);
                await Wait("!items.length && !importing");
                // Cancel as soon as the host starts scanning, even if all names arrive immediately.
                await Js("const pickOnce=window.pickLocal; window.pickLocal=(action,start)=>pickOnce(action,cancel=>{start(cancel);document.querySelector('[data-act=stopImport]').click()})");
                await Pick("folder", "Добавить папку", Path.Combine(temp, "Collection"));
                await Js("window.pickLocal=pickOnce");
                await Wait("!items.length && !importing && $('hint').textContent.includes('остановлен')");
                Console.WriteLine("PASS cancelled folder scan ignores late results");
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
                string duplicate = Path.Combine(temp, "Дубликат.wav");
                await Pick("import", "Добавить треки", "\"" + track + "\" \"" + duplicate + "\"");
                await Wait("!importing && items.length === 1 && document.querySelector('#wave')");
                if (await Js("$('hint').textContent.includes('повторов 1')") != "true")
                    throw new Exception("Expected two selected files and one duplicate");
                await Click("decide:0:no");
                await Click("settings");
                await Click("cleanup");
                await Wait("document.querySelector('#cleanupOptions input[value=answers]:enabled')");
                await Js("document.querySelector('#cleanupOptions input[value=answers]').click()");
                await Click("cleanupReview");
                await Click("cleanupConfirm");
                await Wait("!clearingTracks && chosen()?.marks[0] === 'unknown' && state()[0] === 1 && kinds.length === 1");
                Console.WriteLine("PASS selective answer reset in desktop settings");
                await Click("decide:0:no");
                await Click("clearTracks");
                await Click("confirmClear");
                await Wait("!clearingTracks && !chosen() && !state()[0] && !audio.hasAttribute('src')");
                await Pick("import", "Добавить треки", track);
                await Wait("!importing && items.length === 1 && items[0].marks[0] === 'unknown' && document.querySelector('#wave')");
                Console.WriteLine("PASS clear collection and reimport original without old labels");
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
                await Pick("attach", "Подключить ZIP", null);
                await Wait("!runs.length");
                await Pick("attach", "Подключить ZIP", Path.Combine(temp, "head.zip"));
                await Wait("run?.imported && document.querySelector('a[href$=\"head.zip\"]')", 60);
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
                await Js("const normalFetch = window.fetch; window.fetch = (url, opts) => url === '/api/state?backup=true' ? Promise.reject(new Error('offline')) : normalFetch(url, opts)");
                await Click("backup");
                await SaveAs("offline.json");
                await Js("window.fetch = normalFetch");
                await Click("hideerror");
                var elapsed = Stopwatch.StartNew();
                await Pick("folder", "Добавить папку", Path.Combine(temp, "Collection"));
                await Wait("items.length > 1 && page === 'annotate'", 30);
                Console.WriteLine("First folder track visible in " + elapsed.ElapsedMilliseconds + " ms");
                await Wait("!importing && state()[0] === 259 && items.length === numRows() && document.querySelector('#wave')", 60);
                Console.WriteLine("PASS 258 tracks including subfolder in " + elapsed.ElapsedMilliseconds + " ms");
                await Wait("document.querySelector('footer.player').getBoundingClientRect().bottom === innerHeight && document.querySelector('.player').offsetHeight <= 64");
                await Wait("document.querySelectorAll('.tracks tbody tr').length >= 12 && document.querySelector('.pages').getBoundingClientRect().bottom <= document.querySelector('.player').getBoundingClientRect().top");
                await Click("mark:2:no");
                await Wait("!dirty && !saveTask && items[2].marks[0] === 'no' && index === 1");
                Console.WriteLine("PASS compact bottom player and inline marking without track switch");
                await Js("search('Track 0')");
                await Wait("items.length === 1 && items[0].ext === 'AIFF'");
                await Js("selectTrack(items[0].id)");
                await Wait("document.querySelector('#wave') && audio.readyState >= 1");
                await Js("audio.muted=true; audio.currentTime=2; void audio.play()");
                await Wait("audio.currentTime > 2.1");
                await Js("audio.pause()");
                Console.WriteLine("PASS AIFF playback through in-memory PCM");
                if (await Js("installed()") == "true") {
                    await Click("analyze");
                    await Wait("!document.querySelector('[data-act=infer]').disabled");
                    await Click("infer");
                    await Wait("analyzing || result");
                    if (await Js("!!analyzing") == "true") {
                        await Js("document.querySelector('[data-act=stopAnalysis]')?.click()");
                        await Wait("!analyzing");
                        await Wait("document.querySelector('#failure').hidden");
                        Console.WriteLine("PASS inference cancellation");
                    }
                }
                // Hold a file request open to check shutdown without a timing race.
                await Js("window.linkAudio = () => new Promise(() => {}); void addFiles([new File([], 'pending.wav')])");
                await Wait("importing && document.querySelector('[data-act=stopImport]')");
                Console.WriteLine("Closing with an outstanding import");
            }
            if (await Js("window.fileClicks") != "0") throw new Exception("Unexpected web file picker");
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
