// What the tray icon talks to: the supervisor on its named pipe (start, stop, restart, autostart, status) and the TaDaMoo server on
// this PC over HTTP (its health, the providers, the models, load and unload). The port and the API key come from the config file of
// the folder the supervisor runs; the control token, when the server has one, from the data folder.
using System.IO.Pipes;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using TaDaMooDesktop;

namespace TaDaMooTray;

sealed class Server
{
    const string PipeName = "tadamoo-supervisor", ControlHeader = "X-Tadamoo-Control";
    public readonly string Root;
    public int Port { get; private set; } = 7232;
    string apiKey = "";
    readonly HttpClient http = new(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(60) };

    public Server()
    {
        Root = FindRoot(AppContext.BaseDirectory);
        ReadConfig();
    }

    static string FindRoot(string from)
    {
        for (var d = new DirectoryInfo(from); d != null; d = d.Parent)
            if (File.Exists(Path.Combine(d.FullName, "Avvia-TaDaMoo.ps1"))) return d.FullName;
        return from;
    }

    public void ReadConfig()
    {
        try
        {
            var sup = Path.Combine(VoiceService.DataDir(), "supervisor.json");
            if (File.Exists(sup) && JsonNode.Parse(File.ReadAllText(sup)) is JsonObject o && o["port"] is JsonValue p && p.TryGetValue(out int pi) && pi > 0) Port = pi;
            var cfg = Path.Combine(Root, "tadamoo_config.json");
            if (File.Exists(cfg) && JsonNode.Parse(File.ReadAllText(cfg))?["server"] is JsonObject s)
            {
                if (s["port"] is JsonValue sp && sp.TryGetValue(out int spi) && spi > 0 && !File.Exists(sup)) Port = spi;
                apiKey = s["api-key"] is JsonValue k && k.TryGetValue(out string ks) ? ks : "";
            }
        }
        catch (Exception) { }
    }

    // ------------------------------------------------------------------ the supervisor
    /// <summary>One command to the supervisor; null when it does not answer (not installed or not running).</summary>
    public JsonObject Supervisor(JsonObject req, int timeoutMs = 8000)
    {
        try
        {
            using var client = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut);
            client.Connect(Math.Min(timeoutMs, 1500));
            var bytes = Encoding.UTF8.GetBytes(req.ToJsonString() + "\n");
            client.Write(bytes, 0, bytes.Length);
            client.Flush();
            using var cts = new CancellationTokenSource(timeoutMs);
            var line = new StreamReader(client, Encoding.UTF8).ReadLineAsync(cts.Token).AsTask().GetAwaiter().GetResult();
            return JsonNode.Parse(line ?? "{}") as JsonObject;
        }
        catch (Exception) { return null; }
    }

    public JsonObject Command(string cmd, int timeoutMs = 90000) => Supervisor(new JsonObject { ["cmd"] = cmd }, timeoutMs);

    // ------------------------------------------------------------------ the server
    string Base => $"http://127.0.0.1:{Port}";

    HttpRequestMessage Request(HttpMethod method, string path, object body)
    {
        var req = new HttpRequestMessage(method, Base + path);
        if (apiKey.Length > 0) req.Headers.TryAddWithoutValidation("Authorization", "Bearer " + apiKey);
        var token = Path.Combine(VoiceService.DataDir(), $"control-{Port}.token");
        if (path.StartsWith("/api/control/") && File.Exists(token))
            try { req.Headers.TryAddWithoutValidation(ControlHeader, File.ReadAllText(token).Trim()); } catch (Exception) { }
        if (body != null) req.Content = new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json");
        return req;
    }

    /// <summary>The answer's JSON, or null when the server does not answer or answers with an error (`error` then holds the reason).</summary>
    public async Task<JsonElement?> Call(HttpMethod method, string path, object body = null, int timeoutS = 10)
    {
        LastError = "";
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(timeoutS));
            using var r = await http.SendAsync(Request(method, path, body), cts.Token);
            var text = await r.Content.ReadAsStringAsync(cts.Token);
            JsonElement? json = null;
            try { json = JsonDocument.Parse(text.Length > 0 ? text : "{}").RootElement.Clone(); } catch (JsonException) { }
            if (r.IsSuccessStatusCode) return json;
            LastError = json is JsonElement e && e.TryGetProperty("error", out var err)
                ? (err.ValueKind == JsonValueKind.Object && err.TryGetProperty("message", out var m) ? m.GetString() : err.ToString()) : $"HTTP {(int)r.StatusCode}";
            return null;
        }
        catch (Exception e) { LastError = e.Message; return null; }
    }

    public string LastError { get; private set; } = "";

    public Task<JsonElement?> Health() => Call(HttpMethod.Get, "/health", null, 3);

    /// <summary>The server answers, started first through the supervisor when it is off; false after `waitS` seconds without an answer.</summary>
    public async Task<bool> EnsureOn(int waitS = 180)
    {
        if (await Health() != null) return true;
        if (Command("start", 10000) == null) { LastError = Tr.T("il gestore non risponde", "the supervisor does not answer"); return false; }
        var end = DateTime.UtcNow.AddSeconds(waitS);
        while (DateTime.UtcNow < end)
        {
            await Task.Delay(1500);
            if (await Health() != null) return true;
        }
        LastError = Tr.T("il server non ha risposto in tempo", "the server did not answer in time");
        return false;
    }
}
