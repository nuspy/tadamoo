// The elevated helper: the supervisor runs as a service, with the full rights of its account and no UAC prompt, so a program it starts
// has them too. `run` starts one program for the person's own processes (the harness at the admin level of code, the tray icon) and
// answers with its exit code and output; `cancel` ends a run by its id. Nothing is checked here: the permission level in front of the
// tool that asked is the gate, as for any code the model runs.
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;

namespace TaDaMooSupervisor;

public static class Elevated
{
    const int DefaultMaxOutput = 4 << 20;
    static readonly ConcurrentDictionary<string, Process> Running = new();

    /// <summary>{argv: [...]} or {exe, args} (a raw command line), with cwd, env (the whole environment when given), timeout_s, stdin,
    /// max_output and id. Answers {exit_code, stdout, stderr, timed_out, cancelled, truncated, seconds, elevated}.</summary>
    public static JsonObject Run(JsonObject req, Log log)
    {
        var psi = new ProcessStartInfo
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
            RedirectStandardInput = req["stdin"] is JsonValue, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        if (req["argv"] is JsonArray argv && argv.Count > 0)
        {
            psi.FileName = argv[0]!.GetValue<string>();
            foreach (var a in argv.Skip(1)) psi.ArgumentList.Add(a!.GetValue<string>());
        }
        else if (req["exe"] is JsonValue exe && exe.TryGetValue(out string exeText) && exeText.Length > 0)
        {
            psi.FileName = exeText;
            psi.Arguments = req["args"]?.GetValue<string>() ?? "";
        }
        else return new JsonObject { ["error"] = "send argv, or exe and args" };
        if (req["cwd"] is JsonValue cwd && cwd.TryGetValue(out string cwdText) && cwdText.Length > 0) psi.WorkingDirectory = cwdText;
        if (req["env"] is JsonObject env)
        {
            psi.Environment.Clear();
            foreach (var (k, v) in env) if (v is JsonValue s && s.TryGetValue(out string text)) psi.Environment[k] = text;
        }
        double timeout = req["timeout_s"] is JsonValue t && t.TryGetValue(out double ts) && ts > 0 ? ts : double.PositiveInfinity;
        int max = req["max_output"] is JsonValue m && m.TryGetValue(out int mi) && mi > 0 ? mi : DefaultMaxOutput;
        string id = req["id"]?.GetValue<string>() ?? Guid.NewGuid().ToString("n");

        var watch = Stopwatch.StartNew();
        Process proc;
        try { proc = Process.Start(psi); }
        catch (Exception e) { return new JsonObject { ["exit_code"] = -1, ["stdout"] = "", ["stderr"] = $"could not start: {e.Message}", ["elevated"] = true }; }
        Running[id] = proc;
        log.Write($"elevated run {id}: {psi.FileName}");
        var outBuf = new Capped(max); var errBuf = new Capped(max);
        proc.OutputDataReceived += (_, e) => { if (e.Data != null) outBuf.Add(e.Data); };
        proc.ErrorDataReceived += (_, e) => { if (e.Data != null) errBuf.Add(e.Data); };
        proc.BeginOutputReadLine();
        proc.BeginErrorReadLine();
        if (psi.RedirectStandardInput)
        {
            var text = req["stdin"]!.GetValue<string>();
            new Thread(() => { try { proc.StandardInput.Write(text); proc.StandardInput.Close(); } catch (Exception) { } }) { IsBackground = true }.Start();
        }
        bool timedOut = false;
        if (double.IsInfinity(timeout)) proc.WaitForExit();
        else if (!proc.WaitForExit((int)Math.Min(int.MaxValue, timeout * 1000)))
        {
            timedOut = true;
            try { proc.Kill(true); } catch (Exception) { }
            proc.WaitForExit();
        }
        proc.WaitForExit();                                      // the output readers finish
        bool cancelled = !Running.TryRemove(id, out _);
        int code = timedOut || cancelled ? -1 : proc.ExitCode;
        proc.Dispose();
        return new JsonObject
        {
            ["exit_code"] = code, ["stdout"] = outBuf.Text, ["stderr"] = errBuf.Text, ["timed_out"] = timedOut, ["cancelled"] = cancelled,
            ["truncated"] = outBuf.Truncated || errBuf.Truncated, ["seconds"] = Math.Round(watch.Elapsed.TotalSeconds, 2), ["elevated"] = true,
        };
    }

    public static JsonObject Cancel(JsonObject req)
    {
        string id = req["id"]?.GetValue<string>() ?? "";
        if (!Running.TryRemove(id, out var proc)) return new JsonObject { ["cancelled"] = false };
        try { proc.Kill(true); } catch (Exception) { }
        return new JsonObject { ["cancelled"] = true };
    }

    sealed class Capped
    {
        readonly int max;
        readonly StringBuilder sb = new();
        public bool Truncated { get; private set; }
        public Capped(int max) { this.max = max; }
        public void Add(string line)
        {
            lock (sb)
            {
                if (sb.Length + line.Length + 1 > max) { Truncated = true; return; }
                sb.Append(line).Append('\n');
            }
        }
        public string Text { get { lock (sb) return sb.ToString(); } }
    }
}
