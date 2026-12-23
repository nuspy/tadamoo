using System.Diagnostics;
using System.Globalization;
using System.Text;
using Microsoft.Win32;

namespace TaDaMooInstaller;

// TaDaMooInstaller.exe, in two uses.
//   The setup file the person downloads: this program with the real setup (InstallForge's) after it, then its length and the word TDMSETUP. It closes what runs from an
//   earlier installation (the service, the tasks, the tray icon, the app, the helper, the servers), runs the setup that is inside, and starts again what it closed.
//   The copy that is installed, `TaDaMooInstaller.exe --uninstall` (the Start menu's Uninstall): the same before the uninstaller. It runs from a copy of itself in the temp
//   folder, so that it is not one of the files that the uninstaller has to remove.
// If something does not close, the message says which program holds which file, and the person chooses to try again or to stop. Nothing else is asked.
public static class Program
{
    const string Magic = "TDMSETUP";
    static readonly bool Italian = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "it";
    static string T(string it, string en) => Italian ? it : en;
    static readonly string Log = Path.Combine(Path.GetTempPath(), "TaDaMoo-installer.log");

    static void Say(string line) { try { File.AppendAllText(Log, $"{DateTime.Now:HH:mm:ss} {line}{Environment.NewLine}"); } catch (Exception) { } }

    static int Main(string[] args)
    {
        try
        {
            if (args.Length > 0 && args[0] == "--uninstall") return Uninstall(args);
            return Install(args);
        }
        catch (Exception e)
        {
            Say("ERROR " + e);
            Native.Say(T("Il setup non è partito: ", "The setup did not start: ") + e.Message, "TaDaMoo");
            return 1;
        }
    }

    // ---- install
    static int Install(string[] args)
    {
        string me = Environment.ProcessPath;
        using var self = File.OpenRead(me);
        var (offset, length) = Payload(self);
        if (length == 0) { Native.Say(T("Questo file non contiene il setup di TaDaMoo.", "This file has no TaDaMoo setup inside."), "TaDaMoo"); return 2; }

        var state = Quiet(Stopper.Roots());
        if (state == null) return 3;
        string folder = Path.Combine(Path.GetTempPath(), "TaDaMoo-setup-" + Guid.NewGuid().ToString("N")[..8]);
        Directory.CreateDirectory(folder);
        string setup = Path.Combine(folder, "TaDaMoo-setup.exe");
        int code = 1;
        try
        {
            self.Seek(offset, SeekOrigin.Begin);
            using (var o = File.Create(setup)) CopyBytes(self, o, length);
            Say("running the setup, " + length + " bytes");
            using var run = Process.Start(new ProcessStartInfo(setup, string.Join(" ", args.Select(a => a.Contains(' ') ? $"\"{a}\"" : a))) { UseShellExecute = false });
            run.WaitForExit();
            code = run.ExitCode;
        }
        finally
        {
            try { Directory.Delete(folder, true); } catch (Exception) { }
            Stopper.Restore(state, Say);                        // what was open is open again, whether the setup was done or the person stopped it
        }
        return code;
    }

    // ---- uninstall
    static int Uninstall(string[] args)
    {
        string me = Environment.ProcessPath;
        var roots = Stopper.Roots();
        if (!args.Contains("--from-temp") && roots.Any(r => Stopper.Under(me, r)))       // not from the folder that is being removed: from a copy
        {
            string copy = Path.Combine(Path.GetTempPath(), "TaDaMoo-uninstall-" + Guid.NewGuid().ToString("N")[..8] + ".exe");
            File.Copy(me, copy, true);
            Process.Start(new ProcessStartInfo(copy, "--uninstall --from-temp") { UseShellExecute = false });
            return 0;
        }
        string uninstaller = UninstallString();
        if (uninstaller == null) { Native.Say(T("Non trovo il programma di disinstallazione di TaDaMoo.", "The TaDaMoo uninstaller was not found."), "TaDaMoo"); return 4; }
        var state = Quiet(roots);
        if (state == null) return 3;
        using var run = Process.Start(new ProcessStartInfo(uninstaller) { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(uninstaller) });
        run.WaitForExit();
        if (run.ExitCode != 0 || File.Exists(uninstaller)) Stopper.Restore(state, Say);        // the person stopped it: what was open is open again
        try { File.Delete(me); } catch (Exception) { }
        return run.ExitCode;
    }

    static string UninstallString()
    {
        foreach (var view in new[] { RegistryView.Registry64, RegistryView.Registry32 })
        {
            using var uninstall = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view).OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall");
            foreach (var name in uninstall?.GetSubKeyNames() ?? Array.Empty<string>())
            {
                using var k = uninstall.OpenSubKey(name);
                string display = k?.GetValue("DisplayName") as string ?? "", cmd = (k?.GetValue("UninstallString") as string ?? "").Trim('"');
                if (display.StartsWith("TaDaMoo", StringComparison.OrdinalIgnoreCase) && File.Exists(cmd)) return cmd;
            }
        }
        return null;
    }

    // ---- stopping, with the person told what holds on
    /// <summary>Stops what runs from the installations and checks that no file is still held. What is still held is told by name and the person chooses: try again or stop.
    /// Null when the person stops.</summary>
    static State Quiet(List<string> roots)
    {
        var state = Stopper.Stop(roots, Say);
        while (true)
        {
            var held = Stopper.Holding(roots);
            if (held.Count == 0) return state;
            string text = T("Questi programmi tengono ancora dei file di TaDaMoo, e il setup non potrebbe sostituirli:\n\n", "These programs still hold files of TaDaMoo, and the setup could not replace them:\n\n")
                          + string.Join("\n", held.Take(12)) + (held.Count > 12 ? $"\n… (+{held.Count - 12})" : "")
                          + T("\n\nChiudili, poi premi Riprova. Annulla ferma il setup e riapre quello che era aperto.", "\n\nClose them, then press Retry. Cancel stops the setup and opens again what was open.");
            Say("held: " + string.Join(" | ", held));
            if (!Native.AskRetry(text, "TaDaMoo")) { Stopper.Restore(state, Say); return null; }
            var again = Stopper.Stop(roots, Say, serviceWaitSeconds: 10);
            state.Stopped.AddRange(again.Stopped);
            foreach (var a in again.Apps) if (!state.Apps.Contains(a, StringComparer.OrdinalIgnoreCase)) state.Apps.Add(a);
        }
    }

    // ---- the payload after the program
    /// <summary>Where the setup starts in this file and how long it is: the last 16 bytes are the length (8, little endian) and the word TDMSETUP.</summary>
    public static (long Offset, long Length) Payload(Stream file)
    {
        if (file.Length < 16) return (0, 0);
        file.Seek(file.Length - 16, SeekOrigin.Begin);
        var tail = new byte[16];
        file.ReadExactly(tail);
        if (Encoding.ASCII.GetString(tail, 8, 8) != Magic) return (0, 0);
        long length = BitConverter.ToInt64(tail, 0);
        return length <= 0 || length > file.Length - 16 ? (0, 0) : (file.Length - 16 - length, length);
    }

    static void CopyBytes(Stream from, Stream to, long count)
    {
        var buffer = new byte[1 << 20];
        while (count > 0)
        {
            int n = from.Read(buffer, 0, (int)Math.Min(buffer.Length, count));
            if (n <= 0) throw new EndOfStreamException();
            to.Write(buffer, 0, n);
            count -= n;
        }
    }
}
