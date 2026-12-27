using System.Runtime.InteropServices;
using System.Text;

namespace TaDaMooInstaller;

/// <summary>The few Windows calls the launcher needs, so that nothing but the runtime is in the file: the list of processes with their parent and their program, the
/// Restart Manager (which says who holds a file) and a message box.</summary>
public static class Native
{
    // ---- processes
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct ProcessEntry
    {
        public uint dwSize, cntUsage, th32ProcessID;
        public IntPtr th32DefaultHeapID;
        public uint th32ModuleID, cntThreads, th32ParentProcessID;
        public int pcPriClassBase;
        public uint dwFlags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string szExeFile;
    }

    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool Process32FirstW(IntPtr snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool Process32NextW(IntPtr snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool QueryFullProcessImageNameW(IntPtr process, uint flags, StringBuilder name, ref uint size);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll")] static extern bool GetProcessTimes(IntPtr process, out long created, out long ended, out long kernel, out long user);

    public sealed record Proc(int Pid, int Parent, string Name, string Path, long Started = 0);

    /// <summary>Every process with its parent and, where Windows lets this program read it, the path of its program (empty otherwise).</summary>
    public static List<Proc> Processes()
    {
        var list = new List<Proc>();
        var snap = CreateToolhelp32Snapshot(0x2, 0);                      // TH32CS_SNAPPROCESS
        if (snap == IntPtr.Zero || snap == new IntPtr(-1)) return list;
        try
        {
            var e = new ProcessEntry { dwSize = (uint)Marshal.SizeOf<ProcessEntry>() };
            for (bool ok = Process32FirstW(snap, ref e); ok; ok = Process32NextW(snap, ref e))
                {
                var (path, started) = About(e.th32ProcessID);
                list.Add(new Proc((int)e.th32ProcessID, (int)e.th32ParentProcessID, e.szExeFile, path, started));
            }
        }
        finally { CloseHandle(snap); }
        return list;
    }

    /// <summary>The path of the program and when it started (0: not readable).</summary>
    static (string Path, long Started) About(uint pid)
    {
        var h = OpenProcess(0x1000, false, pid);                          // PROCESS_QUERY_LIMITED_INFORMATION
        if (h == IntPtr.Zero) return ("", 0);
        try
        {
            long started = GetProcessTimes(h, out long created, out _, out _, out _) ? created : 0;
            var sb = new StringBuilder(1024);
            uint size = (uint)sb.Capacity;
            return (QueryFullProcessImageNameW(h, 0, sb, ref size) ? sb.ToString() : "", started);
        }
        finally { CloseHandle(h); }
    }

    // ---- who holds a file (Restart Manager)
    [StructLayout(LayoutKind.Sequential)] struct RmUniqueProcess { public int dwProcessId; public System.Runtime.InteropServices.ComTypes.FILETIME ProcessStartTime; }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct RmProcessInfo
    {
        public RmUniqueProcess Process;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string strAppName;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string strServiceShortName;
        public int ApplicationType, AppStatus, TSSessionId;
        [MarshalAs(UnmanagedType.Bool)] public bool bRestartable;
    }

    [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)] static extern int RmStartSession(out uint session, int flags, StringBuilder key);
    [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)] static extern int RmRegisterResources(uint session, uint files, string[] names, uint apps, IntPtr app, uint services, string[] svc);
    [DllImport("rstrtmgr.dll")] static extern int RmGetList(uint session, out uint needed, ref uint count, [In, Out] RmProcessInfo[] info, out uint reasons);
    [DllImport("rstrtmgr.dll")] static extern int RmEndSession(uint session);

    /// <summary>The processes that hold any of these files open: (pid, name).</summary>
    public static List<(int Pid, string Name)> Holders(IEnumerable<string> files)
    {
        var found = new List<(int, string)>();
        var names = files.ToArray();
        if (names.Length == 0) return found;
        var key = new StringBuilder(33);
        if (RmStartSession(out var session, 0, key) != 0) return found;
        try
        {
            if (RmRegisterResources(session, (uint)names.Length, names, 0, IntPtr.Zero, 0, Array.Empty<string>()) != 0) return found;
            uint needed = 0, count = 0;
            int r = RmGetList(session, out needed, ref count, null, out _);
            if (r == 234 && needed > 0)                                 // ERROR_MORE_DATA
            {
                var info = new RmProcessInfo[needed];
                count = needed;
                if (RmGetList(session, out _, ref count, info, out _) == 0)
                    for (int i = 0; i < count; i++) found.Add((info[i].Process.dwProcessId, info[i].strAppName));
            }
        }
        finally { RmEndSession(session); }
        return found;
    }

    // ---- a message
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int MessageBoxW(IntPtr owner, string text, string caption, uint type);

    /// <summary>Retry / Cancel. True for Retry.</summary>
    public static bool AskRetry(string text, string caption) => MessageBoxW(IntPtr.Zero, text, caption, 0x00000005 | 0x30) == 4;     // MB_RETRYCANCEL | MB_ICONWARNING
    public static void Say(string text, string caption) => MessageBoxW(IntPtr.Zero, text, caption, 0x30);
}
