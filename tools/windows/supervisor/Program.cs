// TaDaMoo Supervisor: the Windows service that keeps the TaDaMoo server running, and the command line that talks to it.
//
//   TaDaMooSupervisor.exe --service        run as the Windows service (the service manager starts it so)
//   TaDaMooSupervisor.exe --console        the same in this console, for a test (Ctrl+C stops it and the server)
//   TaDaMooSupervisor.exe status|start|stop|restart|autostart on|off
//                                          one command to the running supervisor, its answer as JSON on stdout
//
// The commands travel on the named pipe \\.\pipe\tadamoo-supervisor (Pipe.cs), open to the account the supervisor runs as and to
// SYSTEM: the person's own programs (the tray icon, Settings > System, the terminal) need no administrator rights to use it. On the same
// pipe `run` and `cancel` are the elevated helper (Elevated.cs): a program started with the service's full rights, without UAC.
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;

namespace TaDaMooSupervisor;

public static class Program
{
    public const string ServiceName = "TaDaMooSupervisor";

    public static int Main(string[] args)
    {
        string first = args.Length > 0 ? args[0].ToLowerInvariant() : "";
        switch (first)
        {
            case "--service":
                return ServiceHost.Run();
            case "--console":
                return RunConsole();
            case "status": case "start": case "stop": case "restart":
                return Client(new JsonObject { ["cmd"] = first });
            case "autostart":
                if (args.Length < 2 || (args[1] != "on" && args[1] != "off")) return Usage();
                return Client(new JsonObject { ["cmd"] = "autostart", ["on"] = args[1] == "on" });
            default:
                return Usage();
        }
    }

    static int Usage()
    {
        Console.Error.WriteLine("usage: TaDaMooSupervisor.exe --service | --console | status | start | stop | restart | autostart on|off");
        return 2;
    }

    static int Client(JsonObject req)
    {
        try
        {
            Console.WriteLine(Pipe.Ask(req, 90000).ToJsonString());
            return 0;
        }
        catch (Exception e)
        {
            Console.WriteLine(new JsonObject { ["error"] = $"the supervisor does not answer: {e.Message}" }.ToJsonString());
            return 1;
        }
    }

    public static Supervisor Make(out Log log)
    {
        log = new Log(Path.Combine(Settings.DataDir, "supervisor", "supervisor.log"));
        return new Supervisor(Settings.Load(), log);
    }

    static int RunConsole()
    {
        var sup = Make(out var log);
        using var stop = new CancellationTokenSource();
        Console.CancelKeyPress += (_, e) => { e.Cancel = true; stop.Cancel(); };
        var pipe = new Pipe(sup, log);
        pipe.Start(stop.Token);
        sup.Run(stop.Token);
        return 0;
    }
}

/// <summary>The Windows service around the supervisor, with the service manager's own calls (no extra package).</summary>
static class ServiceHost
{
    const int SERVICE_WIN32_OWN_PROCESS = 0x10, SERVICE_RUNNING = 4, SERVICE_STOP_PENDING = 3, SERVICE_STOPPED = 1, SERVICE_START_PENDING = 2;
    const int SERVICE_ACCEPT_STOP = 1, SERVICE_ACCEPT_SHUTDOWN = 4, SERVICE_CONTROL_STOP = 1, SERVICE_CONTROL_SHUTDOWN = 5, SERVICE_CONTROL_INTERROGATE = 4;

    [StructLayout(LayoutKind.Sequential)]
    struct SERVICE_STATUS { public int Type, State, Accepted, ExitCode, SpecificExitCode, CheckPoint, WaitHint; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct SERVICE_TABLE_ENTRY { public string Name; public ServiceMain Proc; }

    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    delegate void ServiceMain(int argc, IntPtr argv);
    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    delegate int HandlerEx(int control, int eventType, IntPtr eventData, IntPtr context);

    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool StartServiceCtrlDispatcherW(SERVICE_TABLE_ENTRY[] table);
    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern IntPtr RegisterServiceCtrlHandlerExW(string name, HandlerEx handler, IntPtr context);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool SetServiceStatus(IntPtr handle, ref SERVICE_STATUS status);

    static IntPtr handle;
    static readonly CancellationTokenSource stop = new();
    static readonly ServiceMain main = ServiceMainProc;                   // kept alive: the service manager calls them from its own thread
    static readonly HandlerEx handler = Control;
    static SERVICE_STATUS status = new() { Type = SERVICE_WIN32_OWN_PROCESS };

    public static int Run()
    {
        var table = new[] { new SERVICE_TABLE_ENTRY { Name = Program.ServiceName, Proc = main }, new SERVICE_TABLE_ENTRY() };
        return StartServiceCtrlDispatcherW(table) ? 0 : Marshal.GetLastWin32Error();
    }

    static void Set(int state, int accepted = 0, int wait = 0)
    {
        status.State = state;
        status.Accepted = accepted;
        status.WaitHint = wait;
        status.CheckPoint = state is SERVICE_RUNNING or SERVICE_STOPPED ? 0 : status.CheckPoint + 1;
        SetServiceStatus(handle, ref status);
    }

    static void ServiceMainProc(int argc, IntPtr argv)
    {
        handle = RegisterServiceCtrlHandlerExW(Program.ServiceName, handler, IntPtr.Zero);
        Set(SERVICE_START_PENDING, 0, 10000);
        var sup = Program.Make(out var log);
        var pipe = new Pipe(sup, log);
        pipe.Start(stop.Token);
        Set(SERVICE_RUNNING, SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN);
        sup.Run(stop.Token);
        Set(SERVICE_STOPPED);
    }

    static int Control(int control, int eventType, IntPtr eventData, IntPtr context)
    {
        if (control is SERVICE_CONTROL_STOP or SERVICE_CONTROL_SHUTDOWN)
        {
            Set(SERVICE_STOP_PENDING, 0, 90000);                // the server unloads its model before its processes end
            stop.Cancel();
        }
        else if (control == SERVICE_CONTROL_INTERROGATE)
            SetServiceStatus(handle, ref status);
        return 0;
    }
}
