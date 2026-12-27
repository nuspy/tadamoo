// TaDaMooSetup.exe: the step the installer runs once the files are copied. It makes the installed folder ready to use
// with nothing done by hand: finds a Python the packages support (or installs the bundled one), creates .venv, installs
// requirements.txt (from the bundled wheels, else from the internet), checks that the server imports, and sets the few
// write permissions the program needs inside its folder. It needs no Python and no .NET of its own: it is published
// self-contained next to TaDaMoo.exe, so it runs on a PC that has neither.
//
//   TaDaMooSetup.exe [--root DIR] [--lang it|en] [--skills all|none|NAME,NAME] [--no-ui] [--dry-run] [--keep-files]
//
// --root      the installed folder (default: found above this exe, the folder that holds Avvia-TaDaMoo.ps1)
// --skills    the built-in skills to install (skills\builtin.json): all, none, or names; without it a page asks (with --no-ui: the ones the catalogue ticks)
// --dry-run   says what it would do and changes nothing (no window)
// --keep-files  keeps setup\ (the bundled Python installer and the wheels) after a successful run
// --phone-radio none | INSTANCE-ID  the Bluetooth radio to give the phone line (WinUSB); without it a question asks (with --no-ui: none)
// --voice yes|no  the voice service's environment (voice\venv: PyTorch with CUDA and voice\requirements.txt, several GB from the internet);
//                 without it a question asks (with --no-ui: no)
// --manager yes|no  the TaDaMoo manager: the tray icon (it runs the voice service and the smart clipboard) and the supervisor service (starts the
//                 server at boot and again after a fall); the service runs as the person's account, whose password Windows asks once;
//                 without it a question asks (with --no-ui: no)
// --engines none|all|NAME,NAME  the heavy voice engines' environments and the avatar's (voice-engines in the user data folder; serve.voice_engines_env;
//                 tens of GB from the internet; needs --voice yes). Default: none; they can be made later with `python -m serve.voice_engines_env install`.
// --voice-models none|all|ID,ID  the voice models to download now (the ids of voice\engines\setup-choices.json, the voice models list of the program) with the Python
//                 environments they run in, which are made by themselves after each model; without it a page asks (with --no-ui: none). They can be downloaded later
//                 from the program's own pages. --accept-licenses: the person accepts the licenses of the models named (the page has a box for it).
// --test-no-admin-check  for tests only: runs without administrator rights
// Exit code: 0 ready, 1 failed (the reason is in setup.log in the installed folder), 2 wrong arguments or folder.
using System.Diagnostics;
using System.Globalization;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using Microsoft.Win32;

namespace TaDaMooSetup;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        var o = Options.Parse(args);
        Tr.Code = o.Lang ?? (CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "it" ? "it" : "en");
        if (o.Error != null) { Fail(o, o.Error); return 2; }
        var log = new Log(Path.Combine(o.Root, "setup.log"), o.DryRun);
        try
        {
            if (o.NoUi || o.DryRun) return new Installer(o, log, _ => { }).Run() ? 0 : 1;
            ApplicationConfiguration.Initialize();
            if (o.Skills == null)
            {
                var catalogue = Catalogue.Load(o.Root);
                if (catalogue.Count > 0)
                {
                    using var ask = new SkillsForm(catalogue);
                    ask.ShowDialog();
                    o.Skills = ask.Chosen;
                }
            }
            if (o.Cli == null && Directory.Exists(Path.Combine(o.Root, "tools", "terminal", "PSLLMKit")))
                o.Cli = Front.Box(Tr.T("Vuoi la riga di comando di TaDaMoo in PowerShell? Una riga che comincia con § va all'harness, e il comando tadamoo avvia un agente nella cartella corrente. Il setup aggiunge poche righe ai tuoi profili di PowerShell (WindowsPowerShell e PowerShell 7); si tolgono cancellando il blocco « TaDaMoo command line ». Aggiunge anche due profili con l'icona di TaDaMoo al menu di Windows Terminal e rende predefinito quello di PowerShell 7 (se non c'è, quello di Windows PowerShell; una copia di settings.json resta accanto, con ending .before-tadamoo.bak).",
                                             "Do you want the TaDaMoo command line in PowerShell? A line that starts with § goes to the harness, and the tadamoo command starts an agent in the current folder. The setup adds a few lines to your PowerShell profiles (WindowsPowerShell and PowerShell 7); remove the block « TaDaMoo command line » to take them away. It also adds two profiles with the TaDaMoo icon to the Windows Terminal menu and makes the PowerShell 7 one the default (the Windows PowerShell one when 7 is not installed; a copy of settings.json is kept next to it, ending .before-tadamoo.bak)."),
                                       "TaDaMoo Win+GUI", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes ? "yes" : "no";
            o.Voice ??= Front.Box(Tr.T("Vuoi installare il servizio voce? Serve per parlare con TaDaMoo, per l'avatar e per le telefonate: riconoscimento e sintesi della voce, cancellazione d'eco e radio Bluetooth. Scarica da internet " + (Hardware.HasNvidia() ? "diversi GB (PyTorch con CUDA per la scheda NVIDIA di questo PC e i suoi pacchetti)" : "alcuni GB (PyTorch per la CPU e i suoi pacchetti: questo PC non ha una scheda NVIDIA, quindi niente CUDA)") + " nella cartella voice\\venv; i modelli della voce si scelgono dopo, da Modelli > Servizi voce. Si può installare anche più tardi rilanciando il setup.",
                                             "Do you want to install the voice service? It is what lets you talk to TaDaMoo, the avatar and the phone calls: speech recognition and synthesis, echo cancellation and the Bluetooth radio. It downloads " + (Hardware.HasNvidia() ? "several GB (PyTorch with CUDA for this PC's NVIDIA card and its packages)" : "a few GB (PyTorch for the CPU and its packages: this PC has no NVIDIA card, so no CUDA)") + " into the voice\\venv folder; the voice models are chosen later, in Models > Voice services. It can also be installed later by running the setup again."),
                                       "TaDaMoo Win+GUI", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes ? "yes" : "no";
            if (o.Manager == null && File.Exists(Path.Combine(o.Root, "tools", "windows", "desktop", "publish", "TaDaMooTray.exe")))
                o.Manager = Front.Box(Tr.T("Vuoi il gestore di TaDaMoo? È l'icona nella barra delle applicazioni: avvia il servizio voce e gli appunti intelligenti (Ctrl+Alt+frecce), spegne e riaccende tutto, e con il servizio di supervisione avvia il server all'accensione del PC e lo riavvia se cade. Il servizio gira con il tuo account: Windows ne chiede la password una volta.",
                                                 "Do you want the TaDaMoo manager? It is the icon in the taskbar: it runs the voice service and the smart clipboard (Ctrl+Alt+arrows), switches everything off and on, and with the supervisor service starts the server when the PC starts and again if it falls. The service runs as your account: Windows asks its password once."),
                                           "TaDaMoo Win+GUI", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes ? "yes" : "no";
            o.PhoneRadio ??= AskPhoneRadio(log);
            if (o.VoiceModels == null)
            {
                var choices = VoiceChoice.Load(o.Root);
                if (choices.Count > 0)
                {
                    using var ask = new VoiceChoicesForm(choices);
                    ask.ShowDialog();
                    o.VoiceModels = ask.Chosen;
                    o.AcceptLicenses = ask.Accepted;
                }
            }
            using var form = new ProgressForm(Path.Combine(o.Root, "tools", "windows", "desktop", "publish", "TaDaMoo.exe"), log);
            int code = 1;
            log.Sink = form.Add;
            form.Shown += async (_, _) =>
            {
                bool ok = await Task.Run(() => new Installer(o, log, form.SetStep).Run());
                code = ok ? 0 : 1;
                form.Finish(ok, log.Path);
            };
            Application.Run(form);
            return code;
        }
        finally { log.Dispose(); }
    }

    // The phone line drives a Bluetooth radio of its own through Bumble. A supported radio Windows does not use is offered
    // first; the only radio is offered too, saying that Windows loses its Bluetooth. Nothing changes without a yes.
    static string AskPhoneRadio(Log log)
    {
        List<BluetoothRadio.Radio> radios;
        try { radios = BluetoothRadio.Find(); }
        catch (Exception e) { log.Line("Bluetooth radios not read: " + e.Message); return "none"; }
        if (radios.Any(r => r.OnWinUsb)) { log.Line("phone radio: " + radios.First(r => r.OnWinUsb).Model + " already on WinUSB"); return "none"; }
        var free = radios.FirstOrDefault(r => !r.WindowsUses);
        var radio = free ?? radios.FirstOrDefault();
        if (radio == null) return "none";
        string text = free != null
            ? Tr.T($"Questo PC ha una radio Bluetooth che Windows non usa: {radio.Model}. Vuoi dedicarla alle telefonate dell'agente? Il setup le assegna il driver WinUSB di Windows (nessun driver esterno), e al primo uso TaDaMoo scarica il suo firmware da linux-firmware. Windows continua a usare l'altra radio. Si torna indietro da Gestione dispositivi: disinstalla il dispositivo e cerca le modifiche hardware.",
                   $"This PC has a Bluetooth radio Windows does not use: {radio.Model}. Do you want to give it to the agent's phone calls? The setup gives it Windows' own WinUSB driver (no external driver), and on first use TaDaMoo downloads its firmware from linux-firmware. Windows keeps using the other radio. To undo it, in Device Manager uninstall the device and scan for hardware changes.")
            : Tr.T($"L'unica radio Bluetooth di questo PC ({radio.Model}) può servire alle telefonate dell'agente, ma allora Windows perde il Bluetooth: cuffie, mouse e telefono abbinati non funzionano più finché non la restituisci (Gestione dispositivi: disinstalla il dispositivo e cerca le modifiche hardware). Vuoi dedicarla alle telefonate?",
                   $"This PC's only Bluetooth radio ({radio.Model}) can serve the agent's phone calls, but then Windows loses its Bluetooth: paired headphones, mice and phones stop working until you give it back (Device Manager: uninstall the device and scan for hardware changes). Do you want to give it to the phone calls?");
        return Front.Box(text, "TaDaMoo Win+GUI", MessageBoxButtons.YesNo, free != null ? MessageBoxIcon.Question : MessageBoxIcon.Warning,
                               MessageBoxDefaultButton.Button2) == DialogResult.Yes ? radio.InstanceId : "none";
    }

    static void Fail(Options o, string message)
    {
        if (o.NoUi || o.DryRun) Console.Error.WriteLine(message);
        else Front.Box(message, Tr.T("TaDaMoo Win+GUI - configurazione", "TaDaMoo Win+GUI - setup"), MessageBoxButtons.OK, MessageBoxIcon.Error);
    }
}

sealed class Options
{
    public string Root, Lang, Error, Skills, Cli, PhoneRadio, Voice, Engines, Manager, VoiceModels;
    public bool NoUi, DryRun, KeepFiles, TestNoAdminCheck, AcceptLicenses;

    public static Options Parse(string[] args)
    {
        var o = new Options();
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i].ToLowerInvariant())
            {
                case "--root": o.Root = i + 1 < args.Length ? Path.GetFullPath(args[++i].TrimEnd('"')) : null; break;
                case "--lang":
                    o.Lang = i + 1 < args.Length ? args[++i].ToLowerInvariant() : null;
                    if (o.Lang != "it" && o.Lang != "en") o.Error = "--lang: it | en";
                    break;
                case "--skills": o.Skills = i + 1 < args.Length ? args[++i].Trim() : null; if (string.IsNullOrEmpty(o.Skills)) o.Error = "--skills: all | none | NAME,NAME"; break;
                case "--cli": o.Cli = i + 1 < args.Length ? args[++i].Trim().ToLowerInvariant() : null; if (o.Cli != "yes" && o.Cli != "no") o.Error = "--cli: yes | no"; break;
                case "--phone-radio": o.PhoneRadio = i + 1 < args.Length ? args[++i].Trim() : null; if (string.IsNullOrEmpty(o.PhoneRadio)) o.Error = "--phone-radio: none | INSTANCE-ID"; break;
                case "--voice": o.Voice = i + 1 < args.Length ? args[++i].Trim().ToLowerInvariant() : null; if (o.Voice != "yes" && o.Voice != "no") o.Error = "--voice: yes | no"; break;
                case "--manager": o.Manager = i + 1 < args.Length ? args[++i].Trim().ToLowerInvariant() : null; if (o.Manager != "yes" && o.Manager != "no") o.Error = "--manager: yes | no"; break;
                case "--engines": o.Engines = i + 1 < args.Length ? args[++i].Trim().ToLowerInvariant() : null; if (string.IsNullOrEmpty(o.Engines)) o.Error = "--engines: none | all | NAME,NAME"; break;
                case "--voice-models": o.VoiceModels = i + 1 < args.Length ? args[++i].Trim().ToLowerInvariant() : null; if (string.IsNullOrEmpty(o.VoiceModels)) o.Error = "--voice-models: none | all | ID,ID"; break;
                case "--accept-licenses": o.AcceptLicenses = true; break;
                case "--no-ui": o.NoUi = true; break;
                case "--dry-run": o.DryRun = true; break;
                case "--keep-files": o.KeepFiles = true; break;
                case "--test-no-admin-check": o.TestNoAdminCheck = true; break;
                default: o.Error = $"? {args[i]}\nTaDaMooSetup.exe [--root DIR] [--lang it|en] [--skills all|none|NAME,NAME] [--cli yes|no] [--voice yes|no] [--manager yes|no] [--engines none|all|NAME,NAME] [--phone-radio none|INSTANCE-ID] [--no-ui] [--dry-run] [--keep-files]"; break;
            }
        }
        if (o.Root == null) o.Root = FindRoot(AppContext.BaseDirectory);
        if (o.Error == null && (o.Root == null || !File.Exists(Path.Combine(o.Root, "Avvia-TaDaMoo.ps1")) || !Directory.Exists(Path.Combine(o.Root, "serve"))))
            o.Error = Tr.T("Cartella di TaDaMoo non trovata (serve Avvia-TaDaMoo.ps1 e serve\\): ", "TaDaMoo folder not found (Avvia-TaDaMoo.ps1 and serve\\ are needed): ") + o.Root;
        return o;
    }

    static string FindRoot(string from)
    {
        for (var d = new DirectoryInfo(from); d != null; d = d.Parent)
            if (File.Exists(Path.Combine(d.FullName, "Avvia-TaDaMoo.ps1")) && Directory.Exists(Path.Combine(d.FullName, "serve")))
                return d.FullName;
        return null;
    }
}

/// <summary>One built-in skill of skills\builtin.json.</summary>
sealed class BuiltinSkill
{
    public string Name, Title, Summary;
    public bool Default;
    public string[] Requires = Array.Empty<string>();
}

static class Catalogue
{
    /// <summary>The catalogue of the built-in skills in the installed folder, titles in the language of the setup; empty when there is none.</summary>
    public static List<BuiltinSkill> Load(string root)
    {
        var list = new List<BuiltinSkill>();
        try
        {
            string file = Path.Combine(root, "skills", "builtin.json");
            if (!File.Exists(file)) return list;
            using var doc = JsonDocument.Parse(File.ReadAllText(file, Encoding.UTF8));
            foreach (var e in doc.RootElement.GetProperty("skills").EnumerateArray())
            {
                string Text(string key) { var t = e.GetProperty(key); return (t.TryGetProperty(Tr.Code, out var v) ? v : t.GetProperty("en")).GetString(); }
                list.Add(new BuiltinSkill
                {
                    Name = e.GetProperty("name").GetString(), Title = Text("title"), Summary = Text("summary"),
                    Default = e.TryGetProperty("default", out var d) && d.GetBoolean(),
                    Requires = e.TryGetProperty("requires", out var r) ? r.EnumerateArray().Select(x => x.GetString()).ToArray() : Array.Empty<string>(),
                });
            }
        }
        catch (Exception) { list.Clear(); }
        return list;
    }
}

/// <summary>The page that asks which built-in skills to install: a ticked skill ticks what it requires, an unticked one unticks what requires it.</summary>
/// <summary>What this PC has, asked once.</summary>
static class Hardware
{
    static bool? nvidia;
    public static bool HasNvidia()
    {
        if (nvidia != null) return nvidia.Value;
        try
        {
            using var p = Process.Start(new ProcessStartInfo("nvidia-smi", "-L") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true });
            string o = p.StandardOutput.ReadToEnd();
            p.WaitForExit(15000);
            nvidia = p.ExitCode == 0 && o.Contains("GPU");
        }
        catch (Exception) { nvidia = false; }
        return nvidia.Value;
    }
}

/// <summary>A question or a message of the setup stands in front of InstallForge's window: the setup waits for it, and a window behind the other would look like a hang.</summary>
static class Front
{
    public static DialogResult Box(string text, string caption, MessageBoxButtons buttons = MessageBoxButtons.OK, MessageBoxIcon icon = MessageBoxIcon.None, MessageBoxDefaultButton defaultButton = MessageBoxDefaultButton.Button1)
    {
        using var owner = new Form { TopMost = true, ShowInTaskbar = false, StartPosition = FormStartPosition.Manual, Location = new Point(-32000, -32000), Size = new Size(1, 1), FormBorderStyle = FormBorderStyle.None };
        owner.Show();
        owner.Activate();
        return MessageBox.Show(owner, text, caption, buttons, icon, defaultButton);
    }
}

/// <summary>A voice model the setup can download (voice\engines\setup-choices.json), with the environment it runs in and the sizes.</summary>
sealed class VoiceChoice
{
    public string Id = "", Name = "", Env = "";
    public double WeightsGb, EnvGb;
    public bool NonCommercial, ManualStep, Default;

    public static List<VoiceChoice> Load(string root)
    {
        var list = new List<VoiceChoice>();
        try
        {
            string file = Path.Combine(root, "voice", "engines", "setup-choices.json"), engines = Path.Combine(root, "voice", "engines", "engines.json");
            if (!File.Exists(file)) return list;
            var envGb = new Dictionary<string, double>();
            bool cuda = HasNvidia(), tools = HasBuildTools();      // the size of an environment is the one of this PC; what is built here needs the tools to build it
            if (File.Exists(engines))
            {
                using var m = JsonDocument.Parse(File.ReadAllText(engines, Encoding.UTF8));
                foreach (var e in m.RootElement.GetProperty("engines").EnumerateObject())
                    envGb[e.Name] = e.Value.TryGetProperty(cuda ? "size_gb" : "size_gb_cpu", out var g) ? g.GetDouble() : 0;
            }
            using var doc = JsonDocument.Parse(File.ReadAllText(file, Encoding.UTF8));
            foreach (var e in doc.RootElement.GetProperty("choices").EnumerateArray())
            {
                var name = e.GetProperty("name");
                string env = e.GetProperty("env").ValueKind == JsonValueKind.String ? e.GetProperty("env").GetString() : "";
                if (e.GetProperty("manual_step").GetBoolean() && !tools && !Published(root, env)) continue;        // it cannot be made to run on this PC: it is not offered
                list.Add(new VoiceChoice
                {
                    Id = e.GetProperty("id").GetString(), Env = env, WeightsGb = e.GetProperty("weights_gb").GetDouble(),
                    EnvGb = env.Length > 0 && envGb.TryGetValue(env, out var g) ? g : 0,
                    NonCommercial = e.GetProperty("noncommercial").GetBoolean(), ManualStep = e.GetProperty("manual_step").GetBoolean(),
                    Default = e.TryGetProperty("default", out var def) && def.GetBoolean(),
                    Name = (name.TryGetProperty(Tr.Code, out var v) ? v : name.GetProperty("en")).GetString(),
                });
            }
        }
        catch (Exception) { list.Clear(); }
        return list;
    }

    static bool HasNvidia() => Hardware.HasNvidia();

    /// <summary>True when the compiled part of this environment is published for Windows (native.json in voice/engines): the setup downloads it, no compiler is needed.</summary>
    static bool Published(string root, string env)
    {
        try
        {
            string file = Path.Combine(root, "voice", "engines", "native.json");
            if (env.Length == 0 || !File.Exists(file)) return false;
            using var d = JsonDocument.Parse(File.ReadAllText(file, Encoding.UTF8));
            return d.RootElement.TryGetProperty(env, out var e) && e.TryGetProperty("windows", out var w) && w.TryGetProperty("cpu", out _);
        }
        catch (Exception) { return false; }
    }

    static bool HasBuildTools()
    {
        string vswhere = Path.Combine(Environment.GetEnvironmentVariable("ProgramFiles(x86)") ?? @"C:\Program Files (x86)", "Microsoft Visual Studio", "Installer", "vswhere.exe");
        return File.Exists(vswhere) && Which("cmake") && Which("ninja") && Which("cargo");
    }

    static bool Which(string name) => (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';').Any(d => d.Length > 0 && (File.Exists(Path.Combine(d, name + ".exe")) || File.Exists(Path.Combine(d, name))));
}

/// <summary>The window that asks which heavy voice models to download now: each with its size (the environment it runs in is counted once for all the models that share it) and one
/// box for the licenses. Nothing is ticked at the start; "later" leaves everything to the program's own pages.</summary>
sealed class VoiceChoicesForm : Form
{
    readonly List<VoiceChoice> choices;
    readonly ListView list = new() { Dock = DockStyle.Fill, CheckBoxes = true, View = View.Details, FullRowSelect = true, HeaderStyle = ColumnHeaderStyle.None, MultiSelect = false };
    readonly Label total = new() { Dock = DockStyle.Bottom, Height = 52, Padding = new Padding(12, 6, 12, 6) };
    readonly CheckBox licenses = new() { Dock = DockStyle.Bottom, Height = 52, Padding = new Padding(12, 4, 12, 4) };
    readonly Button ok = new() { Dock = DockStyle.Bottom, Height = 48 };
    public string Chosen = "none";
    public bool Accepted;

    public VoiceChoicesForm(List<VoiceChoice> choices)
    {
        this.choices = choices;
        Text = Tr.T("TaDaMoo Win+GUI - motori vocali", "TaDaMoo Win+GUI - voice engines");
        Size = new Size(760, 620);
        MinimumSize = new Size(480, 420);
        StartPosition = FormStartPosition.CenterScreen; TopMost = true; Shown += (_, _) => Activate();
        var head = new Label { Dock = DockStyle.Top, Height = 126, Padding = new Padding(12, 12, 12, 0), Font = new Font("Segoe UI", 10f),
            Text = Tr.T("Vuoi scaricare ora qualche motore vocale? Sono file grandi (diversi GB): ogni scelta scarica il modello e prepara da sola l'ambiente Python in cui gira. Se non scegli niente, potrai farlo quando vuoi dalle pagine del programma, in Impostazioni > Voce e in Modelli.",
                        "Do you want to download some voice engines now? They are large files (several GB): each choice downloads the model and prepares, by itself, the Python environment it runs in. If you choose nothing, you can do it whenever you like from the program's pages, in Settings > Voice and in Models.") };
        list.Columns.Add("", 660);
        list.Resize += (_, _) => list.Columns[0].Width = Math.Max(300, list.ClientSize.Width - 6);
        foreach (var c in choices) list.Items.Add(new ListViewItem(c.Name + $"  ({c.WeightsGb:0.#} GB)") { Tag = c, Checked = c.Default });
        list.ItemChecked += (_, _) => Update2();
        licenses.Text = Tr.T("Accetto le licenze dei modelli scelti (le condizioni sono mostrate nella pagina Modelli del programma; alcuni sono solo per uso non commerciale).",
                             "I accept the licenses of the models chosen (the terms are shown on the program's Models page; some are for non-commercial use only).");
        licenses.CheckedChanged += (_, _) => Update2();
        ok.Click += (_, _) => { Finish(); Close(); };
        Controls.Add(list); Controls.Add(total); Controls.Add(licenses); Controls.Add(ok); Controls.Add(head);
        Update2();
        FormClosing += (_, _) => { if (DialogResult == DialogResult.None) Finish(); };
    }

    IEnumerable<VoiceChoice> Ticked => list.CheckedItems.Cast<ListViewItem>().Select(i => (VoiceChoice)i.Tag);

    void Update2()
    {
        var ticked = Ticked.ToList();
        double gb = ticked.Sum(c => c.WeightsGb) + ticked.Where(c => c.Env.Length > 0).GroupBy(c => c.Env).Sum(g => g.First().EnvGb);
        total.Text = ticked.Count == 0 ? "" : Tr.T($"Da scaricare: circa {gb:0.#} GB (modelli e ambienti Python).", $"To download: about {gb:0.#} GB (models and Python environments).")
            + (ticked.Any(c => c.ManualStep) ? " " + Tr.T("Per alcuni manca un passo finale con Visual Studio, che il programma ti segnalerà.", "For some, a last step with Visual Studio is missing, which the program will tell you about.") : "");
        ok.Text = ticked.Count == 0 ? Tr.T("Non scaricare ora", "Do not download now") : Tr.T($"Scarica {ticked.Count} modelli", $"Download {ticked.Count} models");
        ok.Enabled = ticked.Count == 0 || licenses.Checked;
    }

    void Finish()
    {
        var ids = Ticked.Select(c => c.Id).ToArray();
        Accepted = licenses.Checked;
        Chosen = ids.Length == 0 || !Accepted ? "none" : string.Join(",", ids);
    }
}

sealed class SkillsForm : Form
{
    readonly List<BuiltinSkill> skills;
    readonly ListView list = new() { Dock = DockStyle.Fill, CheckBoxes = true, View = View.Details, FullRowSelect = true, HeaderStyle = ColumnHeaderStyle.None, MultiSelect = false };
    readonly Label detail = new() { Dock = DockStyle.Bottom, Height = 64, Padding = new Padding(12, 6, 12, 6) };
    readonly Button ok = new() { Dock = DockStyle.Bottom, Height = 48 };
    bool busy;
    public string Chosen = "none";

    public SkillsForm(List<BuiltinSkill> skills)
    {
        this.skills = skills;
        Text = Tr.T("TaDaMoo Win+GUI - skill incluse", "TaDaMoo Win+GUI - built-in skills");
        Size = new Size(640, 480);
        MinimumSize = new Size(420, 360);
        StartPosition = FormStartPosition.CenterScreen; TopMost = true; Shown += (_, _) => Activate();
        var head = new Label { Dock = DockStyle.Top, Height = 56, Padding = new Padding(12, 12, 12, 0), Font = new Font("Segoe UI", 10f),
            Text = Tr.T("Scegli le skill incluse da installare. I modelli che alcune richiedono non si scaricano qui: ogni skill spiega come installarli, e solo se mancano.",
                        "Choose the built-in skills to install. The models some of them need are not downloaded here: each skill explains how to install them, and only when they are missing.") };
        list.Columns.Add("", 580);
        foreach (var s in skills) list.Items.Add(new ListViewItem(s.Title) { Checked = s.Default, Tag = s });
        list.ItemChecked += OnChecked;
        list.SelectedIndexChanged += (_, _) => { if (list.SelectedItems.Count > 0) detail.Text = ((BuiltinSkill)list.SelectedItems[0].Tag).Summary; };
        ok.Click += (_, _) => { Finish(); Close(); };
        Controls.Add(list); Controls.Add(detail); Controls.Add(ok); Controls.Add(head);
        UpdateButton();
        FormClosing += (_, _) => { if (DialogResult == DialogResult.None) Finish(); };
    }

    void OnChecked(object sender, ItemCheckedEventArgs e)
    {
        if (busy) return;
        busy = true;
        var s = (BuiltinSkill)e.Item.Tag;
        foreach (ListViewItem item in list.Items)
        {
            var other = (BuiltinSkill)item.Tag;
            if (e.Item.Checked && s.Requires.Contains(other.Name)) item.Checked = true;
            if (!e.Item.Checked && other.Requires.Contains(s.Name)) item.Checked = false;
        }
        busy = false;
        UpdateButton();
    }

    void UpdateButton() { int n = list.CheckedItems.Count; ok.Text = n == 0 ? Tr.T("Non installare skill", "Install no skills") : Tr.T($"Installa {n} skill", $"Install {n} skills"); }

    void Finish()
    {
        var names = list.CheckedItems.Cast<ListViewItem>().Select(i => ((BuiltinSkill)i.Tag).Name).ToArray();
        Chosen = names.Length == 0 ? "none" : names.Length == skills.Count ? "all" : string.Join(",", names);
    }
}

static class Tr
{
    public static string Code = "en";
    public static string T(string it, string en) => Code == "it" ? it : en;
}

/// <summary>The log: a file in the installed folder, the window and the console.</summary>
sealed class Log : IDisposable
{
    public readonly string Path;
    public Action<string> Sink = _ => { };
    readonly StreamWriter file;
    readonly bool console;

    public Log(string path, bool dryRun)
    {
        Path = path;
        console = dryRun || Console.IsOutputRedirected;
        if (dryRun) return;
        try { file = new StreamWriter(new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false)) { AutoFlush = true }; } catch { }
    }

    /// <summary>The warnings of the run ("Avviso: …" / "Warning: …"), kept to be told at the end: a setup that is "ready" must not hide what it could not do.</summary>
    public readonly List<string> Warnings = new();

    public void Line(string text)
    {
        string s = $"{DateTime.Now:HH:mm:ss} {text}";
        lock (this) { file?.WriteLine(s); if (text.StartsWith("Avviso:") || text.StartsWith("Warning:")) Warnings.Add(text); }
        if (console) try { Console.WriteLine(s); } catch { }
        Sink(s);
    }

    public void Dispose() { file?.Dispose(); }
}

sealed class ProgressForm : Form
{
    readonly Label step = new() { Dock = DockStyle.Top, Height = 44, Padding = new Padding(12, 12, 12, 0), Font = new Font("Segoe UI", 11f, FontStyle.Bold) };
    readonly ProgressBar bar = new() { Dock = DockStyle.Top, Style = ProgressBarStyle.Continuous, Height = 14, Minimum = 0, Maximum = 100 };
    readonly Label counts = new() { Dock = DockStyle.Top, Height = 28, Padding = new Padding(12, 4, 12, 0) };
    readonly ListView steps = new() { Dock = DockStyle.Top, Height = 150, View = View.Details, HeaderStyle = ColumnHeaderStyle.None, FullRowSelect = false, Font = new Font("Segoe UI", 9.5f) };
    readonly List<string> plan = Installer.Plan.ToList();
    readonly HashSet<int> failed = new();
    int current = -1;
    readonly TextBox box = new() { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false, Font = new Font("Consolas", 9f) };
    readonly Button close = new() { Dock = DockStyle.Bottom, Height = 48, Text = Tr.T("Chiudi", "Close"), Visible = false };
    readonly CheckBox wizard = new() { Dock = DockStyle.Bottom, Height = 44, Padding = new Padding(12, 0, 12, 0), Checked = true, Visible = false, Font = new Font("Segoe UI", 10f),
                                       Text = Tr.T("Apri TaDaMoo e avvia la configurazione guidata", "Open TaDaMoo and start the setup wizard") };
    readonly string appExe;
    readonly Log log;
    bool ready;

    public ProgressForm(string appExe, Log log)
    {
        this.appExe = appExe;
        this.log = log;
        Text = Tr.T("TaDaMoo Win+GUI - preparazione", "TaDaMoo Win+GUI - setup");
        Size = new Size(640, 420);
        MinimumSize = new Size(420, 320);
        StartPosition = FormStartPosition.CenterScreen; TopMost = true; Shown += (_, _) => Activate();
        ControlBox = false;
        step.Text = Tr.T("Preparazione di TaDaMoo…", "Preparing TaDaMoo…");
        steps.Columns.Add("", 580);
        steps.Resize += (_, _) => steps.Columns[0].Width = Math.Max(200, steps.ClientSize.Width - 4);
        for (int i = 0; i < plan.Count; i++) steps.Items.Add(new ListViewItem("·  " + plan[i]));
        counts.Text = Tr.T($"0 di {plan.Count} passi", $"0 of {plan.Count} steps");
        Controls.Add(box); Controls.Add(wizard); Controls.Add(close); Controls.Add(steps); Controls.Add(counts); Controls.Add(bar); Controls.Add(step);
        close.Click += (_, _) => { if (ready && wizard.Checked) Launch(); Close(); };
    }

    // The setup runs with administrator rights; the app must not. It is started through the desktop's own shell (Explorer), as the signed-in
    // user; failing that, Explorer opens it and a flag file in the user's data folder tells the app to open the setup wizard.
    void Launch()
    {
        if (!File.Exists(appExe)) { log.Line("setup wizard: " + appExe + " not found"); return; }
        try
        {
            dynamic windows = Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("9BA05972-F6A8-11CF-A442-00A0C90A8F39")));
            object loc = 0, root = null;
            dynamic desktop = windows.FindWindowSW(ref loc, ref root, 8, out int hwnd, 1);     // SWC_DESKTOP, SWFO_NEEDDISPATCH
            desktop.Document.Application.ShellExecute(appExe, "--setup-wizard", Path.GetDirectoryName(appExe), "open", 1);
            log.Line("setup wizard: TaDaMoo started as the signed-in user");
            return;
        }
        catch (Exception e) { log.Line("setup wizard: the desktop shell did not start TaDaMoo (" + e.Message + "); Explorer opens it"); }
        try
        {
            string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "TaDaMoo");
            Directory.CreateDirectory(data);
            File.WriteAllText(Path.Combine(data, "setup-wizard.flag"), "");
            Process.Start(new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"), "\"" + appExe + "\"") { UseShellExecute = false });
        }
        catch (Exception e) { log.Line("setup wizard: TaDaMoo not started (" + e.Message + ")"); }
    }

    public void Add(string line) { if (IsHandleCreated) BeginInvoke(() => box.AppendText(line + "\r\n")); }
    public void SetStep(string text)
    {
        if (!IsHandleCreated) return;
        BeginInvoke(() =>
        {
            step.Text = text;
            int at = plan.IndexOf(text);
            if (at < 0) return;
            current = at;
            Paint();
        });
    }

    // done ✓, running …, still to do ·, failed ✗; the bar is the share of the steps that are done
    void Paint(bool ok = false, bool stopped = false)
    {
        int done = ok ? plan.Count : Math.Max(0, current);
        for (int i = 0; i < plan.Count; i++)
        {
            string glyph = i < done ? "✓" : i == current && stopped ? "✗" : i == current ? "…" : "·";
            steps.Items[i].Text = glyph + "  " + plan[i];
            if (i == current && !ok) steps.EnsureVisible(i);
        }
        bar.Value = Math.Min(100, 100 * done / plan.Count);
        counts.Text = Tr.T($"{done} di {plan.Count} passi", $"{done} of {plan.Count} steps");
    }

    public void Finish(bool ok, string logPath)
    {
        Paint(ok, !ok);
        List<string> warnings; lock (log) warnings = log.Warnings.ToList();
        step.ForeColor = !ok ? Color.FromArgb(180, 20, 20) : warnings.Count > 0 ? Color.FromArgb(170, 100, 0) : Color.FromArgb(0, 110, 40);
        step.Text = !ok ? Tr.T("Preparazione non riuscita. Il dettaglio è in ", "Setup did not finish. The details are in ") + logPath
                  : warnings.Count > 0 ? Tr.T($"TaDaMoo è pronto, ma {warnings.Count} cose non sono riuscite: leggi gli avvisi sotto.", $"TaDaMoo is ready, but {warnings.Count} things did not work: read the warnings below.")
                  : Tr.T("TaDaMoo è pronto.", "TaDaMoo is ready.");
        if (warnings.Count > 0) box.AppendText(Environment.NewLine + "== " + Tr.T("Avvisi", "Warnings") + " ==" + Environment.NewLine + string.Join(Environment.NewLine, warnings) + Environment.NewLine);
        ready = ok;
        if (ok) { wizard.Visible = File.Exists(appExe); close.Text = Tr.T("Fine", "Finish"); close.Visible = true; ControlBox = true; close.Focus(); }
        else { close.Visible = true; ControlBox = true; }
    }
}

/// <summary>What the setup does, in order. Run() logs every decision and returns whether TaDaMoo is ready.</summary>
sealed class Installer
{
    // The Python versions the pinned packages (requirements.txt) have wheels for.
    const int MinMinor = 12, MaxMinor = 14;      // the range of requires-python in pyproject.toml
    static readonly string[] ImportCheck = { "numpy", "jinja2", "markupsafe", "regex", "yaml", "tqdm", "PIL", "psutil", "cryptography", "tkinter" };       // tkinter: the dictation and smart clipboard icons are drawn with it

    // The steps of a run, in order, as Step() announces them: the setup window shows them as done, running and still to do.
    public static readonly string[] Plan =
    {
        Tr.T("Cerco Python…", "Looking for Python…"), Tr.T("Creo l'ambiente virtuale…", "Creating the virtual environment…"),
        Tr.T("Installo i pacchetti Python…", "Installing the Python packages…"), Tr.T("Controllo che il server parta…", "Checking that the server starts…"),
        Tr.T("Installo le skill incluse…", "Installing the built-in skills…"), Tr.T("Riga di comando di PowerShell…", "PowerShell command line…"),
        Tr.T("Imposto i permessi…", "Setting permissions…"), Tr.T("Ponte verso il desktop…", "Bridge to the desktop…"), Tr.T("Servizio voce…", "Voice service…"),
        Tr.T("Gestore di TaDaMoo…", "TaDaMoo manager…"), Tr.T("Radio Bluetooth delle telefonate…", "Bluetooth radio for phone calls…"), Tr.T("Ultimi passi…", "Final steps…"),
    };

    readonly Options o;
    readonly Log log;
    readonly Action<string> step;
    string Venv => Path.Combine(o.Root, ".venv");
    string VenvPy => Path.Combine(Venv, "Scripts", "python.exe");
    string SetupDir => Path.Combine(o.Root, "setup");

    public Installer(Options o, Log log, Action<string> step) { this.o = o; this.log = log; this.step = step; }

    public bool Run()
    {
        try
        {
            log.Line($"TaDaMoo Win+GUI setup{(o.DryRun ? " (dry run)" : "")} - {o.Root}");
            Preflight();

            Step(Tr.T("Cerco Python…", "Looking for Python…"));
            var bundled = Bundled();
            var py = FindPython(bundled?.Minor);
            if (py == null)
            {
                log.Line(Tr.T("Nessun Python adatto (64 bit, 3.12-3.14, con venv e pip).", "No suitable Python (64-bit, 3.12-3.14, with venv and pip)."));
                if (bundled == null) throw new Exception(Tr.T("Python non c'è e il pacchetto non ne contiene uno (setup\\python).", "Python is missing and the package carries none (setup\\python)."));
                Step(Tr.T($"Installo Python {bundled.Version}…", $"Installing Python {bundled.Version}…"));
                if (!o.DryRun) InstallBundledPython(bundled);
                else log.Line($"would run {bundled.Installer} for all users, no PATH change");
                py = o.DryRun ? new PyInfo { Exe = "(Python " + bundled.Version + ")", Major = 3, Minor = bundled.Minor } : FindPython(bundled.Minor);
                if (py == null) throw new Exception(Tr.T("Python è stato installato ma non lo trovo.", "Python was installed but cannot be found."));
            }
            if (!HasTk(py) && bundled != null)               // the Python found has no tkinter (an older setup left it out): the packaged one is installed, with it
            {
                log.Line(Tr.T($"Il Python trovato ({py.Exe}) non ha tkinter: installo quello del pacchetto, con il componente grafico.", $"The Python found ({py.Exe}) has no tkinter: installing the packaged one, with it."));
                Step(Tr.T($"Installo Python {bundled.Version} (con tkinter)…", $"Installing Python {bundled.Version} (with tkinter)…"));
                InstallBundledPython(bundled);
                py = FindPython(bundled.Minor) ?? py;
            }
            if (!HasTk(py)) log.Line(Tr.T("Avviso: questo Python non ha tkinter, quindi le icone della dettatura e degli appunti intelligenti non compaiono.", "Warning: this Python has no tkinter, so the dictation and smart clipboard icons do not appear."));
            log.Line($"Python {py.Major}.{py.Minor}: {py.Exe}");

            Step(Tr.T("Creo l'ambiente virtuale…", "Creating the virtual environment…"));
            EnsureVenv(py);

            Step(Tr.T("Installo i pacchetti Python…", "Installing the Python packages…"));
            InstallPackages();

            Step(Tr.T("Controllo che il server parta…", "Checking that the server starts…"));
            Verify();

            Step(Tr.T("Installo le skill incluse…", "Installing the built-in skills…"));
            BuiltinSkills();

            Step(Tr.T("Riga di comando di PowerShell…", "PowerShell command line…"));
            CommandLine();

            Step(Tr.T("Imposto i permessi…", "Setting permissions…"));
            Permissions();

            Step(Tr.T("Ponte verso il desktop…", "Bridge to the desktop…"));
            DesktopHelper();

            Step(Tr.T("Servizio voce…", "Voice service…"));
            VoiceEnvironment(py);
            VoiceEngines();
            VoiceModels();

            Step(Tr.T("Gestore di TaDaMoo…", "TaDaMoo manager…"));
            Manager();

            Step(Tr.T("Radio Bluetooth delle telefonate…", "Bluetooth radio for phone calls…"));
            PhoneRadio();

            Step(Tr.T("Ultimi passi…", "Final steps…"));
            Compile();
            Cleanup();
            log.Line(Tr.T("Pronto.", "Ready."));
            return true;
        }
        catch (Exception e)
        {
            log.Line("ERROR: " + e.Message);
            return false;
        }
    }

    void Step(string s) { log.Line("== " + s); step(s); }

    // ------------------------------------------------------------------ checks
    void Preflight()
    {
        if (!Environment.Is64BitOperatingSystem) throw new Exception(Tr.T("Serve Windows a 64 bit.", "A 64-bit Windows is required."));
        foreach (var f in new[] { "requirements.txt", "serve\\server.py" })
            if (!File.Exists(Path.Combine(o.Root, f))) throw new Exception(Tr.T($"Manca {f} nella cartella di TaDaMoo.", $"{f} is missing from the TaDaMoo folder."));
        try
        {
            var drive = new DriveInfo(Path.GetPathRoot(o.Root));
            if (drive.AvailableFreeSpace < 1L << 30) throw new Exception(Tr.T("Meno di 1 GB liberi sul disco di installazione.", "Less than 1 GB free on the install drive."));
        }
        catch (ArgumentException) { }
        if (!o.DryRun && !o.TestNoAdminCheck && !IsAdmin()) throw new Exception(Tr.T("Servono i privilegi di amministratore (lo fa già l'installer).", "Administrator rights are needed (the installer already has them)."));
        // Only the local engine needs the Blackwell GPU: a setup without bin\basalt.exe runs the harness alone, with the engine on another PC.
        if (!File.Exists(Path.Combine(o.Root, "bin", "basalt.exe"))) return;
        // A warning only: the server tells the same on start, and a GPU can be added later.
        var (code, outp) = Capture("nvidia-smi.exe", "--query-gpu=name,compute_cap,driver_version --format=csv,noheader", 15000);
        if (code != 0) log.Line(Tr.T("Avviso: nvidia-smi non risponde: serve una GPU NVIDIA Blackwell (RTX 50) con il suo driver.", "Warning: nvidia-smi does not answer: an NVIDIA Blackwell (RTX 50) GPU with its driver is needed."));
        else
        {
            log.Line("GPU: " + outp.Trim().Replace("\r", "").Replace("\n", " | "));
            if (!outp.Contains("12.")) log.Line(Tr.T("Avviso: nessuna GPU con compute capability 12.x (Blackwell): il motore non partirà.", "Warning: no GPU with compute capability 12.x (Blackwell): the engine will not start."));
        }
    }

    static bool IsAdmin()
    {
        using var id = WindowsIdentity.GetCurrent();
        return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
    }

    // ------------------------------------------------------------------ Python
    sealed class PyInfo { public string Exe; public int Major, Minor; }

    sealed class BundledPython
    {
        public string Version, Installer, Sha256;
        public int Minor => int.Parse(Version.Split('.')[1]);
    }

    BundledPython Bundled()
    {
        string json = Path.Combine(SetupDir, "python", "bundled.json");
        if (!File.Exists(json)) return null;
        using var d = JsonDocument.Parse(File.ReadAllText(json));
        var r = d.RootElement;
        return new BundledPython { Version = r.GetProperty("version").GetString(), Installer = r.GetProperty("installer").GetString(), Sha256 = r.GetProperty("sha256").GetString() };
    }

    IEnumerable<string> Candidates()
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var hive in new[] { RegistryHive.LocalMachine, RegistryHive.CurrentUser })
        {
            using var baseKey = RegistryKey.OpenBaseKey(hive, RegistryView.Registry64);
            using var core = baseKey.OpenSubKey(@"SOFTWARE\Python\PythonCore");
            if (core == null) continue;
            foreach (var ver in core.GetSubKeyNames())
            {
                if (ver.EndsWith("-32")) continue;
                using var ip = core.OpenSubKey(ver + @"\InstallPath");
                string exe = ip?.GetValue("ExecutablePath") as string;
                if (string.IsNullOrEmpty(exe) && ip?.GetValue("") is string dir) exe = Path.Combine(dir, "python.exe");
                if (!string.IsNullOrEmpty(exe) && File.Exists(exe) && seen.Add(exe)) yield return exe;
            }
        }
        foreach (var dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';', StringSplitOptions.RemoveEmptyEntries))
        {
            string exe;
            try { exe = Path.Combine(dir.Trim().Trim('"'), "python.exe"); } catch { continue; }
            if (exe.Contains(@"\WindowsApps\", StringComparison.OrdinalIgnoreCase)) continue;   // the Store stub, not a Python
            if (File.Exists(exe) && seen.Add(exe)) yield return exe;
        }
    }

    PyInfo Probe(string exe)
    {
        var (code, outp) = Capture(exe, "-c \"import sys, venv, ensurepip; print(sys.version_info[0], sys.version_info[1], sys.maxsize > 2**32, sys.prefix == sys.base_prefix)\"", 30000);
        if (code != 0) { log.Line($"  skipped (no venv/pip or not runnable): {exe}"); return null; }
        var p = outp.Trim().Split(' ');
        if (p.Length != 4 || !int.TryParse(p[0], out int major) || !int.TryParse(p[1], out int minor)) return null;
        if (major != 3 || minor < MinMinor || minor > MaxMinor) { log.Line($"  skipped (Python {major}.{minor}): {exe}"); return null; }
        if (p[2] != "True") { log.Line($"  skipped (32-bit): {exe}"); return null; }
        if (p[3] != "True") { log.Line($"  skipped (a virtual environment): {exe}"); return null; }
        return new PyInfo { Exe = exe, Major = major, Minor = minor };
    }

    /// <summary>The Python of the bundled wheels' version first, then one outside a user profile, then the newest.</summary>
    PyInfo FindPython(int? preferredMinor)
    {
        var found = new List<PyInfo>();
        foreach (var exe in Candidates()) { var p = Probe(exe); if (p != null) found.Add(p); }
        return found.OrderByDescending(p => HasTk(p))                                    // a Python without tkinter would leave the dictation and smart clipboard icons out
                    .ThenByDescending(p => p.Minor == preferredMinor)
                    .ThenByDescending(p => !p.Exe.Contains(@"\Users\", StringComparison.OrdinalIgnoreCase))
                    .ThenByDescending(p => p.Minor).FirstOrDefault();
    }

    bool HasTk(PyInfo p) => o.DryRun || Capture(p.Exe, "-c \"import tkinter\"", 60000).Item1 == 0;

    void InstallBundledPython(BundledPython b)
    {
        string exe = Path.Combine(SetupDir, "python", b.Installer);
        if (!File.Exists(exe)) throw new Exception($"{exe} ?");
        string have = Sha256(exe);
        if (!string.Equals(have, b.Sha256, StringComparison.OrdinalIgnoreCase)) throw new Exception(Tr.T("Il programma di installazione di Python non corrisponde all'impronta attesa.", "The Python installer does not match its expected hash."));
        // For all users, no PATH change, no py launcher, nothing that TaDaMoo does not use.
        int code = Run(exe, "/quiet InstallAllUsers=1 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Include_dev=0 Include_tcltk=1 Include_pip=1 Shortcuts=0 AssociateFiles=0 CompileAll=0", o.Root, 1800000);
        if (code != 0 && code != 3010) throw new Exception(Tr.T($"L'installazione di Python è terminata con il codice {code}.", $"The Python installation ended with code {code}."));
    }

    // ------------------------------------------------------------------ virtual environment and packages
    void EnsureVenv(PyInfo py)
    {
        if (File.Exists(VenvPy) && !o.DryRun)
        {
            // An older setup accepted Python 3.10 and 3.11: an environment made with one of them is made again.
            var (c, _) = Capture(VenvPy, $"-c \"import sys; sys.exit(0 if (3, {MinMinor}) <= sys.version_info[:2] <= (3, {MaxMinor}) else 1)\"", 30000);
            if (c == 0) { log.Line(Tr.T(".venv esiste già e funziona: lo riuso.", ".venv exists and works: reused.")); return; }
            log.Line(Tr.T(".venv esiste ma non parte o ha un Python non adatto: lo ricreo.", ".venv exists but does not start or has an unsuitable Python: recreating it."));
            if (!Venv.EndsWith(".venv", StringComparison.OrdinalIgnoreCase)) throw new Exception("refusing to delete " + Venv);
            Directory.Delete(Venv, true);
        }
        if (o.DryRun) { log.Line($"would run: {py.Exe} -m venv \"{Venv}\""); return; }
        int code = Run(py.Exe, $"-m venv \"{Venv}\"", o.Root, 600000);
        if (code != 0 || !File.Exists(VenvPy)) throw new Exception(Tr.T($"Creazione di .venv non riuscita (codice {code}).", $"Creating .venv failed (code {code})."));
    }

    void InstallPackages()
    {
        string req = Path.Combine(o.Root, "requirements.txt");
        string wheels = Path.Combine(SetupDir, "wheels");
        string common = "-m pip install --disable-pip-version-check --no-warn-script-location --only-binary=:all:";
        if (o.DryRun) { log.Line($"would run: pip install -r requirements.txt (from {wheels} when it has them, else the internet)"); return; }
        if (Directory.Exists(wheels) && Directory.EnumerateFiles(wheels, "*.whl").Any())
        {
            log.Line(Tr.T("Pacchetti dalla cartella setup\\wheels (senza internet)…", "Packages from setup\\wheels (no internet)…"));
            if (Run(VenvPy, $"{common} --no-index --find-links \"{wheels}\" -r \"{req}\"", o.Root, 1800000) == 0) return;
            log.Line(Tr.T("Le ruote incluse non bastano per questo Python: provo da internet.", "The bundled wheels do not fit this Python: trying the internet."));
        }
        else log.Line(Tr.T("Pacchetti da internet…", "Packages from the internet…"));
        int code = Run(VenvPy, $"{common} -r \"{req}\"", o.Root, 1800000);
        if (code != 0) throw new Exception(Tr.T($"Installazione dei pacchetti non riuscita (codice {code}); serve internet.", $"Installing the packages failed (code {code}); the internet is needed."));
    }

    void Verify()
    {
        if (o.DryRun) { log.Line("would check: import " + string.Join(", ", ImportCheck) + "; import serve"); return; }
        var (c1, o1) = Capture(VenvPy, $"-c \"import {string.Join(", ", ImportCheck)}; print('ok')\"", 120000);
        if (c1 != 0) throw new Exception(Tr.T("I pacchetti Python non si caricano: ", "The Python packages do not load: ") + o1.Trim());
        var (c2, o2) = Capture(VenvPy, "-c \"import serve.server; print('ok')\"", 120000, o.Root);
        if (c2 != 0) throw new Exception(Tr.T("Il server non si carica: ", "The server does not load: ") + o2.Trim());
    }

    void BuiltinSkills()
    {
        // The chosen skills become copies in the user's data folder; a failure is told and does not stop the setup (they can be installed later with the same command).
        string choice = o.Skills ?? "";
        string what = choice == "all" ? "--all-builtin" : choice.Length == 0 ? "--defaults" : choice.Replace(',', ' ');
        if (choice.Length > 0 && choice != "none" && !choice.Replace(",", "").All(c => char.IsLetterOrDigit(c) || c == '-')) throw new Exception("--skills: all | none | NAME,NAME");
        if (choice == "none") { log.Line(Tr.T("Nessuna skill inclusa richiesta.", "No built-in skills asked for.")); return; }
        // Only the copies are made here; the models of a skill are downloaded later from Settings > Skills (or `models NAME`), where the size is shown first.
        if (o.DryRun) { log.Line($"would run: {VenvPy} -m tadamoo.skillmanager install {what} --no-models"); return; }
        int code = Run(VenvPy, "-m tadamoo.skillmanager install " + what + " --no-models", o.Root, 600000);
        if (code != 0) log.Line(Tr.T($"Avviso: le skill incluse non sono state installate (codice {code}): si possono installare dopo da Impostazioni > Skill o con 'python -m tadamoo.skillmanager install'.",
                                     $"Warning: the built-in skills were not installed (code {code}): they can be installed later from Settings > Skills or with 'python -m tadamoo.skillmanager install'."));
    }

    const string CliBegin = "# >>> TaDaMoo command line (setup)", CliEnd = "# <<< TaDaMoo command line";

    void CommandLine()
    {
        // Only when asked for: a block in the person's own PowerShell profiles that loads the module and switches the prefix on. The same block replaces itself at the next setup.
        if (o.Cli != "yes") { log.Line(Tr.T("Riga di comando non richiesta.", "Command line not asked for.")); return; }
        string module = Path.Combine(o.Root, "tools", "terminal", "PSLLMKit", "PSLLMKit.psd1");
        if (!File.Exists(module)) { log.Line(Tr.T("Avviso: il modulo della riga di comando non c'è nel pacchetto.", "Warning: the command line module is not in the package.")); return; }
        string docs = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        string quoted = module.Replace("'", "''");
        string block = CliBegin + "\r\n" + "if (Test-Path -LiteralPath '" + quoted + "') { Import-Module '" + quoted + "' -ErrorAction SilentlyContinue; if (Get-Command Enable-TaDaMooPrefix -ErrorAction SilentlyContinue) { Enable-TaDaMooPrefix } }" + "\r\n" + CliEnd + "\r\n";
        void Write(string profile)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(profile));
            string text = File.Exists(profile) ? File.ReadAllText(profile) : "";
            int a = text.IndexOf(CliBegin, StringComparison.Ordinal), b = a < 0 ? -1 : text.IndexOf(CliEnd, a, StringComparison.Ordinal);
            if (a >= 0 && b > a) text = text.Remove(a, b + CliEnd.Length - a).TrimStart('\r', '\n');
            if (text.Length > 0 && !text.EndsWith("\n")) text += "\r\n";
            File.WriteAllText(profile, text + block, new UTF8Encoding(true));
        }
        // The person's own profile first. Where it cannot be written (a Documents folder that OneDrive or a security program guards) the setup, which runs as an administrator,
        // writes the same block in the profile of the same PowerShell that every user of this PC loads, and says so.
        string winDir = Environment.GetFolderPath(Environment.SpecialFolder.Windows), programFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        foreach (var (profile, everyone) in new[] { (Path.Combine(docs, "WindowsPowerShell", "profile.ps1"), Path.Combine(winDir, "System32", "WindowsPowerShell", "v1.0", "profile.ps1")),
                                                     (Path.Combine(docs, "PowerShell", "profile.ps1"), Path.Combine(programFiles, "PowerShell", "7", "profile.ps1")) })
        {
            if (o.DryRun) { log.Line("would write the TaDaMoo block in " + profile + " (else in " + everyone + ")"); continue; }
            try { Write(profile); log.Line(Tr.T("Riga di comando scritta in ", "Command line written in ") + profile); continue; }
            catch (Exception e) { log.Line(Tr.T("Non riesco a scrivere ", "Cannot write ") + profile + ": " + e.Message); }
            if (!Directory.Exists(Path.GetDirectoryName(everyone))) { log.Line(Tr.T("Avviso: non riesco a scrivere ", "Warning: cannot write ") + profile + Tr.T(" e questo PowerShell non c'è per tutti gli utenti.", " and this PowerShell is not installed for every user.")); continue; }
            try { Write(everyone); log.Line(Tr.T("Riga di comando scritta per tutti gli utenti di questo PC in ", "Command line written for every user of this PC in ") + everyone); }
            catch (Exception e) { log.Line(Tr.T("Avviso: non riesco a scrivere ", "Warning: cannot write ") + profile + Tr.T(" né ", " nor ") + everyone + ": " + e.Message); }
        }
        WindowsTerminalProfiles(module);
        log.Line(Tr.T("Se PowerShell 5.1 non carica il profilo, serve: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned (non lo cambio io).",
                      "If Windows PowerShell does not load the profile, it needs: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned (the setup does not change it)."));
    }

    void WindowsTerminalProfiles(string module)
    {
        // Two profiles in the menu of Windows Terminal (the dropdown and the right click on its icon), written as a fragment: its own file. The one for PowerShell 7 (Windows PowerShell when 7 is not installed) also becomes the
        // default profile (the icon of Windows Terminal opens it): the only line of the person's settings.json that is changed, after a copy of the file.
        string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Microsoft", "Windows Terminal", "Fragments", "TaDaMoo");
        string file = Path.Combine(dir, "tadamoo.json");
        if (o.DryRun) { log.Line("would write the Windows Terminal profiles in " + file); return; }
        try
        {
            string run = "Import-Module '" + module.Replace("'", "''") + "'; Enable-TaDaMooPrefix";
            string icon = Path.Combine(o.Root, "tools", "terminal", "tadamoo-cli.ico");
            if (!File.Exists(icon)) icon = null;
            var profiles = new object[]
            {
                new { name = "TaDaMoo CLI (PowerShell 7)", guid = Pwsh7Guid, commandline = "pwsh.exe -NoExit -Command \"" + run + "\"", icon = icon ?? "ms-appx:///ProfileIcons/{574e775e-4f2a-5b96-ac1e-a2962a402336}.png", hidden = false },
                new { name = "TaDaMoo CLI (Windows PowerShell)", guid = WinPsGuid, commandline = "powershell.exe -NoExit -Command \"" + run + "\"", icon = icon ?? "ms-appx:///ProfileIcons/{61c54bbd-c2c6-5271-96e7-009a87ff44bf}.png", hidden = false },
            };
            Directory.CreateDirectory(dir);
            File.WriteAllText(file, JsonSerializer.Serialize(new { profiles }, new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
            log.Line(Tr.T("Profili di Windows Terminal scritti in ", "Windows Terminal profiles written in ") + file);
        }
        catch (Exception e) { log.Line(Tr.T("Avviso: non riesco a scrivere i profili di Windows Terminal: ", "Warning: cannot write the Windows Terminal profiles: ") + e.Message); return; }
        DefaultTerminalProfile(Pwsh7Installed() ? Pwsh7Guid : WinPsGuid);
    }

    static bool Pwsh7Installed()
    {
        // pwsh.exe on the PATH (the store version is an alias in WindowsApps), or in Program Files\PowerShell\7
        foreach (var dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            try { if (File.Exists(Path.Combine(dir.Trim('"'), "pwsh.exe"))) return true; } catch { }
        }
        return File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "PowerShell", "7", "pwsh.exe"));
    }

    const string Pwsh7Guid = "{3b0f7f5e-6d52-4f2c-9a4d-7c1e5a2b8d03}", WinPsGuid = "{3b0f7f5e-6d52-4f2c-9a4d-7c1e5a2b8d04}";

    void DefaultTerminalProfile(string guid)
    {
        // The settings.json of Windows Terminal (store, preview and unpackaged installs), which may carry comments: only the value of "defaultProfile" is replaced (or the key added), after a copy.
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        foreach (var file in new[]
        {
            Path.Combine(local, "Packages", "Microsoft.WindowsTerminal_8wekyb3d8bbwe", "LocalState", "settings.json"),
            Path.Combine(local, "Packages", "Microsoft.WindowsTerminalPreview_8wekyb3d8bbwe", "LocalState", "settings.json"),
            Path.Combine(local, "Microsoft", "Windows Terminal", "settings.json"),
        })
        {
            if (!File.Exists(file)) continue;
            if (o.DryRun) { log.Line("would make the TaDaMoo profile the default in " + file); continue; }
            try
            {
                string text = File.ReadAllText(file), back = file + ".before-tadamoo.bak";
                var key = new System.Text.RegularExpressions.Regex("(\"defaultProfile\"\\s*:\\s*\")[^\"]*(\")");
                string now = key.IsMatch(text) ? key.Replace(text, m => m.Groups[1].Value + guid + m.Groups[2].Value, 1)
                                               : System.Text.RegularExpressions.Regex.Replace(text, "^\\s*\\{", m => m.Value + "\n    \"defaultProfile\": \"" + guid + "\",", System.Text.RegularExpressions.RegexOptions.None);
                if (now == text) continue;
                if (!File.Exists(back)) File.Copy(file, back);
                File.WriteAllText(file, now, new UTF8Encoding(false));
                log.Line(Tr.T("Profilo predefinito di Windows Terminal: TaDaMoo CLI (copia in ", "Windows Terminal default profile: TaDaMoo CLI (copy in ") + back + ")");
            }
            catch (Exception e) { log.Line(Tr.T("Avviso: non riesco a cambiare il profilo predefinito in ", "Warning: cannot change the default profile in ") + file + ": " + e.Message); }
        }
    }

    void Compile()
    {
        // Precompiled here because the program folder is not writable afterwards: without it Python recompiles at every start.
        if (o.DryRun) return;
        int code = Run(VenvPy, "-m compileall -q -j 0 -x \"[\\\\/]tests[\\\\/]\" serve", o.Root, 600000);
        if (code != 0) log.Line($"compileall: code {code} (not fatal)");
        if (File.Exists(VoicePy))
        {
            code = Run(VoicePy, "-m compileall -q -j 0 -x \"[\\\\/]tests[\\\\/]\" voice", o.Root, 600000);
            if (code != 0) log.Line($"compileall voice: code {code} (not fatal)");
        }
    }

    // ------------------------------------------------------------------ voice service
    // The voice service runs in its own environment, voice\venv, where the desktop app looks for it first (tools/windows/desktop/
    // VoiceService.cs). PyTorch comes from its own index before the rest, so that openai-whisper does not pull the wrong build from PyPI. What is
    // downloaded depends on the card of this PC, which serve/hw_profile.py reads the way the Loader does: CUDA only with an NVIDIA card (PyTorch and
    // onnxruntime-gpu with the CUDA 12 libraries), DirectML with an AMD one, the CPU builds and no CUDA library otherwise.
    // A failure is told and does not stop the setup: TaDaMoo works without the voice.
    string hwProfile, torchIndex, onnxPackage;

    void ReadHardwareProfile()
    {
        if (hwProfile != null) return;
        var (code, outp) = Capture(VenvPy, "-m serve.hw_profile --json", 120000, o.Root);
        string line = outp.Split('\n').Select(l => l.Trim()).LastOrDefault(l => l.StartsWith("{"));
        if (code != 0 || line == null) throw new Exception(Tr.T("riconoscimento dell'hardware non riuscito: ", "reading the hardware failed: ") + outp.Trim());
        using var d = JsonDocument.Parse(line);
        hwProfile = d.RootElement.GetProperty("profile").GetString();
        torchIndex = d.RootElement.GetProperty("torch_index").GetString();
        onnxPackage = d.RootElement.GetProperty("onnxruntime").GetString();
        log.Line(Tr.T($"Hardware: profilo {hwProfile} (PyTorch da {torchIndex}, {onnxPackage})", $"Hardware: profile {hwProfile} (PyTorch from {torchIndex}, {onnxPackage})"));
    }
    static readonly string[] VoiceImportCheck = { "torch", "whisper", "sounddevice", "livekit.rtc", "bumble", "aiortc", "onnxruntime" };
    string VoiceVenv => Path.Combine(o.Root, "voice", "venv");
    string VoicePy => Path.Combine(VoiceVenv, "Scripts", "python.exe");

    void VoiceEnvironment(PyInfo py)
    {
        if (!string.Equals(o.Voice, "yes", StringComparison.OrdinalIgnoreCase)) { log.Line("voice service: not installed"); return; }
        string req = Path.Combine(o.Root, "voice", "requirements.txt");
        if (!File.Exists(req)) { log.Line(Tr.T("Servizio voce: voice\\requirements.txt manca, saltato.", "Voice service: voice\\requirements.txt is missing, skipped.")); return; }
        if (py.Minor > 13)
        {
            log.Line(Tr.T($"Avviso: il servizio voce vuole Python 3.10-3.13, qui c'è {py.Major}.{py.Minor}: non installato.",
                          $"Warning: the voice service needs Python 3.10-3.13, this is {py.Major}.{py.Minor}: not installed."));
            return;
        }
        string common = "-m pip install --disable-pip-version-check --no-warn-script-location --prefer-binary";
        if (o.DryRun)
        {
            log.Line($"would run: {py.Exe} -m venv \"{VoiceVenv}\"; pip install torch torchaudio --index-url <by the card: serve.hw_profile>; pip install -r voice\\requirements.txt; the onnxruntime of the card");
            return;
        }
        try
        {
            if (!File.Exists(VoicePy) || Capture(VoicePy, "-c \"import sys\"", 30000).Item1 != 0)
            {
                if (Directory.Exists(VoiceVenv)) Directory.Delete(VoiceVenv, true);
                if (Run(py.Exe, $"-m venv \"{VoiceVenv}\"", o.Root, 600000) != 0 || !File.Exists(VoicePy)) throw new Exception(Tr.T("creazione di voice\\venv non riuscita", "creating voice\\venv failed"));
            }
            ReadHardwareProfile();
            log.Line(Tr.T("PyTorch…", "PyTorch…"));
            if (Run(VoicePy, $"{common} torch torchaudio --index-url {torchIndex}", o.Root, 3600000) != 0) throw new Exception(Tr.T("PyTorch non installato", "PyTorch was not installed"));
            log.Line(Tr.T("Pacchetti del servizio voce…", "The voice service's packages…"));
            // An update installs only what is missing: pip would download the plain onnxruntime again, because it does not know that the card's one takes its place.
            string missing = Path.Combine(Path.GetTempPath(), "tadamoo-voice-missing.txt");
            bool asked = Run(VoicePy, $"-m serve.req_check \"{req}\" --out \"{missing}\"", o.Root, 120000) == 0 && File.Exists(missing);
            bool nothing = asked && new FileInfo(missing).Length == 0;
            if (!nothing && Run(VoicePy, $"{common} -r \"{(asked ? missing : req)}\"", o.Root, 3600000) != 0) throw new Exception(Tr.T("pacchetti non installati", "packages were not installed"));
            // The onnxruntime of the card: with an NVIDIA card onnxruntime-gpu and its CUDA 12 libraries (voice\requirements-nvidia.txt), with an AMD one
            // onnxruntime-directml, else the CPU one the other packages bring along. They are the same module in the same folder, so a different one is never
            // installed over another: the others come out first. This also corrects an environment made before (an update on a PC without an NVIDIA card
            // loses onnxruntime-gpu and the CUDA libraries, a download of gigabytes that nothing used).
            bool Has(string package) => Capture(VoicePy, $"-m pip show {package}", 120000).Item1 == 0;
            string[] cudaLibraries = { "nvidia-cuda-runtime-cu12", "nvidia-cublas-cu12", "nvidia-cudnn-cu12", "nvidia-cufft-cu12", "nvidia-curand-cu12", "nvidia-cuda-nvrtc-cu12", "nvidia-nvjitlink-cu12" };
            string[] runtimes = { "onnxruntime", "onnxruntime-gpu", "onnxruntime-directml" };
            bool plain = Has("onnxruntime"), gpu = Has("onnxruntime-gpu"), dml = Has("onnxruntime-directml");
            bool right = onnxPackage == "onnxruntime-gpu" ? gpu && !plain && !dml
                       : onnxPackage == "onnxruntime-directml" ? dml && !plain && !gpu
                       : plain && !gpu && !dml;
            if (!right)
            {
                Run(VoicePy, "-m pip uninstall -y " + string.Join(" ", runtimes), o.Root, 600000);
                string nvidiaReq = Path.Combine(o.Root, "voice", "requirements-nvidia.txt");
                bool done = onnxPackage == "onnxruntime-gpu" ? Run(VoicePy, $"{common} -r \"{nvidiaReq}\"", o.Root, 3600000) == 0
                                                             : Run(VoicePy, $"{common} {onnxPackage}", o.Root, 3600000) == 0;
                if (!done) throw new Exception(Tr.T($"{onnxPackage} non installato", $"{onnxPackage} was not installed"));
            }
            if (hwProfile != "blackwell" && hwProfile != "nvidia" && cudaLibraries.Any(Has))
                Run(VoicePy, "-m pip uninstall -y " + string.Join(" ", cudaLibraries), o.Root, 600000);
            var (c, text) = Capture(VoicePy, $"-c \"import {string.Join(", ", VoiceImportCheck)}; import torch; print('cuda', torch.cuda.is_available())\"", 300000);
            if (c != 0) throw new Exception(Tr.T("controllo dei pacchetti fallito: ", "package check failed: ") + text.Trim());
            log.Line(Tr.T("Servizio voce pronto (", "Voice service ready (") + text.Trim() + ").");
        }
        catch (Exception e)
        {
            log.Line(Tr.T($"Avviso: servizio voce non installato ({e.Message}); si può riprovare rilanciando il setup.",
                          $"Warning: the voice service was not installed ({e.Message}); run the setup again to retry."));
        }
    }

    // The heavy engines' environments (XTTS, Dia, ...) and the avatar's, made by serve/voice_engines_env.py from voice/engines/engines.json.
    // Only on request: they are tens of GB. A failure is told and does not stop the setup.
    void VoiceEngines()
    {
        string want = (o.Engines ?? "none").Trim();
        if (want == "none" || want.Length == 0) { log.Line("voice engines: not installed"); return; }
        if (!File.Exists(VoicePy)) { log.Line(Tr.T("Motori vocali: servono il servizio voce (--voice yes), saltati.", "Voice engines: they need the voice service (--voice yes), skipped.")); return; }
        string names = want == "all" ? "" : string.Join(" ", want.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(n => "--engine " + n));
        if (o.DryRun) { log.Line($"would run: {VoicePy} -m serve.voice_engines_env install {names}"); return; }
        log.Line(Tr.T("Ambienti dei motori vocali (decine di GB)…", "The voice engines' environments (tens of GB)…"));
        int code = Run(VoicePy, $"-m serve.voice_engines_env install {names}", o.Root, 14400000);
        log.Line(code == 0 ? Tr.T("Motori vocali pronti.", "Voice engines ready.")
                           : Tr.T($"Avviso: alcuni motori vocali non sono stati installati (codice {code}); si può riprovare con python -m serve.voice_engines_env install.",
                                  $"Warning: some voice engines were not installed (code {code}); retry with python -m serve.voice_engines_env install."));
    }

    // The voice models the person ticked, downloaded with the program's own downloader (every file fixed to a commit and hashed), each followed by the
    // Python environment it runs in. A failure is told and does not stop the setup: the same download is offered again in the program's pages.
    void VoiceModels()
    {
        string want = (o.VoiceModels ?? "none").Trim();
        if (want == "none" || want.Length == 0) { log.Line("voice models: not downloaded"); return; }
        var all = VoiceChoice.Load(o.Root);
        string ids = want == "all" ? string.Join(",", all.Select(c => c.Id)) : want;
        string accept = o.AcceptLicenses ? " --accept-licenses" : "";
        if (!File.Exists(VenvPy)) { log.Line(Tr.T("Modelli vocali: manca l'ambiente del server, saltati.", "Voice models: the server's environment is missing, skipped.")); return; }
        if (o.DryRun) { log.Line($"would run: {VenvPy} -m serve.voice_install --models {ids}{accept}"); return; }
        log.Line(Tr.T("Scarico i modelli vocali scelti e gli ambienti Python che richiedono (possono essere molti GB)…", "Downloading the voice models chosen and the Python environments they need (it can be many GB)…"));
        int code = Run(VenvPy, $"-m serve.voice_install --models {ids}{accept}", o.Root, 21600000);
        log.Line(code == 0 ? Tr.T("Modelli vocali pronti.", "Voice models ready.")
                           : Tr.T($"Avviso: alcuni modelli vocali non sono stati scaricati (codice {code}): si possono scaricare dalle pagine del programma, in Impostazioni > Voce.",
                                  $"Warning: some voice models were not downloaded (code {code}): they can be downloaded from the program's pages, in Settings > Voice."));
    }

    // ------------------------------------------------------------------ permissions
    void Permissions()
    {
        // The installed folder is read-only for users (programs, scripts, libraries cannot be replaced). The program writes
        // logs\, tadamoo.pid and tadamoo_config.json in it: logs\ is writable, and in the root a user can only create files.
        string users = "*S-1-5-32-545";
        string logs = Path.Combine(o.Root, "logs");
        if (o.DryRun) { log.Line($"would create {logs} writable for Users, and let Users create files in {o.Root} (no change to existing ones)"); return; }
        Directory.CreateDirectory(logs);
        IcaclsGrant(logs, $"{users}:(OI)(CI)M");
        IcaclsGrant(o.Root, $"{users}:(WD,AD)");
    }

    void DesktopHelper()
    {
        // The service runs outside the person's desktop (session 0): the desktop helper, started at their logon by a scheduled task, opens pages,
        // files and windows for it there. The task is for the account running this setup; a failure is told and does not stop the setup.
        if (o.DryRun) { log.Line($"would run: {VenvPy} -m tadamoo.desktop.helper --register"); return; }
        int code = Run(VenvPy, "-m tadamoo.desktop.helper --register", o.Root, 120000);
        if (code != 0) log.Line(Tr.T($"Avviso: il ponte verso il desktop non è stato registrato (codice {code}): si registra dopo con 'python -m tadamoo.desktop.helper --register'.",
                                     $"Warning: the bridge to the desktop was not registered (code {code}): register it later with 'python -m tadamoo.desktop.helper --register'."));
    }

    void Manager()
    {
        // The tray icon and the supervisor service: Install-Supervisor.ps1 with the programs the setup carries (-NoBuild). It asks the account's
        // password once, in Windows' own dialog; a failure is told and does not stop the setup.
        if (!string.Equals(o.Manager, "yes", StringComparison.OrdinalIgnoreCase)) { log.Line("manager: not installed"); return; }
        string script = Path.Combine(o.Root, "tools", "windows", "supervisor", "Install-Supervisor.ps1");
        if (!File.Exists(script)) { log.Line(Tr.T("Gestore: Install-Supervisor.ps1 manca, saltato.", "Manager: Install-Supervisor.ps1 is missing, skipped.")); return; }
        if (o.DryRun) { log.Line($"would run: powershell -File \"{script}\" -NoBuild"); return; }
        int code = Run("powershell.exe", $"-NoProfile -ExecutionPolicy Bypass -File \"{script}\" -NoBuild", o.Root, 900000);
        if (code != 0) log.Line(Tr.T($"Avviso: il gestore non è stato installato (codice {code}): si installa dopo con tools\\windows\\supervisor\\Install-Supervisor.ps1 -NoBuild da PowerShell come amministratore.",
                                     $"Warning: the manager was not installed (code {code}): install it later with tools\\windows\\supervisor\\Install-Supervisor.ps1 -NoBuild from an elevated PowerShell."));
    }

    void PhoneRadio()
    {
        // WinUSB on the radio the person chose; a failure is told and does not stop the setup.
        string id = o.PhoneRadio;
        if (string.IsNullOrEmpty(id) || id.Equals("none", StringComparison.OrdinalIgnoreCase)) { log.Line("phone radio: none"); return; }
        if (o.DryRun) { log.Line($"would put WinUSB on {id}"); return; }
        try
        {
            bool reboot = BluetoothRadio.UseWinUsb(id, log.Line);
            log.Line(reboot ? Tr.T("Radio pronta dopo il riavvio del PC.", "The radio is ready after a restart.") : Tr.T("Radio pronta.", "The radio is ready."));
        }
        catch (Exception e)
        {
            log.Line(Tr.T($"Avviso: la radio Bluetooth non è stata preparata ({e.Message}).", $"Warning: the Bluetooth radio was not prepared ({e.Message})."));
        }
    }

    void IcaclsGrant(string path, string grant)
    {
        int code = Run("icacls.exe", $"\"{path}\" /grant \"{grant}\"", o.Root, 120000);
        if (code != 0) throw new Exception(Tr.T($"Permessi su {path} non impostati (codice {code}).", $"Permissions on {path} were not set (code {code})."));
    }

    void Cleanup()
    {
        if (o.KeepFiles || o.DryRun || !Directory.Exists(SetupDir)) return;
        try { Directory.Delete(SetupDir, true); log.Line(Tr.T("Tolti i file temporanei dell'installazione (setup\\).", "Removed the installer's temporary files (setup\\).")); }
        catch (Exception e) { log.Line("setup\\ not removed: " + e.Message); }
    }

    // ------------------------------------------------------------------ processes
    static string Sha256(string path)
    {
        using var f = File.OpenRead(path);
        return Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(f)).ToLowerInvariant();
    }

    static ProcessStartInfo Psi(string exe, string args, string cwd)
    {
        var psi = new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = cwd ?? Environment.CurrentDirectory, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
        foreach (var v in new[] { "PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "VIRTUAL_ENV", "PIP_REQUIRE_VIRTUALENV" }) psi.Environment.Remove(v);
        psi.Environment["PYTHONUTF8"] = "1";
        psi.Environment["PYTHONIOENCODING"] = "utf-8";
        return psi;
    }

    /// <summary>Runs a program, writes each output line to the log, returns its exit code (-1: timed out).</summary>
    int Run(string exe, string args, string cwd, int timeoutMs)
    {
        log.Line($"> {Path.GetFileName(exe)} {args}");
        using var p = Process.Start(Psi(exe, args, cwd));
        p.OutputDataReceived += (_, e) => { if (e.Data != null) log.Line("  " + e.Data); };
        p.ErrorDataReceived += (_, e) => { if (e.Data != null) log.Line("  " + e.Data); };
        p.BeginOutputReadLine(); p.BeginErrorReadLine();
        if (!p.WaitForExit(timeoutMs)) { try { p.Kill(true); } catch { } log.Line("  timed out"); return -1; }
        p.WaitForExit();
        return p.ExitCode;
    }

    /// <summary>Runs a program quietly and returns its exit code and output (a missing program is code -2).</summary>
    static (int, string) Capture(string exe, string args, int timeoutMs, string cwd = null)
    {
        try
        {
            using var p = Process.Start(Psi(exe, args, cwd));
            var err = p.StandardError.ReadToEndAsync();
            var outp = p.StandardOutput.ReadToEndAsync();
            if (!p.WaitForExit(timeoutMs)) { try { p.Kill(true); } catch { } return (-1, ""); }
            return (p.ExitCode, outp.Result + err.Result);
        }
        catch (Exception) { return (-2, ""); }
    }
}
