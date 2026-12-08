// The window's side of the TaDaMoo supervisor (tools/windows/supervisor): one command on its named pipe, and whether the tray program
// (tools/windows/tray), which then owns the icon and the voice service, is running in this session.
using System.IO.Pipes;
using System.Text;
using System.Text.Json.Nodes;

namespace TaDaMooDesktop;

static class Supervisor
{
    const string PipeName = "tadamoo-supervisor", TrayMutex = @"Local\TaDaMoo.Tray";

    /// <summary>The supervisor's answer to `cmd`, or null when it is not installed or does not answer.</summary>
    public static JsonObject Ask(string cmd, int timeoutMs = 10000, JsonObject extra = null)
    {
        try
        {
            using var client = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut);
            client.Connect(1500);
            var req = new JsonObject { ["cmd"] = cmd };
            if (extra != null) foreach (var (k, v) in extra) req[k] = v?.DeepClone();
            var bytes = Encoding.UTF8.GetBytes(req.ToJsonString() + "\n");
            client.Write(bytes, 0, bytes.Length);
            client.Flush();
            using var cts = new CancellationTokenSource(timeoutMs);
            var line = new StreamReader(client, Encoding.UTF8).ReadLineAsync(cts.Token).AsTask().GetAwaiter().GetResult();
            return JsonNode.Parse(line ?? "{}") as JsonObject;
        }
        catch (Exception) { return null; }
    }

    public static bool TrayRunning()
    {
        if (!Mutex.TryOpenExisting(TrayMutex, out var m)) return false;
        m.Dispose();
        return true;
    }
}
