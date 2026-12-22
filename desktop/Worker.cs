using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace HeadLab
{
    sealed class Reply
    {
        public int id { get; set; }
        public int status { get; set; }
        public string headers { get; set; }
        public string path { get; set; }
        public string body { get; set; }
        public string error { get; set; }
    }

    // Requests may finish out of order, e.g. saving annotations during inference.
    sealed class Worker : IDisposable
    {
        readonly Process process = new Process();
        readonly Dictionary<int, TaskCompletionSource<Reply>> pending =
            new Dictionary<int, TaskCompletionSource<Reply>>();
        readonly SemaphoreSlim writer = new SemaphoreSlim(1, 1);
        int serial;
        string lastError;
        bool stopped;

        internal static JavaScriptSerializer Json()
        {
            return new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
        }

        public Worker(string root)
        {
            // The GPU environment of a source checkout wins over the portable CPU runtime.
            string python = Path.Combine(root, @".venv\Scripts\python.exe");
            if (!File.Exists(python)) python = Path.Combine(root, @"runtime\python.exe");
            if (!File.Exists(python) || !File.Exists(Path.Combine(root, "lab.py")))
                throw new FileNotFoundException("Не найдены Python или lab.py. Распакуйте папку программы целиком.");
            process.StartInfo = new ProcessStartInfo(python, "-X utf8 -B -u lab.py --desktop") {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true,
                RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            process.ErrorDataReceived += (s, e) => {
                if (!String.IsNullOrWhiteSpace(e.Data)) lastError = e.Data;
            };
            process.OutputDataReceived += (s, e) => {
                if (e.Data == null) { FailPending(); return; }
                try {
                    Reply reply = Json().Deserialize<Reply>(e.Data);
                    TaskCompletionSource<Reply> completion;
                    lock (pending) {
                        if (!pending.TryGetValue(reply.id, out completion)) return;
                        pending.Remove(reply.id);
                    }
                    if (reply.error != null) completion.TrySetException(new IOException(reply.error));
                    else completion.TrySetResult(reply);
                } catch (Exception ex) { lastError = ex.Message; FailPending(); }
            };
            process.Start();
            process.BeginErrorReadLine();
            process.BeginOutputReadLine();
        }

        IOException Unavailable()
        {
            return new IOException("Локальный процесс завершился. " + lastError);
        }

        void FailPending()
        {
            lock (pending) {
                stopped = true;
                foreach (var task in pending.Values) task.TrySetException(Unavailable());
                pending.Clear();
            }
        }

        public async Task<Reply> Send(string url, string method, string text = null,
                                      string match = null, string range = null, string file = null, string[] files = null)
        {
            int id = Interlocked.Increment(ref serial);
            byte[] bytes = Encoding.UTF8.GetBytes(Json().Serialize(
                new { id, url, method, text, match, range, file, files }) + "\n");
            var completion = new TaskCompletionSource<Reply>(TaskCreationOptions.RunContinuationsAsynchronously);
            await writer.WaitAsync();
            try {
                lock (pending) {
                    if (stopped) throw Unavailable();
                    pending.Add(id, completion);
                }
                var input = process.StandardInput.BaseStream;
                await input.WriteAsync(bytes, 0, bytes.Length);
                await input.FlushAsync();
            } catch {
                lock (pending) pending.Remove(id);
                throw;
            } finally { writer.Release(); }
            return await completion.Task;
        }

        public void Dispose()
        {
            FailPending();
            process.StandardInput.Close();
            // Form closing already flushed SQLite and ruled out an active training job.
            if (!process.WaitForExit(1500) && !process.HasExited) {
                process.Kill();
                process.WaitForExit(2000);
            }
            process.Dispose();
        }
    }
}
