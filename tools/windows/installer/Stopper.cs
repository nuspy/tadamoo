using System.Diagnostics;
using System.Text;
using Microsoft.Win32;

namespace TaDaMooInstaller;

/// <summary>What was running from an installation before the setup, so that the same is started again afterwards.</summary>
public sealed class State
{
    public List<string> Roots = new();
    public bool ServiceWasRunning;
    public List<string> Tasks = new();                 // the scheduled tasks that run from the installation and were not disabled
    public List<string> Apps = new();                  // TaDaMoo.exe and TaDaMooTray.exe, by path, that were open
    public List<string> Stopped = new();               // "name (pid)" of what was closed, for the log
}

/// <summary>Stops everything that runs from an installation of TaDaMoo, in the order that keeps the supervisor from starting it again: the service, the scheduled
/// tasks, then every process whose program is in the installation or is the child of one that is.</summary>
public static class Stopper
{
    public const string ServiceName = "TaDaMooSupervisor";

    // ---- where the installations are
    /// <summary>The folders of the installations of TaDaMoo on this PC: the one the setup registered (its Uninstall key) and the default one. Never a folder where a
    /// program merely runs: a development copy is not an installation.</summary>
    public static List<string> Roots(IEnumerable<string> extra = null)
    {
        var roots = new List<string>(extra ?? Array.Empty<string>());
        foreach (var view in new[] { RegistryView.Registry64, RegistryView.Registry32 })
        {
            try
            {
                using var uninstall = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view).OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall");
                if (uninstall == null) continue;
                foreach (var name in uninstall.GetSubKeyNames())
                {
                    using var k = uninstall.OpenSubKey(name);
                    string display = k?.GetValue("DisplayName") as string ?? "", publisher = k?.GetValue("Publisher") as string ?? "", where = k?.GetValue("InstallLocation") as string ?? "";
                    if (where.Length == 0 || !(display.StartsWith("TaDaMoo", StringComparison.OrdinalIgnoreCase) || publisher.Equals("Tadamoo", StringComparison.OrdinalIgnoreCase))) continue;
                    AddRoot(roots, where);
                }
            }
            catch (Exception) { }
        }
        AddRoot(roots, Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Tadamoo"));
        return roots;
    }

    static void AddRoot(List<string> roots, string folder)
    {
        foreach (var candidate in new[] { folder, Path.Combine(folder, "TaDaMoo") })
        {
            string full = candidate.TrimEnd('\\', '/');
            if (Directory.Exists(Path.Combine(full, "tools", "windows")) && !roots.Contains(full, StringComparer.OrdinalIgnoreCase)) roots.Add(full);
        }
    }

    public static bool Under(string path, string root) =>
        path.Length > root.Length && path.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase);

    // ---- stopping
    /// <summary>Stops what runs from these installations. Returns what was running, to start again.</summary>
    public static State Stop(List<string> roots, Action<string> log, int serviceWaitSeconds = 60)
    {
        var state = new State { Roots = roots };
        if (roots.Count == 0) return state;

        var (code, config) = Run("sc.exe", $"qc {ServiceName}");
        if (code == 0 && roots.Any(r => config.Contains(r, StringComparison.OrdinalIgnoreCase)))
        {
            var (_, query) = Run("sc.exe", $"query {ServiceName}");
            state.ServiceWasRunning = query.Contains("RUNNING", StringComparison.OrdinalIgnoreCase);
            if (state.ServiceWasRunning)
            {
                log("service " + ServiceName);
                Run("sc.exe", $"stop {ServiceName}");
                for (int i = 0; i < serviceWaitSeconds * 2; i++)
                {
                    if (Run("sc.exe", $"query {ServiceName}").Item2.Contains("STOPPED", StringComparison.OrdinalIgnoreCase)) break;
                    Thread.Sleep(500);
                }
            }
        }

        foreach (var (task, enabled) in Tasks(roots))
        {
            Run("schtasks.exe", $"/End /TN \"{task}\"");
            if (enabled) state.Tasks.Add(task);
            log("task " + task);
        }

        for (int round = 0; round < 3; round++)               // a program that was started again by another (a task, the tray) goes in the next round
        {
            var mine = Belonging(roots);
            if (mine.Count == 0) break;
            foreach (var p in mine.OrderByDescending(p => p.Depth))
            {
                string leaf = Path.GetFileName(p.Proc.Path);
                if (round == 0 && p.Depth == 0 && (leaf.Equals("TaDaMoo.exe", StringComparison.OrdinalIgnoreCase) || leaf.Equals("TaDaMooTray.exe", StringComparison.OrdinalIgnoreCase))
                    && !state.Apps.Contains(p.Proc.Path, StringComparer.OrdinalIgnoreCase))
                    state.Apps.Add(p.Proc.Path);
                try
                {
                    using var proc = Process.GetProcessById(p.Proc.Pid);
                    proc.Kill(true);
                    proc.WaitForExit(15000);
                    state.Stopped.Add($"{p.Proc.Name} ({p.Proc.Pid})");
                    log($"closed {p.Proc.Name} ({p.Proc.Pid})");
                }
                catch (Exception) { }
            }
        }
        return state;
    }

    public sealed record Mine(Native.Proc Proc, int Depth);

    /// <summary>The processes of these installations: the program is in the folder, or the parent is one of them (a child with the system Python of a program of the installation).
    /// Depth is how far from a program of the folder; this launcher and the programs it was started from are never in the list.</summary>
    public static List<Mine> Belonging(List<string> roots)
    {
        var all = Native.Processes();
        var byPid = all.GroupBy(p => p.Pid).ToDictionary(g => g.Key, g => g.First());
        var safe = new HashSet<int>();
        for (int pid = Environment.ProcessId; pid != 0 && safe.Add(pid) && byPid.TryGetValue(pid, out var self); pid = self.Parent) { }
        var depth = new Dictionary<int, int>();
        int DepthOf(Native.Proc p, int guard = 0)
        {
            if (depth.TryGetValue(p.Pid, out var known)) return known;
            int d = -1;
            if (p.Path.Length > 0 && roots.Any(r => Under(p.Path, r))) d = 0;
            else if (guard < 20 && byPid.TryGetValue(p.Parent, out var parent) && parent.Pid != p.Pid && p.Parent != 0
                     && (p.Started == 0 || parent.Started <= p.Started))         // Windows gives the number of a program that ended to a new one: a parent started before its child
            {
                int pd = DepthOf(parent, guard + 1);
                if (pd >= 0) d = pd + 1;
            }
            depth[p.Pid] = d;
            return d;
        }
        return all.Where(p => !safe.Contains(p.Pid)).Select(p => new Mine(p, DepthOf(p))).Where(m => m.Depth >= 0).ToList();
    }

    /// <summary>The scheduled tasks whose program or folder is in these installations, with whether they are enabled.</summary>
    static List<(string Name, bool Enabled)> Tasks(List<string> roots)
    {
        var found = new List<(string, bool)>();
        var (code, csv) = Run("schtasks.exe", "/Query /FO CSV /V /NH");
        if (code != 0) return found;
        foreach (var line in csv.Split('\n', StringSplitOptions.RemoveEmptyEntries))
        {
            var f = ParseCsv(line.TrimEnd('\r'));
            if (f.Count < 10) continue;
            string name = f[1], status = f[3], run = f[8], start = f[9];
            if (!roots.Any(r => run.Contains(r, StringComparison.OrdinalIgnoreCase) || start.Contains(r, StringComparison.OrdinalIgnoreCase))) continue;
            if (found.Any(t => t.Item1 == name)) continue;
            found.Add((name, !status.Contains("isabl", StringComparison.OrdinalIgnoreCase) && !status.Contains("isabil", StringComparison.OrdinalIgnoreCase)));
        }
        return found;
    }

    public static List<string> ParseCsv(string line)
    {
        var fields = new List<string>();
        var cur = new StringBuilder();
        bool quoted = false;
        for (int i = 0; i < line.Length; i++)
        {
            char c = line[i];
            if (quoted) { if (c == '"' && i + 1 < line.Length && line[i + 1] == '"') { cur.Append('"'); i++; } else if (c == '"') quoted = false; else cur.Append(c); }
            else if (c == '"') quoted = true;
            else if (c == ',') { fields.Add(cur.ToString()); cur.Clear(); }
            else cur.Append(c);
        }
        fields.Add(cur.ToString());
        return fields;
    }

    // ---- who still holds a file
    /// <summary>The programs that still hold files of these installations (what the setup would meet as "cannot extract"): name and pid, one line each.</summary>
    public static List<string> Holding(List<string> roots)
    {
        var files = new List<string>();
        foreach (var r in roots)
            foreach (var rel in new[] { @"tools\windows\desktop\publish", @".venv\Scripts", @"voice\venv\Scripts", "bin", @"addons\tor" })
            {
                var dir = Path.Combine(r, rel);
                if (!Directory.Exists(dir)) continue;
                try { files.AddRange(Directory.EnumerateFiles(dir, "*.*", SearchOption.TopDirectoryOnly).Where(f => f.EndsWith(".dll", StringComparison.OrdinalIgnoreCase) || f.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) || f.EndsWith(".pyd", StringComparison.OrdinalIgnoreCase)).Take(1500)); }
                catch (Exception) { }
            }
        var byPid = Native.Processes().GroupBy(p => p.Pid).ToDictionary(g => g.Key, g => g.First());
        return Native.Holders(files).Where(h => h.Pid != Environment.ProcessId)
            .Select(h => byPid.TryGetValue(h.Pid, out var p) && p.Path.Length > 0 ? $"{h.Name}: {p.Path} (pid {h.Pid})" : $"{h.Name} (pid {h.Pid})").Distinct().ToList();
    }

    // ---- starting again
    public static void Restore(State state, Action<string> log)
    {
        if (state.ServiceWasRunning) { log("service " + ServiceName); Run("sc.exe", $"start {ServiceName}"); }
        foreach (var task in state.Tasks) { log("task " + task); Run("schtasks.exe", $"/Run /TN \"{task}\""); }
        foreach (var app in state.Apps)
            if (File.Exists(app)) { log("program " + app); Run("explorer.exe", $"\"{app}\"", wait: false); }     // by the shell: the program gets the person's rights, not this elevated launcher's
    }

    public static (int, string) Run(string file, string args, bool wait = true)
    {
        try
        {
            using var p = Process.Start(new ProcessStartInfo(file, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = wait, RedirectStandardError = wait, StandardOutputEncoding = wait ? Encoding.Default : null });
            if (!wait) return (0, "");
            string output = p.StandardOutput.ReadToEnd();
            p.StandardError.ReadToEnd();
            p.WaitForExit(120000);
            return (p.ExitCode, output);
        }
        catch (Exception) { return (-1, ""); }
    }
}
