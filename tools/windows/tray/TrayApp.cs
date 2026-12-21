// The tray icon and its menu. A snapshot of the supervisor, the server's health, the providers and the models is read every few seconds
// in the background; the menu is drawn from it when it opens. Every command but the two Turn off starts TaDaMoo first when it is off.
// Dictation and the clipboard history live without TaDaMoo: each has its own switch here and starts with the icon when it is on.
//
// The model and the provider:
//   Load the Machine Default / Load <model>   the local model loads and becomes the primary provider
//   Unload and go back to <cloud>             the models unload, the engines stop, the cloud provider used before is primary again
//   Primary provider                          any provider of Models > Providers, or the local engine
// With a cloud primary and a local model loaded, a window asks once whether to unload it and stop the engine.
using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using TaDaMooDesktop;

namespace TaDaMooTray;

sealed class TrayApp : ApplicationContext
{
    const int PollMs = 5000;
    readonly Server server = new();
    readonly VoiceService voice;
    readonly ClipboardService clip;
    readonly NotifyIcon icon;
    readonly ContextMenuStrip menu = new();
    readonly System.Windows.Forms.Timer timer = new() { Interval = PollMs };
    readonly string statePath = Path.Combine(VoiceService.DataDir(), "tray.json");

    // the snapshot, written by the background read and read by the menu
    JsonObject sup;                 // the supervisor's status, null when it does not answer
    JsonElement? health, llm;
    List<(string name, string path)> models = new();
    List<(string id, string name, string engine)> sttModels = new();        // the speech recognition models of the catalog, and the one in use
    string sttCurrent = "";
    DateTime modelsAt = DateTime.MinValue, sttAt = DateTime.MinValue;
    string lastState = "", asked = "";
    bool reading, busy;

    public TrayApp()
    {
        voice = new VoiceService(server.Root, () => server.Port);
        clip = new ClipboardService(server.Root, voice);
        icon = new NotifyIcon { Icon = LoadIcon(), Text = "TaDaMoo", ContextMenuStrip = menu, Visible = true };
        icon.MouseClick += (_, e) => { if (e.Button == MouseButtons.Left) OpenWindow(); };     // a click opens the window alone: no model loads for it
        menu.Opening += (_, e) => { Build(); e.Cancel = false; };
        timer.Tick += (_, _) => _ = Refresh();
        timer.Start();
        // dictation and the clipboard history live without TaDaMoo: each starts with the icon when it is on (the voice service holds the speech to text)
        if (VoiceService.DictationOn()) _ = Task.Run(voice.Start);       // a missing Python is only a line in its log
        if (TakeBackClipboard() || ClipboardOn) _ = Task.Run(StartClipboard);
        _ = Refresh();
    }

    static Icon LoadIcon()
    {
        using var s = typeof(TrayApp).Assembly.GetManifestResourceStream("TaDaMooTray.tadamoo.ico");
        return s != null ? new Icon(s) : SystemIcons.Application;
    }

    // ------------------------------------------------------------------ the snapshot
    async Task Refresh()
    {
        if (reading) return;
        reading = true;
        try
        {
            server.ReadConfig();
            var s = await Task.Run(() => server.Command("status", 4000));
            var h = await server.Health();
            JsonElement? l = h != null ? await server.Call(HttpMethod.Get, "/api/llm") : null;
            if (h != null && DateTime.UtcNow - modelsAt > TimeSpan.FromMinutes(1))
            {
                var m = await server.Call(HttpMethod.Get, "/api/models", null, 20);
                if (m is JsonElement me && me.TryGetProperty("models", out var list))
                {
                    models = list.EnumerateArray().Where(x => Str(x, "role") == "model" && Str(x, "status") == "ready").Select(x => (Str(x, "name"), Str(x, "path"))).ToList();
                    modelsAt = DateTime.UtcNow;
                }
            }
            if (h != null && DateTime.UtcNow - sttAt > TimeSpan.FromMinutes(1)) await ReadStt();
            sup = s; health = h; llm = l ?? StoredProviders();
            if (l != null) RememberCloud();
            Notice();
            icon.Text = Clip("TaDaMoo: " + StateText());
            await AskToUnload();
        }
        finally { reading = false; }
    }

    /// <summary>The speech recognition models and the one chosen, read when the model list is (about once a minute).</summary>
    async Task ReadStt()
    {
        var m = await server.Call(HttpMethod.Get, "/api/voice/models", null, 20);
        var f = await server.Call(HttpMethod.Get, "/api/voice/functions", null, 20);
        if (m is JsonElement me && me.TryGetProperty("services", out var services))
            foreach (var s in services.EnumerateArray().Where(x => Str(x, "id") == "stt"))
                if (s.TryGetProperty("models", out var list))
                    sttModels = list.EnumerateArray().Where(x => !(x.TryGetProperty("selectable", out var sel) && sel.ValueKind == JsonValueKind.False))
                        .Select(x => (Str(x, "id"), Str(x, "name"), Str(x, "engine"))).ToList();
        if (f is JsonElement fe && fe.TryGetProperty("functions", out var funcs))
            foreach (var x in funcs.EnumerateArray().Where(x => Str(x, "id") == "stt")) sttCurrent = Str(x, "model");
        sttAt = DateTime.UtcNow;
    }

    /// <summary>With the server off, the providers as the file keeps them (id and name only), so the menu offers them all.</summary>
    static JsonElement? StoredProviders()
    {
        try
        {
            var f = Path.Combine(VoiceService.DataDir(), "llm_providers.json");
            if (!File.Exists(f)) return null;
            var d = JsonNode.Parse(File.ReadAllText(f));
            var list = new JsonArray();
            foreach (var p in d?["providers"] as JsonArray ?? new JsonArray())
            {
                if (p?["id"] is not JsonValue iv || !iv.TryGetValue(out string id) || p["judge_only"] is JsonValue j && j.TryGetValue(out bool jo) && jo) continue;
                var name = p["name"] is JsonValue nv && nv.TryGetValue(out string n) && n.Length > 0 ? n : id;
                list.Add(new JsonObject { ["id"] = id, ["name"] = name });
            }
            var primary = d?["primary"] is JsonValue pv && pv.TryGetValue(out string ps) ? ps : "";
            return JsonSerializer.SerializeToElement(new JsonObject { ["providers"] = list, ["primary"] = new JsonObject { ["id"] = primary } });
        }
        catch (Exception) { return null; }
    }

    static string Str(JsonElement e, string name) => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : "";
    static bool Flag(JsonElement? e, string name) => e is JsonElement x && x.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.True;
    static string Clip(string t) => t.Length > 63 ? t[..62] + "…" : t;

    string PrimaryId => llm is JsonElement l && l.TryGetProperty("primary", out var p) ? Str(p, "id") : null;

    IEnumerable<JsonElement> Providers => llm is JsonElement l && l.TryGetProperty("providers", out var ps)
        ? ps.EnumerateArray().Where(p => !(p.TryGetProperty("judge_only", out var j) && j.ValueKind == JsonValueKind.True)) : Enumerable.Empty<JsonElement>();

    bool IsCloud(string id) => !string.IsNullOrEmpty(id) && Providers.Any(p => Str(p, "id") == id && !(p.TryGetProperty("is_local", out var l) && l.ValueKind == JsonValueKind.True));
    string NameOf(string id) => string.IsNullOrEmpty(id) ? Tr.T("motore locale", "local engine") : Providers.Where(p => Str(p, "id") == id).Select(p => Str(p, "name")).FirstOrDefault() ?? id;

    string StateText()
    {
        if (health is JsonElement h)
        {
            string model = Str(h, "model");
            string loaded = Flag(health, "loading") ? Tr.T($"carica {model}", $"loading {model}") : Flag(health, "loaded") ? Tr.T($"{model} caricato", $"{model} loaded") : Tr.T("nessun modello locale caricato", "no local model loaded");
            return Tr.T("acceso", "on") + " · " + loaded + (PrimaryId != null ? " · " + Tr.T("principale: ", "primary: ") + NameOf(PrimaryId) : "");
        }
        if (sup == null) return Tr.T("spento (il gestore non risponde)", "off (the supervisor does not answer)");
        return (sup["state"]?.GetValue<string>() ?? "") switch
        {
            "starting" or "running" => Tr.T("in avvio", "starting"),
            "fell" => Tr.T($"caduto, riparte tra {sup["next_start_s"]} s", $"fell, starting again in {sup["next_start_s"]} s"),
            "stopped_by_you" => Tr.T("spento da te", "turned off by you"),
            "off_at_start" => Tr.T("spento (avvio automatico no)", "off (no autostart)"),
            _ => Tr.T("spento", "off"),
        };
    }

    /// <summary>A balloon when the server falls, once per fall.</summary>
    void Notice()
    {
        string st = sup?["state"]?.GetValue<string>() ?? "";
        if (st == "fell" && lastState != "fell")
            icon.ShowBalloonTip(8000, "TaDaMoo", Tr.T($"TaDaMoo è caduto ({sup["why"]}): riparte da solo.", $"TaDaMoo fell ({sup["why"]}): it starts again by itself."), ToolTipIcon.Warning);
        lastState = st;
    }

    // ------------------------------------------------------------------ the cloud provider used before
    void RememberCloud()
    {
        var id = PrimaryId;
        if (IsCloud(id) && ReadState("last_cloud") != id) WriteState("last_cloud", id);
    }

    string LastCloud()
    {
        var kept = ReadState("last_cloud");
        if (IsCloud(kept)) return kept;
        return Providers.Select(p => Str(p, "id")).FirstOrDefault(IsCloud);
    }

    string ReadState(string key)
    {
        try { return File.Exists(statePath) && JsonNode.Parse(File.ReadAllText(statePath))?[key] is JsonValue v && v.TryGetValue(out string s) ? s : null; }
        catch (Exception) { return null; }
    }

    void WriteState(string key, string value)
    {
        try
        {
            var o = File.Exists(statePath) ? JsonNode.Parse(File.ReadAllText(statePath)) as JsonObject ?? new JsonObject() : new JsonObject();
            o[key] = value;
            Directory.CreateDirectory(Path.GetDirectoryName(statePath));
            File.WriteAllText(statePath, o.ToJsonString());
        }
        catch (Exception) { }
    }

    // ------------------------------------------------------------------ the menu
    void Build()
    {
        menu.Items.Clear();
        bool on = health != null, supOk = sup != null;
        menu.Items.Add(new ToolStripMenuItem("TaDaMoo: " + StateText()) { Enabled = false });
        var open = new ToolStripMenuItem(Tr.T("Apri TaDaMoo", "Open TaDaMoo"), null, (_, _) => OpenWindow()) { Font = new Font(menu.Font, FontStyle.Bold) };
        menu.Items.Add(open);
        menu.Items.Add(new ToolStripSeparator());
        if (!supOk) menu.Items.Add(new ToolStripMenuItem(Tr.T("Il gestore non è installato o non risponde", "The supervisor is not installed or does not answer")) { Enabled = false });
        bool running = sup?["running"]?.GetValue<bool>() ?? on;
        if (!running) menu.Items.Add(Item(Tr.T("Accendi", "Turn on"), supOk, () => Do(TurnOn)));
        // Turn off TaDaMoo: the server, the engine, the window and the voice of the personality; dictation and the clipboard history stay when on.
        // Turn off everything: those too. Either is offered while something of it runs.
        if (running || WindowOpen())
            menu.Items.Add(Item(Tr.T("Spegni TaDaMoo", "Turn TaDaMoo off"), supOk, () => Do(async () => { if (Ask(Tr.T("Spegnere TaDaMoo: server, motore, finestra e voce della personalità? Dettatura e appunti intelligenti restano accesi se lo sono.", "Turn TaDaMoo off: server, engine, window and the personality's voice? Dictation and the clipboard history stay on if they are."))) await Task.Run(() => TurnOff(false)); })));
        if (running || WindowOpen() || voice.State != VoiceState.Stopped || clip.Running)
            menu.Items.Add(Item(Tr.T("Spegni tutto", "Turn everything off"), true, () => Do(async () => { if (Ask(Tr.T("Spegnere tutto: TaDaMoo, servizio vocale con i suoi modelli, dettatura e appunti intelligenti? Resta acceso solo il gestore con questa icona, fino ad Accendi o al prossimo avvio del PC.", "Turn everything off: TaDaMoo, the voice service with its models, dictation and the clipboard history? Only the supervisor and this icon stay, until Turn on or the next start of the PC."))) await Task.Run(() => TurnOff(true)); })));
        if (running) menu.Items.Add(Item(Tr.T("Riavvia", "Restart"), supOk, () => Do(() => Task.Run(() => server.Command("restart")))));
        var auto = new ToolStripMenuItem(Tr.T("Avvio automatico con il PC", "Start with the PC")) { Checked = sup?["autostart"]?.GetValue<bool>() ?? false, Enabled = supOk };
        auto.Click += (_, _) => Do(() => { server.Supervisor(new JsonObject { ["cmd"] = "autostart", ["on"] = !auto.Checked }); return Task.CompletedTask; });
        menu.Items.Add(auto);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(ModelMenu());
        menu.Items.Add(PrimaryMenu());
        menu.Items.Add(SttMenu());
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(new ToolStripMenuItem(voice.StatusText) { Enabled = false });
        var dict = new ToolStripMenuItem(Tr.T("Dettatura (Alt+Spazio)", "Dictation (Alt+Space)")) { Checked = VoiceService.DictationOn() };
        dict.Click += (_, _) => Do(() => Task.Run(() => SetDictation(!dict.Checked)));
        menu.Items.Add(dict);
        var clipItem = new ToolStripMenuItem(Tr.T("Appunti intelligenti (Ctrl+Alt+frecce)", "Clipboard history (Ctrl+Alt+arrows)")) { Checked = clip.Running };
        clipItem.Click += (_, _) => Do(() => Task.Run(() => SetClipboard(!clipItem.Checked)));
        menu.Items.Add(clipItem);
        string stt = SttName();
        menu.Items.Add(Item(Tr.T("Riavvia il servizio vocale STT", "Restart the voice service STT") + (stt == "" ? "" : $" ({stt})"), true, RestartStt));
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(Item(Tr.T("Chiudi l'icona (TaDaMoo resta acceso)", "Close the icon (TaDaMoo stays on)"), true, Quit));
    }

    ToolStripMenuItem Item(string text, bool enabled, Action go) => new(text, null, (_, _) => go()) { Enabled = enabled && !busy };

    ToolStripMenuItem ModelMenu()
    {
        var m = new ToolStripMenuItem(Tr.T("Modello locale", "Local model"));
        m.DropDownItems.Add(Item(Tr.T("Carica il Machine Default e usalo come principale", "Load the Machine Default and make it the primary"), true, () => Load(null)));
        if (models.Count > 0) m.DropDownItems.Add(new ToolStripSeparator());
        foreach (var (name, path) in models)
            m.DropDownItems.Add(Item(Tr.T($"Carica {name}", $"Load {name}"), true, () => Load(path)));
        m.DropDownItems.Add(new ToolStripSeparator());
        var cloud = LastCloud();
        m.DropDownItems.Add(Item(cloud != null ? Tr.T($"Scarica i modelli e torna a {NameOf(cloud)}", $"Unload the models and go back to {NameOf(cloud)}")
                                               : Tr.T("Scarica i modelli e spegni i motori", "Unload the models and stop the engines"), true, () => UnloadAndBack()));
        return m;
    }

    ToolStripMenuItem SttMenu()
    {
        var m = new ToolStripMenuItem(Tr.T("Riconoscimento vocale (STT)", "Speech recognition (STT)"));
        if (sttModels.Count == 0) { m.DropDownItems.Add(new ToolStripMenuItem(Tr.T("(TaDaMoo è spento: si vede quando è acceso)", "(TaDaMoo is off: it shows when it is on)")) { Enabled = false }); return m; }
        string last = "";
        foreach (var (id, name, engine) in sttModels)
        {
            if (last != "" && engine != last) m.DropDownItems.Add(new ToolStripSeparator());
            last = engine;
            var it = Item(name, true, () => SetStt(id));
            it.Checked = id == sttCurrent;
            m.DropDownItems.Add(it);
        }
        return m;
    }

    void SetStt(string id) => Do(async () =>
    {
        if (!await server.EnsureOn()) { Say(server.LastError, true); return; }
        if (await server.Call(HttpMethod.Post, "/api/voice/select", new { service = "stt", model = id }) == null) { Say(server.LastError, true); return; }
        sttCurrent = id;
        Say(Tr.T("Riconoscimento vocale scelto. Per caricarlo: Riavvia il servizio vocale STT.", "Speech recognition chosen. To load it: Restart the voice service STT."));
    });

    string SttName()
    {
        string id = VoiceService.SelectedStt();
        if (id == "") return "";
        var found = sttModels.FirstOrDefault(x => x.id == id);
        return string.IsNullOrEmpty(found.name) ? id : found.name;
    }

    void RestartStt() => Do(async () =>
    {
        string why = await Task.Run(voice.RestartStt);
        Say(why == "" ? Tr.T("Riconoscimento vocale riavviato.", "Speech recognition restarted.") : why, why != "");
    });

    ToolStripMenuItem PrimaryMenu()
    {
        var m = new ToolStripMenuItem(Tr.T("Fornitore principale", "Primary provider"));
        var now = PrimaryId;
        var local = Item(Tr.T("Motore locale di questo PC", "This PC's local engine"), true, () => SetPrimary(""));
        local.Checked = now == "";
        m.DropDownItems.Add(local);
        foreach (var p in Providers)
        {
            var id = Str(p, "id");
            var it = Item(Str(p, "name"), true, () => SetPrimary(id));
            it.Checked = now == id;
            m.DropDownItems.Add(it);
        }
        if (health == null) m.DropDownItems.Add(new ToolStripMenuItem(Tr.T("(TaDaMoo è spento: si accende alla scelta)", "(TaDaMoo is off: it is turned on by the choice)")) { Enabled = false });
        return m;
    }

    // ------------------------------------------------------------------ the commands
    async void Do(Func<Task> go)
    {
        if (busy) return;
        busy = true;
        try { await go(); }
        catch (Exception e) { Say(e.Message, true); }
        finally { busy = false; await Refresh(); }
    }

    void Say(string text, bool bad = false) => icon.ShowBalloonTip(8000, "TaDaMoo", text, bad ? ToolTipIcon.Warning : ToolTipIcon.Info);

    bool Ask(string text) => MessageBox.Show(text, "TaDaMoo", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2, MessageBoxOptions.DefaultDesktopOnly) == DialogResult.Yes;

    void Load(string path) => Do(async () =>
    {
        if (!await server.EnsureOn()) { Say(server.LastError, true); return; }
        await Refresh();
        string before = PrimaryId;
        if (await server.Call(HttpMethod.Post, "/api/llm/primary", new { primary = "" }) == null) { Say(server.LastError, true); return; }
        var r = path == null ? await server.Call(HttpMethod.Post, "/api/loader/autoload", new { }, 60)
                             : await server.Call(HttpMethod.Post, "/api/loader/load", new { model = path }, 60);
        if (r == null)
        {
            string why = server.LastError;
            if (before != null) await server.Call(HttpMethod.Post, "/api/llm/primary", new { primary = before });   // the load did not start: the primary as it was
            Say(Tr.T($"Il modello non si carica: {why}", $"The model does not load: {why}"), true);
            return;
        }
        Say(Tr.T("Il modello locale si sta caricando ed è il fornitore principale.", "The local model is loading and is the primary provider."));
    });

    void UnloadAndBack() => Do(async () =>
    {
        if (!await server.EnsureOn()) { Say(server.LastError, true); return; }
        await Refresh();
        var cloud = LastCloud();
        if (cloud != null && await server.Call(HttpMethod.Post, "/api/llm/primary", new { primary = cloud }) == null) { Say(server.LastError, true); return; }
        if (await server.Call(HttpMethod.Post, "/api/control/unload", new { }, 120) == null) { Say(Tr.T($"Il modello non si scarica: {server.LastError}", $"The model does not unload: {server.LastError}"), true); return; }
        Say(cloud != null ? Tr.T($"Modelli scaricati, motori spenti; il principale è {NameOf(cloud)}.", $"Models unloaded, engines stopped; the primary is {NameOf(cloud)}.")
                          : Tr.T("Modelli scaricati, motori spenti.", "Models unloaded, engines stopped."));
    });

    void SetPrimary(string id) => Do(async () =>
    {
        if (!await server.EnsureOn()) { Say(server.LastError, true); return; }
        if (await server.Call(HttpMethod.Post, "/api/llm/primary", new { primary = id }) == null) { Say(server.LastError, true); return; }
        asked = "";                                                  // a new choice may ask again about the loaded model
    });

    /// <summary>A cloud primary with a local model loaded: ask once whether to unload it and stop the engine.</summary>
    async Task AskToUnload()
    {
        var id = PrimaryId;
        if (busy || !IsCloud(id) || !(Flag(health, "loaded") || Flag(health, "loading"))) return;
        string key = id + "|" + (health is JsonElement h ? Str(h, "model") : "");
        if (key == asked) return;
        asked = key;
        if (!Ask(Tr.T($"Il fornitore principale è {NameOf(id)}, nel cloud, ma il modello locale è caricato. Lo scarico e spengo il motore, per liberare la memoria?",
                      $"The primary provider is {NameOf(id)}, in the cloud, but the local model is loaded. Unload it and stop the engine, to free the memory?"))) return;
        if (await server.Call(HttpMethod.Post, "/api/control/unload", new { }, 120) == null) Say(Tr.T($"Il modello non si scarica: {server.LastError}", $"The model does not unload: {server.LastError}"), true);
    }

    // Turn off: everything of TaDaMoo ends but the supervisor and this icon. The supervisor unloads the model and ends the server and the engine;
    // the window is asked to close and ended when it only hides (its voice service ends with it); the voice service ends whoever started it.
    void TurnOff(bool everything)
    {
        server.Command("stop");
        foreach (var p in Windows())
        {
            using (p)
            {
                try
                {
                    if (p.MainWindowHandle != IntPtr.Zero) p.CloseMainWindow();
                    if (!p.WaitForExit(4000)) p.Kill(true);
                }
                catch { }
            }
        }
        if (everything || !VoiceService.DictationOn()) voice.StopAny();   // with dictation on the service stays and lets the voice go by itself
        if (everything)
        {
            WriteState("clipboard_resume", ClipboardOn ? "on" : "off");      // the switch shows what runs; Turn on and the next start of the icon put it back
            WriteState("clipboard", "off");
            clip.Stop();
        }
    }

    // Turn on: what Turn off everything ended comes back, the clipboard history too when it was on.
    async Task TurnOn()
    {
        if (!await server.EnsureOn()) { Say(server.LastError, true); return; }
        _ = Task.Run(voice.Start);
        if (TakeBackClipboard() || ClipboardOn) _ = Task.Run(StartClipboard);
    }

    bool ClipboardOn => ReadState("clipboard") != "off";

    // The switch goes back on when Turn off everything had it on; true when it did.
    bool TakeBackClipboard()
    {
        if (ReadState("clipboard_resume") != "on") return false;
        WriteState("clipboard_resume", "off");
        WriteState("clipboard", "on");
        return true;
    }

    // Starts the clipboard history and checks that it runs; when it does not, the icon says so (the reason is in logs/clipboard.log).
    void StartClipboard()
    {
        if (clip.RunsAnywhere()) return;
        if (!clip.StartAndCheck()) Say(Tr.T("Gli appunti intelligenti non partono: la causa è in logs\\clipboard.log.", "The clipboard history does not start: the reason is in logs\\clipboard.log."), true);
    }

    // dictation on or off: saved in voice.json; the voice service starts for it, or ends when nothing else needs it (TaDaMoo off)
    void SetDictation(bool on)
    {
        VoiceService.SetDictation(on);
        bool tadamoo = sup?["running"]?.GetValue<bool>() ?? health != null;
        if (on) { if (voice.State == VoiceState.Stopped) voice.Start(); else voice.Poke(); }
        else if (!tadamoo && !WindowOpen()) voice.StopAny();
        else voice.Poke();
    }

    void SetClipboard(bool on)
    {
        WriteState("clipboard", on ? "on" : "off");
        WriteState("clipboard_resume", "off");                      // the person's own choice wins over what Turn off everything remembered
        if (on) StartClipboard(); else clip.Stop();
    }

    bool WindowOpen() { var w = Windows(); w.ForEach(p => p.Dispose()); return w.Count > 0; }

    // the windows of this TaDaMoo (its own TaDaMoo.exe, not another copy)
    List<Process> Windows()
    {
        var exe = Path.Combine(server.Root, "tools", "windows", "desktop", "publish", "TaDaMoo.exe");
        var mine = new List<Process>();
        foreach (var p in Process.GetProcessesByName("TaDaMoo"))
        {
            bool ours = false;
            try { ours = string.Equals(p.MainModule?.FileName, exe, StringComparison.OrdinalIgnoreCase); } catch { }
            if (ours) mine.Add(p); else p.Dispose();
        }
        return mine;
    }

    void OpenWindow()
    {
        var exe = Path.Combine(server.Root, "tools", "windows", "desktop", "publish", "TaDaMoo.exe");
        try
        {
            if (File.Exists(exe)) Process.Start(new ProcessStartInfo(exe, "--no-load") { UseShellExecute = true, WorkingDirectory = server.Root });
            else Process.Start(new ProcessStartInfo($"http://127.0.0.1:{server.Port}/") { UseShellExecute = true });
        }
        catch (Exception e) { Say(e.Message, true); }
    }

    void Quit()
    {
        timer.Stop();
        icon.Visible = false;
        voice.Stop();
        clip.Stop();
        ExitThread();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { icon.Dispose(); timer.Dispose(); menu.Dispose(); }
        base.Dispose(disposing);
    }
}
