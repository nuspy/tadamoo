// The phone line's own Bluetooth radio. Bumble drives a radio directly over USB, so that radio leaves Windows' Bluetooth
// stack and runs on WinUSB. The driver is Windows' own winusb.inf, installed on the radio the way Device Manager's
// "Have Disk" does it: no INF of ours, so nothing to sign and no certificate to add. Giving the radio back removes its
// device node and rescans, and Windows picks its Bluetooth driver again.
using System.ComponentModel;
using System.Runtime.InteropServices;

namespace TaDaMooSetup;

public static class BluetoothRadio
{
    /// <summary>The radios the phone line loads firmware on (voice/callbridge/bt_intel.py, USB_PRODUCTS), by USB hardware id.</summary>
    public static readonly Dictionary<string, string> Supported = new(StringComparer.OrdinalIgnoreCase)
    {
        ["USB\\VID_8087&PID_0025"] = "Intel Wireless-AC 9260",
        ["USB\\VID_8087&PID_0026"] = "Intel Wi-Fi 6 AX201",
        ["USB\\VID_8087&PID_0029"] = "Intel Wi-Fi 6 AX200",
        ["USB\\VID_8087&PID_0032"] = "Intel Wi-Fi 6E AX210",
        ["USB\\VID_8087&PID_0033"] = "Intel Wi-Fi 6E AX211",
        ["USB\\VID_8087&PID_0035"] = "Intel Bluetooth (0035)",
        ["USB\\VID_8087&PID_0036"] = "Intel Wi-Fi 7 BE200",
        ["USB\\VID_8087&PID_0037"] = "Intel Bluetooth (0037)",
        ["USB\\VID_8087&PID_0038"] = "Intel Bluetooth (0038)",
        ["USB\\VID_8087&PID_0039"] = "Intel Bluetooth (0039)",
        ["USB\\VID_8087&PID_0040"] = "Intel Bluetooth (Lizard Peak 2)",
        ["USB\\VID_8087&PID_0043"] = "Intel Bluetooth (0043)",
        ["USB\\VID_8087&PID_0A2B"] = "Intel Wireless 8260/8265",
        ["USB\\VID_8087&PID_0AAA"] = "Intel Wireless-AC 9460/9560",
    };

    public sealed record Radio(string InstanceId, string Model, string Service, bool Working)
    {
        public bool OnWinUsb => string.Equals(Service, "WinUSB", StringComparison.OrdinalIgnoreCase);
        /// <summary>Windows' Bluetooth stack runs on it (driver loaded, no problem code).</summary>
        public bool WindowsUses => Working && string.Equals(Service, "BTHUSB", StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>The supported radios that are plugged in, whatever driver they have.</summary>
    public static List<Radio> Find()
    {
        var found = new List<Radio>();
        IntPtr set = SetupDiGetClassDevsW(IntPtr.Zero, "USB", IntPtr.Zero, DIGCF_ALLCLASSES | DIGCF_PRESENT);
        if (set == INVALID_HANDLE) throw new Win32Exception();
        try
        {
            var dev = new SP_DEVINFO_DATA { cbSize = Marshal.SizeOf<SP_DEVINFO_DATA>() };
            for (uint i = 0; SetupDiEnumDeviceInfo(set, i, ref dev); i++)
            {
                string model = null;
                foreach (var id in MultiString(set, ref dev, SPDRP_HARDWAREID))
                    foreach (var kv in Supported)
                        if (id.StartsWith(kv.Key, StringComparison.OrdinalIgnoreCase) && (id.Length == kv.Key.Length || id[kv.Key.Length] == '&'))
                            model = kv.Value;
                if (model == null) continue;
                bool working = CM_Get_DevNode_Status(out uint status, out uint problem, dev.DevInst, 0) == 0
                               && (status & DN_STARTED) != 0 && problem == 0;
                found.Add(new Radio(InstanceId(set, ref dev), model, Text(set, ref dev, SPDRP_SERVICE) ?? "", working));
            }
        }
        finally { SetupDiDestroyDeviceInfoList(set); }
        return found;
    }

    /// <summary>The driver nodes winusb.inf offers for this device (nothing is changed).</summary>
    public static List<string> WinUsbChoices(string instanceId)
    {
        var names = new List<string>();
        WithWinUsbList(instanceId, false, (set, dev) =>
        {
            var drv = NewDriverInfo();
            for (uint i = 0; SetupDiEnumDriverInfoW(set, ref dev, SPDIT_CLASSDRIVER, i, ref drv); i++)
                names.Add($"{drv.Description} ({drv.ProviderName})");
            return true;
        });
        return names;
    }

    /// <summary>Puts WinUSB on the radio. Returns whether Windows asks for a restart to finish.</summary>
    public static bool UseWinUsb(string instanceId, Action<string> log)
    {
        bool reboot = false;
        WithWinUsbList(instanceId, true, (set, dev) =>
        {
            var drv = NewDriverInfo();
            if (!SetupDiEnumDriverInfoW(set, ref dev, SPDIT_CLASSDRIVER, 0, ref drv))
                throw new InvalidOperationException("winusb.inf offers no driver for " + instanceId);
            log?.Invoke($"driver: {drv.Description} ({drv.ProviderName})");
            if (!SetupDiSetSelectedDriverW(set, ref dev, ref drv)) throw new Win32Exception();
            if (!DiInstallDevice(IntPtr.Zero, set, ref dev, ref drv, 0, out reboot)) throw new Win32Exception();
            return true;
        });
        log?.Invoke(reboot ? "installed, Windows asks for a restart" : "installed");
        return reboot;
    }

    /// <summary>Gives the radio back to Windows: removes its device node and rescans, so its own driver comes back.</summary>
    public static void GiveBack(string instanceId)
    {
        if (CM_Locate_DevNodeW(out uint node, instanceId, 0) != 0) throw new InvalidOperationException("device not found: " + instanceId);
        var cr = CM_Query_And_Remove_SubTreeW(node, out _, null, 0, CM_REMOVE_NO_RESTART);
        if (cr != 0) throw new InvalidOperationException($"remove failed (CONFIGRET {cr})");
        var set = SetupDiCreateDeviceInfoList(IntPtr.Zero, IntPtr.Zero);
        try
        {
            var dev = new SP_DEVINFO_DATA { cbSize = Marshal.SizeOf<SP_DEVINFO_DATA>() };
            if (SetupDiOpenDeviceInfoW(set, instanceId, IntPtr.Zero, 0, ref dev)) SetupDiRemoveDevice(set, ref dev);
        }
        finally { SetupDiDestroyDeviceInfoList(set); }
        if (CM_Locate_DevNodeW(out uint root, null, 0) == 0) CM_Reenumerate_DevNode(root, CM_REENUMERATE_SYNCHRONOUS);
    }

    // The device's driver list built from winusb.inf alone. The list only holds drivers of the device's own class, so
    // moveClass first moves the device to the USBDevice class, as Device Manager does when a driver of another class is picked.
    static void WithWinUsbList(string instanceId, bool moveClass, Func<IntPtr, SP_DEVINFO_DATA, bool> body)
    {
        var usbDevice = new Guid("88BAE032-5A81-49F0-BC3D-A4FF138216D6");
        IntPtr set = SetupDiCreateDeviceInfoList(IntPtr.Zero, IntPtr.Zero);
        if (set == INVALID_HANDLE) throw new Win32Exception();
        try
        {
            var dev = new SP_DEVINFO_DATA { cbSize = Marshal.SizeOf<SP_DEVINFO_DATA>() };
            if (!SetupDiOpenDeviceInfoW(set, instanceId, IntPtr.Zero, 0, ref dev)) throw new Win32Exception();
            var p = new SP_DEVINSTALL_PARAMS { cbSize = Marshal.SizeOf<SP_DEVINSTALL_PARAMS>() };
            if (!SetupDiGetDeviceInstallParamsW(set, ref dev, ref p)) throw new Win32Exception();
            p.DriverPath = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "INF", "winusb.inf");
            p.Flags |= DI_ENUMSINGLEINF;
            p.FlagsEx |= DI_FLAGSEX_ALLOWEXCLUDEDDRVS;
            if (!SetupDiSetDeviceInstallParamsW(set, ref dev, ref p)) throw new Win32Exception();
            if (moveClass)
            {
                var guid = System.Text.Encoding.Unicode.GetBytes(usbDevice.ToString("B").ToUpperInvariant() + "\0");
                if (!SetupDiSetDeviceRegistryPropertyW(set, ref dev, SPDRP_CLASSGUID, guid, guid.Length)) throw new Win32Exception();
            }
            if (!SetupDiBuildDriverInfoList(set, ref dev, SPDIT_CLASSDRIVER)) throw new Win32Exception();
            body(set, dev);
        }
        finally { SetupDiDestroyDeviceInfoList(set); }
    }

    static SP_DRVINFO_DATA NewDriverInfo() => new() { cbSize = Marshal.SizeOf<SP_DRVINFO_DATA>() };

    static string InstanceId(IntPtr set, ref SP_DEVINFO_DATA dev)
    {
        var buf = new char[512];
        return SetupDiGetDeviceInstanceIdW(set, ref dev, buf, buf.Length, out int n) ? new string(buf, 0, Math.Max(0, n - 1)) : "";
    }

    static string Text(IntPtr set, ref SP_DEVINFO_DATA dev, uint prop)
    {
        var s = MultiString(set, ref dev, prop);
        return s.Count > 0 ? s[0] : null;
    }

    static List<string> MultiString(IntPtr set, ref SP_DEVINFO_DATA dev, uint prop)
    {
        var buf = new byte[4096];
        if (!SetupDiGetDeviceRegistryPropertyW(set, ref dev, prop, out _, buf, buf.Length, out int n)) return new List<string>();
        return System.Text.Encoding.Unicode.GetString(buf, 0, n).Split('\0', StringSplitOptions.RemoveEmptyEntries).ToList();
    }

    // ------------------------------------------------------------------ SetupAPI / CfgMgr32
    const uint DIGCF_PRESENT = 0x2, DIGCF_ALLCLASSES = 0x4;
    const uint SPDRP_HARDWAREID = 0x1, SPDRP_SERVICE = 0x4, SPDRP_CLASSGUID = 0x8;
    const uint SPDIT_CLASSDRIVER = 0x1;
    const uint DI_ENUMSINGLEINF = 0x00010000, DI_FLAGSEX_ALLOWEXCLUDEDDRVS = 0x00000800;
    const uint DN_STARTED = 0x8;
    const uint CM_REMOVE_NO_RESTART = 0x2, CM_REENUMERATE_SYNCHRONOUS = 0x1;
    static readonly IntPtr INVALID_HANDLE = new(-1);

    [StructLayout(LayoutKind.Sequential)]
    struct SP_DEVINFO_DATA { public int cbSize; public Guid ClassGuid; public uint DevInst; public IntPtr Reserved; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct SP_DEVINSTALL_PARAMS
    {
        public int cbSize; public uint Flags; public uint FlagsEx; public IntPtr hwndParent; public IntPtr InstallMsgHandler;
        public IntPtr InstallMsgHandlerContext; public IntPtr FileQueue; public UIntPtr ClassInstallReserved; public uint Reserved;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string DriverPath;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct SP_DRVINFO_DATA
    {
        public int cbSize; public uint DriverType; public UIntPtr Reserved;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string Description;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string MfgName;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string ProviderName;
        public long DriverDate; public ulong DriverVersion;
    }

    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern IntPtr SetupDiGetClassDevsW(IntPtr classGuid, string enumerator, IntPtr hwnd, uint flags);
    [DllImport("setupapi.dll", SetLastError = true)] static extern IntPtr SetupDiCreateDeviceInfoList(IntPtr classGuid, IntPtr hwnd);
    [DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiDestroyDeviceInfoList(IntPtr set);
    [DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiEnumDeviceInfo(IntPtr set, uint index, ref SP_DEVINFO_DATA dev);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool SetupDiOpenDeviceInfoW(IntPtr set, string instanceId, IntPtr hwnd, uint flags, ref SP_DEVINFO_DATA dev);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool SetupDiGetDeviceInstanceIdW(IntPtr set, ref SP_DEVINFO_DATA dev, char[] buf, int size, out int required);
    [DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiGetDeviceRegistryPropertyW(IntPtr set, ref SP_DEVINFO_DATA dev, uint prop, out uint type, byte[] buf, int size, out int required);
    [DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiSetDeviceRegistryPropertyW(IntPtr set, ref SP_DEVINFO_DATA dev, uint prop, byte[] buf, int size);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool SetupDiGetDeviceInstallParamsW(IntPtr set, ref SP_DEVINFO_DATA dev, ref SP_DEVINSTALL_PARAMS p);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool SetupDiSetDeviceInstallParamsW(IntPtr set, ref SP_DEVINFO_DATA dev, ref SP_DEVINSTALL_PARAMS p);
    [DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiBuildDriverInfoList(IntPtr set, ref SP_DEVINFO_DATA dev, uint type);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool SetupDiEnumDriverInfoW(IntPtr set, ref SP_DEVINFO_DATA dev, uint type, uint index, ref SP_DRVINFO_DATA drv);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool SetupDiSetSelectedDriverW(IntPtr set, ref SP_DEVINFO_DATA dev, ref SP_DRVINFO_DATA drv);
    [DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiRemoveDevice(IntPtr set, ref SP_DEVINFO_DATA dev);
    [DllImport("newdev.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool DiInstallDevice(IntPtr hwnd, IntPtr set, ref SP_DEVINFO_DATA dev, ref SP_DRVINFO_DATA drv, uint flags, out bool needReboot);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Get_DevNode_Status(out uint status, out uint problem, uint devInst, uint flags);
    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)] static extern uint CM_Locate_DevNodeW(out uint devInst, string id, uint flags);
    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)] static extern uint CM_Query_And_Remove_SubTreeW(uint devInst, out int vetoType, char[] vetoName, int vetoLength, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Reenumerate_DevNode(uint devInst, uint flags);
}
