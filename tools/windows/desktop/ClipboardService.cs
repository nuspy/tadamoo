// The clipboard history (python -m voice.clipboard_service): a small program of its own, with no models and no server, so it stays on while
// TaDaMoo and the voice are off. It runs in a job object held by the app that started it (kill on close): it ends with that app, or with Stop.
// The program keeps one copy only, so two apps starting it never take the keys twice.
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;

namespace TaDaMooDesktop;

sealed class ClipboardService
{
    readonly string root;
    readonly VoiceService voice;                                // the interpreter is the voice service's
    readonly object gate = new(), logGate = new();
    Process proc;
    IntPtr job = IntPtr.Zero;

    public ClipboardService(string root, VoiceService voice) { this.root = root; this.voice = voice; }

    string LogFile => Path.Combine(root, "logs", "clipboard.log");

    public bool Running { get { lock (gate) return proc != null && !proc.HasExited; } }

    // the name the program holds while it runs (voice/clipboard_service.py), so a copy started by another app is seen too
    const string MutexName = "Local\\TaDaMooClipboardHistory";
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr OpenMutexW(uint access, bool inherit, string name);

    /// <summary>Whether the program runs now, started by this app or by another one.</summary>
    public bool RunsAnywhere()
    {
        if (Running) return true;
        IntPtr h = OpenMutexW(0x00100000, false, MutexName);        // SYNCHRONIZE
        if (h == IntPtr.Zero) return false;
        VoiceService.CloseHandle(h);
        return true;
    }

    /// <summary>Starts it and checks that it is still there after it had time to take its keys: a missing Python or a crash on start is told, not left silent.</summary>
    public bool StartAndCheck()
    {
        if (!Start()) return false;
        for (int i = 0; i < 12; i++)
        {
            Thread.Sleep(250);
            if (!RunsAnywhere()) { Log("not running 3 seconds after the start"); return false; }
        }
        return true;
    }

    public bool Start()
    {
        lock (gate)
        {
            if (proc != null && !proc.HasExited) return true;
            var py = voice.Python();
            if (py.exe == null) { Log("not started: no Python found"); return false; }
            var psi = new ProcessStartInfo(py.exe) { WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                                             StandardOutputEncoding = System.Text.Encoding.UTF8, StandardErrorEncoding = System.Text.Encoding.UTF8 };
            foreach (var a in py.prefix) psi.ArgumentList.Add(a);
            psi.ArgumentList.Add("-m");
            psi.ArgumentList.Add("voice.clipboard_service");
            psi.Environment["PYTHONUTF8"] = "1";
            psi.Environment["PYTHONUNBUFFERED"] = "1";
            psi.Environment.Remove("VIRTUAL_ENV");
            var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
            p.OutputDataReceived += (_, e) => { if (e.Data != null) Log("out: " + e.Data); };
            p.ErrorDataReceived += (_, e) => { if (e.Data != null) Log("err: " + e.Data); };
            IntPtr j = VoiceService.MakeJob();
            try
            {
                p.Start();
                if (!VoiceService.AssignProcessToJobObject(j, p.Handle))
                {
                    int err = Marshal.GetLastWin32Error();
                    try { p.Kill(true); } catch { }
                    throw new Win32Exception(err, "AssignProcessToJobObject");
                }
            }
            catch (Exception e) { VoiceService.CloseHandle(j); Log($"not started: {e.Message}"); return false; }
            proc = p; job = j;
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            Log($"started pid {p.Id} ({py.exe})");
            return true;
        }
    }

    public void Stop()
    {
        Process p; IntPtr j;
        lock (gate) { p = proc; j = job; proc = null; job = IntPtr.Zero; }
        if (j != IntPtr.Zero) VoiceService.CloseHandle(j);     // KILL_ON_JOB_CLOSE ends it
        if (p == null) return;
        try { if (!p.WaitForExit(3000)) p.Kill(true); } catch { }
        p.Dispose();
        Log("stopped");
    }

    void Log(string text)
    {
        try
        {
            lock (logGate)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(LogFile));
                File.AppendAllText(LogFile, $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {text}{Environment.NewLine}");
            }
        }
        catch { }
    }
}
