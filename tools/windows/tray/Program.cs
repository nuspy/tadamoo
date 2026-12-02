// TaDaMooTray.exe: the one TaDaMoo icon in the tray. It starts at the person's login (the Run key of the user), talks to the supervisor
// service for the server's own commands and to the server for the model and the provider, and runs the voice service, which needs the
// person's session for the microphone and the speakers. One instance per session; the TaDaMoo window (TaDaMoo.exe) has no icon of its
// own while this one runs.
//
//   TaDaMooTray.exe                the icon
//   TaDaMooTray.exe --no-register  the icon, without writing itself in the Run key (a test)
using Microsoft.Win32;
using TaDaMooDesktop;

namespace TaDaMooTray;

static class Program
{
    public const string MutexName = @"Local\TaDaMoo.Tray";
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run", RunName = "TaDaMooTray";

    [STAThread]
    static int Main(string[] args)
    {
        using var mutex = new Mutex(true, MutexName, out bool first);
        if (!first) return 0;                                   // already in the tray
        Tr.Init(null);
        if (!args.Contains("--no-register")) Register();
        ApplicationConfiguration.Initialize();
        Application.Run(new TrayApp());
        return 0;
    }

    /// <summary>The icon starts with the person's login: the user's own Run key, no administrator rights.</summary>
    static void Register()
    {
        try
        {
            using var key = Registry.CurrentUser.CreateSubKey(RunKey);
            var want = $"\"{Environment.ProcessPath}\"";
            if (!string.Equals(key.GetValue(RunName) as string, want, StringComparison.OrdinalIgnoreCase)) key.SetValue(RunName, want);
        }
        catch (Exception) { }
    }
}
