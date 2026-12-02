// The language of the texts of the desktop programs (the window and the tray icon).
using System.Text.Json;

namespace TaDaMooDesktop;

/// <summary>The language of the app's texts, Italian or English: --lang, else TADAMOO_LANG, else the user's choice in
/// prefs.json (the web page's Settings; serve/lang.py), else English. Children (the server, the scripts) get
/// TADAMOO_LANG when --lang is given.</summary>
static class Tr
{
    public static string Code = "en";

    public static void Init(string arg)
    {
        string Valid(string v) => v != null && (v.ToLowerInvariant() == "it" || v.ToLowerInvariant() == "en") ? v.ToLowerInvariant() : null;
        string chosen = Valid(arg) ?? Valid(Environment.GetEnvironmentVariable("TADAMOO_LANG"));
        if (chosen == null)
        {
            try
            {
                string data = Environment.GetEnvironmentVariable("TADAMOO_DATA");
                if (string.IsNullOrEmpty(data)) data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "TaDaMoo");
                string prefs = Path.Combine(data, "prefs.json");
                if (File.Exists(prefs) && JsonDocument.Parse(File.ReadAllText(prefs)).RootElement.TryGetProperty("lang", out var l) &&
                    l.ValueKind == JsonValueKind.String) chosen = Valid(l.GetString());
            }
            catch { }
        }
        Code = chosen ?? "en";
        if (Valid(arg) != null) Environment.SetEnvironmentVariable("TADAMOO_LANG", Code);
    }

    public static string T(string it, string en) => Code == "it" ? it : en;
}
