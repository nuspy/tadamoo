// The supervisor's command channel: \\.\pipe\tadamoo-supervisor, one JSON line in, one JSON line out, then the pipe closes; each call is
// served on its own thread. Only the account the supervisor runs as and SYSTEM may open it.
using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.Json.Nodes;

namespace TaDaMooSupervisor;

public sealed class Pipe
{
    // TADAMOO_SUPERVISOR_PIPE names a channel of its own (a test of the supervisor, which must not reach the one that runs the server); without it the channel is the usual one
    public static string Name => Environment.GetEnvironmentVariable("TADAMOO_SUPERVISOR_PIPE") is { Length: > 0 } n ? "tadamoo-supervisor-" + n : "tadamoo-supervisor";
    readonly Supervisor sup;
    readonly Log log;

    public Pipe(Supervisor sup, Log log) { this.sup = sup; this.log = log; }

    public void Start(CancellationToken stop) => new Thread(() => Loop(stop)) { IsBackground = true, Name = "supervisor-pipe" }.Start();

    static PipeSecurity Security()
    {
        var s = new PipeSecurity();
        s.AddAccessRule(new PipeAccessRule(WindowsIdentity.GetCurrent().User, PipeAccessRights.FullControl, AccessControlType.Allow));
        s.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null), PipeAccessRights.FullControl, AccessControlType.Allow));
        return s;
    }

    void Loop(CancellationToken stop)
    {
        while (!stop.IsCancellationRequested)
        {
            NamedPipeServerStream server = null;
            try
            {
                server = NamedPipeServerStreamAcl.Create(Name, PipeDirection.InOut, NamedPipeServerStream.MaxAllowedServerInstances,
                                                         PipeTransmissionMode.Byte, PipeOptions.Asynchronous, 4096, 4096, Security());
                server.WaitForConnectionAsync(stop).GetAwaiter().GetResult();
                var connected = server;
                server = null;
                new Thread(() => Serve(connected)) { IsBackground = true, Name = "supervisor-pipe-call" }.Start();   // a long run does not hold the others
            }
            catch (OperationCanceledException) { server?.Dispose(); return; }
            catch (Exception e) { server?.Dispose(); log.Write($"pipe: {e.Message}"); Thread.Sleep(200); }
        }
    }

    void Serve(NamedPipeServerStream server)
    {
        using (server)
        {
            try
            {
                var reader = new StreamReader(server, Encoding.UTF8, false, 4096, true);
                var line = reader.ReadLine();
                JsonObject answer;
                try
                {
                    answer = JsonNode.Parse(line ?? "") is JsonObject req ? sup.Handle(req) : new JsonObject { ["error"] = "send one JSON object" };
                }
                catch (Exception e) { answer = new JsonObject { ["error"] = e.Message }; }
                var bytes = Encoding.UTF8.GetBytes(answer.ToJsonString() + "\n");
                server.Write(bytes, 0, bytes.Length);
                server.Flush();
                server.WaitForPipeDrain();
            }
            catch (Exception e) { log.Write($"pipe: {e.Message}"); }
        }
    }

    /// <summary>One command to the running supervisor; its answer.</summary>
    public static JsonObject Ask(JsonObject req, int timeoutMs = 10000)
    {
        using var client = new NamedPipeClientStream(".", Name, PipeDirection.InOut);
        client.Connect(Math.Min(timeoutMs, 5000));
        var bytes = Encoding.UTF8.GetBytes(req.ToJsonString() + "\n");
        client.Write(bytes, 0, bytes.Length);
        client.Flush();
        using var cts = new CancellationTokenSource(timeoutMs);
        var reader = new StreamReader(client, Encoding.UTF8);
        var line = reader.ReadLineAsync(cts.Token).AsTask().GetAwaiter().GetResult();
        return JsonNode.Parse(line ?? "{}") as JsonObject ?? new JsonObject { ["error"] = "empty answer" };
    }
}
