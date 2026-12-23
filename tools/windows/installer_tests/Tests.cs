using System.Diagnostics;
using System.Text;
using TaDaMooInstaller;

namespace TaDaMooInstallerTests;

/// <summary>Real processes in a folder made for the test: what the launcher stops, what it leaves alone, who it says holds a file, and the setup it finds after itself.</summary>
public static class Tests
{
    static int failures;
    static void Check(string what, bool ok) { Console.WriteLine((ok ? "ok    " : "FAIL  ") + what); if (!ok) failures++; }

    static string Sys(string name) => Path.Combine(Environment.SystemDirectory, name);

    static Process Start(string exe, string args) =>
        Process.Start(new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true });

    public static int Main()
    {
        string tmp = Path.Combine(Path.GetTempPath(), "tdm-installer-test-" + Guid.NewGuid().ToString("N")[..8]);
        string root = Path.Combine(tmp, "Tadamoo", "TaDaMoo");
        string publish = Path.Combine(root, "tools", "windows", "desktop", "publish"), venv = Path.Combine(root, ".venv", "Scripts");
        Directory.CreateDirectory(publish);
        Directory.CreateDirectory(venv);
        var started = new List<Process>();
        try
        {
            // ---- roots: a folder with tools\windows is an installation, one without is not
            var roots = Stopper.Roots(new[] { root });
            Check("the root given is a root", roots.Contains(root));
            Check("a development tree that only runs a program is not a root of the registry", !Stopper.Roots().Any(r => r.Equals(@"E:\Projects\basalt", StringComparison.OrdinalIgnoreCase)));
            Check("a path under the root is under it, the root itself and a sibling are not",
                Stopper.Under(root + @"\a.exe", root) && !Stopper.Under(root, root) && !Stopper.Under(root + "2" + @"\a.exe", root));

            // ---- the csv of schtasks
            var f = Stopper.ParseCsv("\"PC\",\"\\TaDaMoo Desktop Helper\",\"N/A\",\"Running\",\"x\",\"1\",\"0\",\"me\",\"\\\"C:\\a b\\pythonw.exe\\\" -m tadamoo.desktop.helper\",\"C:\\Program Files\\Tadamoo\\TaDaMoo\"");
            Check("a csv line with quotes and commas is read whole", f.Count == 10 && f[8].Contains("-m tadamoo.desktop.helper") && f[9].EndsWith("TaDaMoo") && f[1] == "\\TaDaMoo Desktop Helper");

            // ---- the setup after the program
            string file = Path.Combine(tmp, "with-payload.exe");
            var program = new byte[5000];
            new Random(1).NextBytes(program);
            var setup = Encoding.ASCII.GetBytes(new string('S', 7777));
            File.WriteAllBytes(file, program.Concat(setup).Concat(BitConverter.GetBytes((long)setup.Length)).Concat(Encoding.ASCII.GetBytes("TDMSETUP")).ToArray());
            using (var s = File.OpenRead(file)) { var (off, len) = Program.Payload(s); Check("the setup is found after the program: where it starts and how long it is", off == 5000 && len == 7777); }
            File.WriteAllBytes(Path.Combine(tmp, "plain.exe"), program);
            using (var s = File.OpenRead(Path.Combine(tmp, "plain.exe"))) Check("a file with no word at its end has no setup", Program.Payload(s) == (0, 0));
            File.WriteAllBytes(Path.Combine(tmp, "lying.exe"), program.Concat(BitConverter.GetBytes(long.MaxValue)).Concat(Encoding.ASCII.GetBytes("TDMSETUP")).ToArray());
            using (var s = File.OpenRead(Path.Combine(tmp, "lying.exe"))) Check("a length longer than the file is no setup", Program.Payload(s) == (0, 0));

            // ---- stopping: the program of the installation, its child with a Python of the system, and not the stranger
            File.Copy(Sys("ping.exe"), Path.Combine(publish, "TaDaMooTray.exe"));
            File.Copy(Sys("cmd.exe"), Path.Combine(venv, "pythonw.exe"));
            var tray = Start(Path.Combine(publish, "TaDaMooTray.exe"), "-n 120 127.0.0.1");
            var parent = Start(Path.Combine(venv, "pythonw.exe"), "/c ping -n 120 127.0.0.1");         // its child is the ping of the system, outside the folder
            var stranger = Start(Sys("ping.exe"), "-n 120 127.0.0.1");
            started.AddRange(new[] { tray, parent, stranger });
            Thread.Sleep(1500);
            var child = Native.Processes().FirstOrDefault(p => p.Parent == parent.Id && p.Name.Equals("PING.EXE", StringComparison.OrdinalIgnoreCase));
            Check("the test made a child of the program of the folder", child != null);
            var belonging = Stopper.Belonging(new List<string> { root });
            Check("the program of the folder, its child and nothing else belong to it",
                belonging.Any(m => m.Proc.Pid == tray.Id && m.Depth == 0) && belonging.Any(m => m.Proc.Pid == parent.Id && m.Depth == 0)
                && child != null && belonging.Any(m => m.Proc.Pid == child.Pid && m.Depth == 1) && !belonging.Any(m => m.Proc.Pid == stranger.Id));
            var log = new List<string>();
            var state = Stopper.Stop(new List<string> { root }, log.Add);
            Thread.Sleep(500);
            Check("the program of the folder was closed", tray.HasExited);
            Check("its parent and the child that has the Python of the system were closed", parent.HasExited && child != null && !Native.Processes().Any(p => p.Pid == child.Pid));
            Check("a program that does not belong to the folder was left running", !stranger.HasExited);
            Check("the tray icon is remembered, to be opened again", state.Apps.Count == 1 && state.Apps[0].EndsWith("TaDaMooTray.exe", StringComparison.OrdinalIgnoreCase));
            Check("what was closed is told", state.Stopped.Count >= 3 && log.Count >= 3);

            // ---- who holds a file
            string held = Path.Combine(publish, "Accessibility.dll");
            File.WriteAllText(held, "x");
            var holder = Start("powershell.exe", $"-NoProfile -Command \"$f = [IO.File]::Open('{held}','Open','Read','None'); Start-Sleep 60\"");
            started.Add(holder);
            string who = null;
            for (int i = 0; i < 40 && who == null; i++)
            {
                Thread.Sleep(500);
                who = Stopper.Holding(new List<string> { root }).FirstOrDefault(l => l.Contains($"pid {holder.Id}"));
            }
            Check("the program that holds a file of the folder is named, with its pid", who != null);
            Console.WriteLine("      " + who);
            holder.Kill(true);
            holder.WaitForExit(5000);
            Thread.Sleep(500);
            Check("nothing is said to hold a file once it is closed", !Stopper.Holding(new List<string> { root }).Any(l => l.Contains($"pid {holder.Id}")));

            // ---- nothing to stop
            var none = Stopper.Stop(new List<string>(), log.Add);
            Check("with no installation nothing is touched", none.Stopped.Count == 0 && !none.ServiceWasRunning);
        }
        finally
        {
            foreach (var p in started) { try { if (!p.HasExited) p.Kill(true); } catch (Exception) { } }
            Thread.Sleep(500);
            try { Directory.Delete(tmp, true); } catch (Exception) { }
        }
        Console.WriteLine(failures == 0 ? "ALL OK" : failures + " FAILED");
        return failures == 0 ? 0 : 1;
    }
}
