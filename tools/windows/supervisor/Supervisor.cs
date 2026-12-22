// The supervisor: keeps the TaDaMoo server running as the person wants it.
//
// It starts the launcher (Avvia-TaDaMoo.ps1 -PerApp -Standby, with TADAMOO_SUPERVISED=1) in a job of its own (TaDaMooLauncher), so
// ending the job ends the launcher, the server and the engine together. The launcher already starts the server again on its own two
// codes (75: the Loader chose another model; 76: a restart asked of the server). Here:
//   exit 0           the server's own clean shutdown: it stays stopped until Start
//   any other code   a crash or a kill: started again after 2, 5, 10, 30, then 60 seconds
//   Stop             asked by the person: stopped until Start or the next start of the supervisor (the next boot)
//   autostart off    at the supervisor's start the server is not started (the choice is kept in supervisor.json)
// /health is read every 15 s for the status; a server that does not answer is reported, not killed.
using System.Diagnostics;
using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TaDaMooSupervisor;

public sealed class Settings
{
    public bool Autostart { get; set; } = true;
    public string Root { get; set; } = "";
    public string Exe { get; set; } = "";
    public string Args { get; set; } = "";
    public int Port { get; set; } = 7232;

    public static string DataDir => Environment.GetEnvironmentVariable("TADAMOO_DATA") is { Length: > 0 } d
        ? d : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "TaDaMoo");
    public static string FilePath => Path.Combine(DataDir, "supervisor.json");

    public static Settings Load()
    {
        var s = new Settings();
        try
        {
            if (File.Exists(FilePath))
            {
                var o = JsonNode.Parse(File.ReadAllText(FilePath)) as JsonObject;
                if (o?["autostart"] is JsonValue a && a.TryGetValue(out bool b)) s.Autostart = b;
                if (o?["root"] is JsonValue r && r.TryGetValue(out string rs)) s.Root = rs;
                if (o?["exe"] is JsonValue e && e.TryGetValue(out string es)) s.Exe = es;
                if (o?["args"] is JsonValue g && g.TryGetValue(out string gs)) s.Args = gs;
                if (o?["port"] is JsonValue p && p.TryGetValue(out int pi) && pi > 0 && pi < 65536) s.Port = pi;
            }
        }
        catch (Exception) { }                                   // a damaged file is the defaults
        if (string.IsNullOrEmpty(s.Root)) s.Root = FindRoot(AppContext.BaseDirectory);
        if (string.IsNullOrEmpty(s.Exe))
        {
            if (File.Exists(Path.Combine(s.Root, "bin", "basalt.exe")))
            {
                s.Exe = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
                s.Args = $"-NoProfile -ExecutionPolicy Bypass -File \"{Path.Combine(s.Root, "Avvia-TaDaMoo.ps1")}\" -PerApp -Standby";
            }
            else          // the harness without the inference engine: the Python server alone, started as the desktop app starts it
            {
                s.Direct = true;
                s.Exe = Path.Combine(s.Root, ".venv", "Scripts", "python.exe");
                s.Args = $"-m serve.server --config \"{s.ConfigPath}\" --port {s.Port} --standby --no-load-at-start";
            }
        }
        return s;
    }

    /// <summary>True when the server is started directly, with no launcher script (the harness has no engine for the script to start).</summary>
    public bool Direct { get; private set; }

    public string ConfigPath => Path.Combine(Root, "tadamoo_config.json");

    /// <summary>A new installation has no config file: one without a model is written (the Loader writes the model and the values into it), as the desktop app does.</summary>
    public void EnsureConfig()
    {
        if (File.Exists(ConfigPath)) return;
        File.WriteAllText(ConfigPath, "{\n  \"version\": 2,\n  \"server\": {\n    \"port\": 7232,\n    \"listen-first\": true\n  },\n  \"engine\": {},\n  \"models\": []\n}\n");
    }

    public void Save()
    {
        Directory.CreateDirectory(DataDir);
        var o = File.Exists(FilePath) ? (JsonNode.Parse(File.ReadAllText(FilePath)) as JsonObject ?? new JsonObject()) : new JsonObject();
        o["autostart"] = Autostart;
        var tmp = FilePath + ".tmp";
        File.WriteAllText(tmp, o.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        File.Move(tmp, FilePath, true);
    }

    static string FindRoot(string from)
    {
        for (var d = new DirectoryInfo(from); d != null; d = d.Parent)
            if (File.Exists(Path.Combine(d.FullName, "Avvia-TaDaMoo.ps1"))) return d.FullName;
        return from;
    }
}

public sealed class Supervisor
{
    static readonly bool IsElevated = new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent())
        .IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator);
    static readonly int[] Backoff = { 2, 5, 10, 30, 60 };
    readonly object gate = new();
    readonly Settings settings;
    readonly Log log;
    readonly HttpClient http = new() { Timeout = TimeSpan.FromSeconds(5) };
    bool wantRunning, running;
    bool noLoadNext;                 // the next start keeps the model unloaded (the window opened from the tray)
    int pid, crashes, lastExit = int.MinValue;
    string state = "starting", why = "";
    DateTime startedAt, nextStart = DateTime.MinValue, healthAt = DateTime.MinValue;
    bool healthOk;

    public Supervisor(Settings settings, Log log)
    {
        this.settings = settings;
        this.log = log;
        wantRunning = settings.Autostart;
        state = wantRunning ? "starting" : "off_at_start";
    }

    public void Run(CancellationToken stop)
    {
        log.Write($"supervisor up: autostart {settings.Autostart}, command {settings.Exe} {settings.Args}");
        var lastHealth = DateTime.MinValue;
        while (!stop.IsCancellationRequested)
        {
            lock (gate)
            {
                if (running)
                {
                    long code = TaDaMooLauncher.ExitCode();
                    if (code >= 0) Ended((int)code);
                }
                if (!running && wantRunning && DateTime.UtcNow >= nextStart) StartChild();
            }
            if (running && DateTime.UtcNow - lastHealth > TimeSpan.FromSeconds(15))
            {
                lastHealth = DateTime.UtcNow;
                CheckHealth();
            }
            stop.WaitHandle.WaitOne(500);
        }
        StopChild("the supervisor stops");
        log.Write("supervisor down");
    }

    void StartChild()
    {
        try
        {
            Environment.SetEnvironmentVariable("TADAMOO_SUPERVISED", "1");
            if (settings.Direct)
            {
                settings.EnsureConfig();
                Environment.SetEnvironmentVariable("PYTHONUTF8", "1");
                Environment.SetEnvironmentVariable("PYTHONIOENCODING", "utf-8");
                Environment.SetEnvironmentVariable("VIRTUAL_ENV", Path.Combine(settings.Root, ".venv"));
            }
            var logPath = Path.Combine(Settings.DataDir, "service", "service-out.log");
            Directory.CreateDirectory(Path.GetDirectoryName(logPath));
            var args = settings.Args + (noLoadNext && settings.Args.Contains("Avvia-TaDaMoo.ps1") ? " -NoLoad" : "");
            noLoadNext = false;
            pid = TaDaMooLauncher.Start(settings.Exe, $"\"{settings.Exe}\" {args}", settings.Root, logPath, true, true);
            running = true;
            startedAt = DateTime.UtcNow;
            state = "running";
            why = "";
            log.Write($"server started (launcher pid {pid})");
        }
        catch (Exception e)
        {
            Crash($"could not start: {e.Message}");
        }
    }

    void Ended(int code)
    {
        running = false;
        lastExit = code;
        pid = 0;
        TaDaMooLauncher.KillAll();                             // whatever the launcher left in the job ends with it
        if (code == 0)
        {
            wantRunning = false;
            state = "stopped";
            why = "the server shut down by itself";
            log.Write("server ended cleanly (exit 0): stays stopped until Start");
            return;
        }
        Crash($"exit code {code}");
    }

    void Crash(string reason)
    {
        running = false;
        if (DateTime.UtcNow - startedAt > TimeSpan.FromMinutes(10)) crashes = 0;   // a long run since the last fall starts the count again
        int wait = Backoff[Math.Min(crashes, Backoff.Length - 1)];
        crashes++;
        nextStart = DateTime.UtcNow.AddSeconds(wait);
        state = "fell";
        why = reason;
        log.Write($"server fell ({reason}): starting it again in {wait} s (fall {crashes})");
    }

    void StopChild(string reason)
    {
        lock (gate)
        {
            if (!running) return;
            try
            {
                var token = File.ReadAllText(Path.Combine(Settings.DataDir, $"control-{settings.Port}.token")).Trim();
                using var req = new HttpRequestMessage(HttpMethod.Post, $"http://127.0.0.1:{settings.Port}/api/control/unload")
                    { Content = new StringContent("{}", System.Text.Encoding.UTF8, "application/json") };
                req.Headers.Add("X-Tadamoo-Control", token);
                using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(60));
                http.Send(req, cts.Token);                       // the engine ends cleanly before its processes do
            }
            catch (Exception e) { log.Write($"stop: the model was not unloaded first ({e.Message})"); }
            TaDaMooLauncher.KillAll();
            TaDaMooLauncher.Wait(10000);
            running = false;
            pid = 0;
            log.Write($"server stopped: {reason}");
        }
    }

    void CheckHealth()
    {
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            var r = http.Send(new HttpRequestMessage(HttpMethod.Get, $"http://127.0.0.1:{settings.Port}/health"), cts.Token);
            healthOk = r.IsSuccessStatusCode;
        }
        catch (Exception) { healthOk = false; }
        healthAt = DateTime.UtcNow;
    }

    // ------------------------------------------------------------------ commands (the pipe)
    public JsonObject Handle(JsonObject req)
    {
        string cmd = req["cmd"]?.GetValue<string>() ?? "";
        switch (cmd)
        {
            case "status": return Status();
            case "start":
                bool load = req["load"] is not JsonValue lv || !lv.TryGetValue(out bool lb) || lb;
                lock (gate) { wantRunning = true; crashes = 0; nextStart = DateTime.MinValue; if (!running) { state = "starting"; noLoadNext = !load; } }
                log.Write(load ? "command: start" : "command: start, no model at start");
                return Status();
            case "stop":
                lock (gate) { wantRunning = false; }
                StopChild("asked by the person: stays stopped until Start or the next start of the PC");
                lock (gate) { state = "stopped_by_you"; why = ""; }
                return Status();
            case "restart":
                StopChild("restart asked by the person");
                lock (gate) { wantRunning = true; crashes = 0; nextStart = DateTime.MinValue; state = "starting"; }
                return Status();
            case "autostart":
                if (req["on"] is not JsonValue v || !v.TryGetValue(out bool on))
                    return new JsonObject { ["error"] = "send on: true or false" };
                settings.Autostart = on;
                try { settings.Save(); } catch (Exception e) { return new JsonObject { ["error"] = $"not saved: {e.Message}" }; }
                log.Write($"command: autostart {on}");
                return Status();
            case "run":
                return Elevated.Run(req, log);
            case "cancel":
                return Elevated.Cancel(req);
            default:
                return new JsonObject { ["error"] = $"unknown command: {cmd}" };
        }
    }

    public JsonObject Status()
    {
        lock (gate)
        {
            return new JsonObject
            {
                ["state"] = state, ["why"] = why, ["running"] = running, ["want_running"] = wantRunning, ["autostart"] = settings.Autostart,
                ["launcher_pid"] = pid, ["falls"] = crashes, ["last_exit"] = lastExit == int.MinValue ? null : lastExit,
                ["started"] = running ? startedAt.ToString("o") : null,
                ["next_start_s"] = !running && wantRunning ? Math.Max(0, (int)(nextStart - DateTime.UtcNow).TotalSeconds) : null,
                ["health"] = healthAt == DateTime.MinValue ? null : healthOk, ["port"] = settings.Port, ["elevated"] = IsElevated,
            };
        }
    }
}

public sealed class Log
{
    readonly string path;
    readonly object gate = new();
    public Log(string path) { this.path = path; Directory.CreateDirectory(Path.GetDirectoryName(path)); }
    public void Write(string text)
    {
        var line = $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {text}";
        lock (gate)
        {
            try { File.AppendAllText(path, line + Environment.NewLine); } catch (Exception) { }
        }
        Trace.WriteLine(line);
    }
}
