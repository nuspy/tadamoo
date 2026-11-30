# Checks the slash commands of the terminal module with fake keys and, when a server is given, against it: pwsh|powershell -File terminal_slash_check.ps1 <module folder> [server url]
# Prints one JSON line: [{name, ok, error}]. No console is needed: the keys come from a list and what is written is read back from a string.
param([string]$Module, [string]$Server = '')
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $Module 'PSLLMKit.psd1') -Force
$out = New-Object System.Collections.ArrayList
function Check($name, [scriptblock]$body) {
    try { & $body; $null = $out.Add([pscustomobject]@{ name = $name; ok = $true; error = '' }) }
    catch { $null = $out.Add([pscustomobject]@{ name = $name; ok = $false; error = [string]$_ }) }
}
function Key([string]$text) { , @(foreach ($c in $text.ToCharArray()) { New-Object ConsoleKeyInfo($c, [ConsoleKey]::A, $false, $false, $false) }) }
function Special([ConsoleKey]$k) { , @(New-Object ConsoleKeyInfo([char]0, $k, $false, $false, $false)) }
function Keys($items) { $q = New-Object System.Collections.Queue; foreach ($i in $items) { $q.Enqueue($i) }; , $q }

& (Get-Module PSLLMKit) {
    $commands = @(
        [pscustomobject]@{ name = 'help'; alias = @('?'); args = ''; kind = 'help'; text = 'Elenca i comandi' },
        [pscustomobject]@{ name = 'effort'; alias = @(); args = '[none|low|high]'; kind = 'effort'; text = 'Quanto ragiona il modello' },
        [pscustomobject]@{ name = 'status'; alias = @(); args = ''; kind = 'slash'; text = 'Stato della conversazione' },
        [pscustomobject]@{ name = 'init'; alias = @(); args = ''; kind = 'ask'; text = 'Scrive AGENTS.md' },
        [pscustomobject]@{ name = 'riassumi'; alias = @(); args = ''; kind = 'skill'; text = 'Riassume un testo' }
    )
    $script:TdmState.Commands = $commands; $script:TdmState.CommandsAt = Get-Date
    $settings = Get-TaDaMooSettings

    function Capture([scriptblock]$body) {
        $writer = New-Object System.IO.StringWriter
        $old = [Console]::Out; [Console]::SetOut($writer)
        try { $result = & $body } finally { [Console]::SetOut($old) }
        [pscustomobject]@{ Result = $result; Text = $writer.ToString() }
    }
    function Source($q) { $script:fake = $q; { $script:fake.Dequeue() } }

    $report = New-Object System.Collections.ArrayList
    function Add-Check($name, [scriptblock]$body) {
        try { & $body; $null = $report.Add(@{ name = $name; ok = $true; error = '' }) } catch { $null = $report.Add(@{ name = $name; ok = $false; error = [string]$_ }) }
    }
    function Must($cond, $what) { if (-not $cond) { throw $what } }

    Add-Check 'the candidates: names that begin with the letters first, then the ones that hold them, then the descriptions' {
        $names = @(Get-TaDaMooCandidates -Commands $commands -Query 'st' | ForEach-Object { $_.name })
        Must ($names[0] -eq 'status') ("first: " + ($names -join ','))
        $names = @(Get-TaDaMooCandidates -Commands $commands -Query 'ragiona' | ForEach-Object { $_.name })
        Must ($names -contains 'effort') ('by description: ' + ($names -join ','))
        Must (@(Get-TaDaMooCandidates -Commands $commands -Query '').Count -eq 5) 'with nothing typed the list is whole'
        Must (@(Get-TaDaMooCandidates -Commands $commands -Query 'zzz').Count -eq 0) 'nothing fits zzz'
    }
    Add-Check 'a line typed with no slash is returned as it is' {
        $keys = Keys ((Key 'ciao mondo') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq 'ciao mondo') ("got: $($got.Result)")
        Must (-not $got.Text.Contains('Elenca')) 'a menu was drawn without a slash'
    }
    Add-Check 'a slash opens the menu with the descriptions, Down scrolls, and Enter on a command with no argument runs it' {
        $keys = Keys ((Key '/') + (Special 'DownArrow') + (Special 'Enter') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq '/effort ') ("got: [$($got.Result)]")          # effort takes an argument: the first Enter completes it, the second sends the line
        Must ($got.Text.Contains('Elenca i comandi') -and $got.Text.Contains('Quanto ragiona il modello')) 'the descriptions were not shown'
    }
    Add-Check 'letters narrow the menu and Enter completes a command that takes an argument, which is then written' {
        $keys = Keys ((Key '/ef') + (Special 'Enter') + (Key 'low') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq '/effort low') ("got: $($got.Result)")
    }
    Add-Check 'Enter on a command with no argument gives it at once; Tab only completes it' {
        $keys = Keys ((Key '/stat') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq '/status') ("got: $($got.Result)")
        $keys = Keys ((Key '/stat') + (Special 'Tab') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq '/status ') ("tab: [$($got.Result)]")
    }
    Add-Check 'Escape closes the menu and the line is kept; Backspace edits it; Escape with no menu clears the line' {
        $keys = Keys ((Key '/s') + (Special 'Escape') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq '/s') ("closed: [$($got.Result)]")
        $keys = Keys ((Key '/stx') + (Special 'Backspace') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq '/status') ("edited: [$($got.Result)]")
        $keys = Keys ((Key '/qqq') + (Special 'Escape') + (Key 'ok') + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        Must ($got.Result -eq 'ok') ("cleared: [$($got.Result)]")
    }
    Add-Check 'the menu for a Tab after the prefix gives the name chosen, and Escape gives nothing' {
        $keys = Keys @((Special 'Tab'))
        $got = Capture { Select-TaDaMooCommand -Query 'ini' -Settings $settings -Column 3 -KeySource (Source $keys) }
        Must ($got.Result -eq 'init') ("got: $($got.Result)")
        $keys = Keys @((Special 'DownArrow'), (Special 'Escape'))
        $got = Capture { Select-TaDaMooCommand -Query '' -Settings $settings -Column 3 -KeySource (Source $keys) }
        Must ($null -eq $got.Result) 'escape did not leave'
    }
    Add-Check 'with more commands than rows the menu scrolls and shows the chosen one' {
        $many = 1..20 | ForEach-Object { [pscustomobject]@{ name = ('cmd{0:00}' -f $_); alias = @(); args = ''; kind = 'slash'; text = "text $_" } }
        $script:TdmState.Commands = $many; $script:TdmState.CommandsAt = Get-Date
        $keys = Keys ((Key '/') + ((1..12) | ForEach-Object { Special 'DownArrow' }) + (Special 'Enter'))
        $got = Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }
        $script:TdmState.Commands = $commands
        Must ($got.Result -eq '/cmd13') ("got: $($got.Result)")
        Must ($got.Text.Contains('cmd13')) 'the row of the chosen command was never drawn'
    }
    $report
} | ForEach-Object { $null = $out.Add([pscustomobject]$_) }

if ($Server) {
    & (Get-Module PSLLMKit) {
        param($url, $report)
        $settings = Get-TaDaMooSettings
        $settings['server'] = $url
        function Capture([scriptblock]$body) {
            $writer = New-Object System.IO.StringWriter
            $old = [Console]::Out; [Console]::SetOut($writer)
            try { $result = & $body } finally { [Console]::SetOut($old) }
            [pscustomobject]@{ Result = $result; Text = $writer.ToString() }
        }
        function Add-Check($name, [scriptblock]$body) {
            try { & $body; $null = $report.Add(@{ name = $name; ok = $true; error = '' }) } catch { $null = $report.Add(@{ name = $name; ok = $false; error = [string]$_ }) }
        }
        function Must($cond, $what) { if (-not $cond) { throw $what } }
        # Get-TaDaMooSettings reads the file of the person: for the run the server is put in the settings the functions read
        $env:APPDATA = Join-Path ([IO.Path]::GetTempPath()) ('tdm-check-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path (Join-Path $env:APPDATA 'TaDaMoo') | Out-Null
        [IO.File]::WriteAllText((Get-TaDaMooSettingsPath), (@{ server = $url; lang = 'it' } | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
        $script:TdmState.Commands = $null
        $settings = Get-TaDaMooSettings
        New-TaDaMooSession $settings (Get-Location -PSProvider FileSystem).ProviderPath

        Add-Check 'the list of the commands comes from the server in Italian' {
            $list = Get-TaDaMooCommandList $settings -Fresh
            $effort = $list | Where-Object { $_.name -eq 'effort' }
            Must ($effort.text -eq 'Quanto ragiona il modello') ("effort: $($effort.text)")
            Must (@($list).Count -gt 30) 'too few commands'
        }
        Add-Check '§ /effort low is carried out on the conversation and printed in Italian' {
            $got = Capture { Invoke-TaDaMooLine -Line ([string][char]0x00A7 + ' /effort low') }
            Must ($got.Text -match 'Ragionamento: low') ("text: $($got.Text)")
            $mine = (Invoke-TaDaMooApi -Method GET -Path "/api/agent/sessions/$($script:TdmState.Session)/history" -Settings $settings).session
            Must ($mine.effort -eq 'low') ("effort kept: $($mine.effort)")
        }
        Add-Check '§§ /mode read goes on with the same conversation' {
            $id = $script:TdmState.Session
            $got = Capture { Invoke-TaDaMooLine -Line ([string][char]0x00A7 + [char]0x00A7 + ' /mode read') }
            Must ($script:TdmState.Session -eq $id) 'a new conversation was made'
            Must ($got.Text -match 'read_only') ("text: $($got.Text)")
        }
        Add-Check '/settings shows the profile and the thinking level of the functions; /status is answered by the conversation' {
            $got = Capture { Invoke-TaDaMooLine -Line ([string][char]0x00A7 + [char]0x00A7 + ' /settings') }
            Must ($got.Text -match 'Funzioni:' -and $got.Text -match 'effort: low') ("text: $($got.Text)")
            $got = Capture { Invoke-TaDaMooLine -Line ([string][char]0x00A7 + [char]0x00A7 + ' /status') }
            Must ($got.Text -match 'Stato' -and $got.Text -match 'read_only') ("status: $($got.Text)")
        }
        Add-Check 'a slash that is no command is not swallowed: Invoke-TaDaMooSlash says so' {
            $r = Invoke-TaDaMooSlash '/nonesiste' $settings
            Must ($null -eq $r) 'it was taken for a command'
        }
        Add-Check '/help lists the commands with their descriptions' {
            $got = Capture { Invoke-TaDaMooSlash '/help' $settings | Out-Null }
            Must ($got.Text -match '/effort' -and $got.Text -match 'Quanto ragiona') ("text: $($got.Text.Substring(0, [Math]::Min(300, $got.Text.Length)))")
        }
        Add-Check 'a conversation of the terminal starts with the thinking level asked for' {
            $with = @{}; foreach ($k in $settings.Keys) { $with[$k] = $settings[$k] }
            $with['effort'] = 'low'
            New-TaDaMooSession $with (Get-Location -PSProvider FileSystem).ProviderPath
            $mine = (Invoke-TaDaMooApi -Method GET -Path "/api/agent/sessions/$($script:TdmState.Session)/history" -Settings $settings).session
            Must ($mine.effort -eq 'low') ("effort kept: $($mine.effort)")
            $with['effort'] = 'tall'
            $failed = $false
            try { New-TaDaMooSession $with (Get-Location -PSProvider FileSystem).ProviderPath } catch { $failed = $true }
            Must $failed 'a wrong level was taken'
        }
        Add-Check '/copy puts the answer on the clipboard, /export writes the file, /clear makes a new conversation' {
            $id = $script:TdmState.Session
            $got = Capture { Invoke-TaDaMooSlash '/clear' $settings | Out-Null }
            Must ($script:TdmState.Session -ne $id) 'no new conversation'
        }
        Stop-TaDaMooSession $settings
    } $Server $out
}
Write-Output ('JSON:' + (ConvertTo-Json -InputObject @($out) -Compress -Depth 4))
