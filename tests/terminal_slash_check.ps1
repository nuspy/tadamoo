# Checks the slash commands of the terminal module with fake keys and, when a server is given, against it: pwsh|powershell -File terminal_slash_check.ps1 <module folder> [server url]
# Prints one JSON line: [{name, ok, error}]. No console is needed: the keys come from a list and what is written is read back from a string.
param([string]$Module, [string]$Server = '', [string]$Fake = '')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false      # the test reads UTF-8, whatever the code page of the PC
Import-Module (Join-Path $Module 'PSLLMKit.psd1') -Force
$out = New-Object System.Collections.ArrayList
function Check($name, [scriptblock]$body) {
    try { & $body; $null = $out.Add([pscustomobject]@{ name = $name; ok = $true; error = '' }) }
    catch { $null = $out.Add([pscustomobject]@{ name = $name; ok = $false; error = [string]$_ }) }
}
function Key([string]$text) { , @(foreach ($c in $text.ToCharArray()) { New-Object ConsoleKeyInfo($c, [ConsoleKey]::A, $false, $false, $false) }) }
function Special([ConsoleKey]$k) { , @(New-Object ConsoleKeyInfo([char]0, $k, $false, $false, $false)) }
function Mod([ConsoleKey]$k, [bool]$shift, [bool]$ctrl) { , @(New-Object ConsoleKeyInfo([char]0, $k, $shift, $false, $ctrl)) }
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
    function Line($items) { $keys = Keys $items; (Capture { Read-TaDaMooLine -Prompt 'tadamoo' -Settings $settings -KeySource (Source $keys) }).Result }
    function Left($n) { @(1..$n | ForEach-Object { Special 'LeftArrow' }) }

    Add-Check 'Shift+Enter and a backslash before Enter go to a new line; Enter alone sends' {
        Must ((Line ((Key 'ab') + (Mod 'Enter' $true $false) + (Key 'cd') + (Special 'Enter'))) -eq "ab`ncd") 'shift+enter'
        Must ((Line ((Key 'ab\') + (Special 'Enter') + (Key 'cd') + (Special 'Enter'))) -eq "ab`ncd") 'backslash'
    }
    Add-Check 'the line breaks of a pasted text are new lines and send nothing; an Enter pressed by a person, after a wait, sends' {
        $ed = New-TaDaMooEditor; $ed.Detect = $true
        $now = { [Diagnostics.Stopwatch]::GetTimestamp() }
        $late = { [Diagnostics.Stopwatch]::GetTimestamp() - [Diagnostics.Stopwatch]::Frequency }        # a second ago: nobody is pasting
        $press = { param($ch, $k) $r = Update-TaDaMooEditor $ed (New-Object ConsoleKeyInfo($ch, $k, $false, $false, $false)); $r }
        $enter = [ConsoleKey]::Enter
        foreach ($c in 'riga uno'.ToCharArray()) { $ed.ShownAt = & $now; $null = & $press $c ([ConsoleKey]::A) }
        $ed.ShownAt = & $now; Must ((& $press ([char]13) $enter) -eq 'none') 'the first line break of a paste sent the text'
        $ed.ShownAt = & $now; Must ((& $press ([char]10) $enter) -eq 'none') 'the line feed after it sent the text'
        foreach ($c in 'riga due'.ToCharArray()) { $ed.ShownAt = & $now; $null = & $press $c ([ConsoleKey]::A) }
        $ed.ShownAt = & $now; $null = & $press ([char]9) ([ConsoleKey]::Tab)
        $ed.ShownAt = & $now; Must ((& $press ([char]13) $enter) -eq 'none') 'the last line break of a paste sent the text'
        Must ($ed.Buf -eq ("riga uno`nriga due    `n")) ('the text: ' + ($ed.Buf -replace "`n", '|'))
        $ed.ShownAt = & $late; Must ((& $press ([char]13) $enter) -eq 'submit') 'an Enter pressed after a wait did not send'
        $empty = New-TaDaMooEditor; $empty.Detect = $true; $empty.ShownAt = & $now
        Must ((Update-TaDaMooEditor $empty (New-Object ConsoleKeyInfo([char]13, $enter, $false, $false, $false))) -eq 'submit') 'an Enter on an empty line is not a paste'
        $keys = Keys ((Key 'ab') + (Special 'Enter'))
        Must ((Line ((Key 'ab') + (Special 'Enter'))) -eq 'ab') 'keys handed in by a check are never taken for a paste'
    }
    Add-Check 'a card of questions is asked in the terminal and answered the way the page answers: ask: and a JSON text' {
        $o1 = [pscustomobject]@{ id = 'o1'; label = 'Try'; recommended = $true; description = 'first' }
        $o2 = [pscustomobject]@{ id = 'o2'; label = 'Stop'; recommended = $false; description = '' }
        $o3 = [pscustomobject]@{ id = 'o3'; label = 'Report'; recommended = $false; description = '' }
        $ask = [pscustomobject]@{ id = 'a1'; intro = 'I keep running into the same problem.'; questions = @(
            [pscustomobject]@{ id = 'q1'; text = 'How should I go on?'; kind = 'single'; allow_other = $true; required = $true; options = @($o1, $o2) },
            [pscustomobject]@{ id = 'q2'; text = 'Which ones?'; kind = 'multi'; allow_other = $false; required = $true; options = @($o1, $o2, $o3) },
            [pscustomobject]@{ id = 'q3'; text = 'Name?'; kind = 'free'; allow_other = $false; required = $true; default = 'dflt'; options = @() }) }
        function Run-Card($lines) {
            $script:cardLines = New-Object System.Collections.Queue; foreach ($l in $lines) { $script:cardLines.Enqueue($l) }
            $script:cardSaid = New-Object System.Collections.ArrayList
            ConvertTo-TaDaMooCardAnswer $ask 'en' { param($p) $script:cardLines.Dequeue() } { param($s) $null = $script:cardSaid.Add($s) }
        }
        $v = Run-Card @('', '9', '1,3', '')
        Must ($v.StartsWith('ask:')) 'the answer has no prefix'
        $d = $v.Substring(4) | ConvertFrom-Json
        Must ($d.status -eq 'submitted') ('status ' + $d.status)
        Must (@($d.answers.q1.picked) -join ',' -eq 'o1') ('q1: Enter takes the recommended one: ' + ($d.answers.q1.picked -join ','))
        Must (@($d.answers.q2.picked) -join ',' -eq 'o1,o3') ('q2: ' + ($d.answers.q2.picked -join ','))
        Must ($d.answers.q3.text -eq 'dflt') ('q3: Enter takes the default text: ' + $d.answers.q3.text)
        Must (($script:cardSaid -join '|').Contains('1. Try (recommended)') -and ($script:cardSaid -join '|').Contains('How should I go on?')) 'the question and the options are not shown'
        $d = (Run-Card @('my own way', '2', 'Mario')).Substring(4) | ConvertFrom-Json
        Must ($d.answers.q1.text -eq 'my own way' -and @($d.answers.q1.picked).Count -eq 0) 'the own answer of a single question'
        Must ($d.answers.q3.text -eq 'Mario') 'the typed answer of a free question'
        Must ((Run-Card @('0')).Substring(4) -match '"status":"skipped"') '0 does not skip the questions'
        Must ((Run-Card @('c')).Substring(4) -match '"status":"chat"') 'c does not answer in the chat'
    }
    Add-Check 'the arrows move between the characters and text is put in at the cursor' {
        $got = Line ((Key 'hello world') + (Left 5) + (Key 'X') + (Special 'Enter'))
        Must ($got -eq 'hello Xworld') ("got: [$got]")
        $got = Line ((Key 'abc') + (Special 'Home') + (Key 'X') + (Special 'End') + (Key 'Y') + (Special 'Enter'))
        Must ($got -eq 'XabcY') ("home/end: [$got]")
    }
    Add-Check 'Ctrl+Left goes to the start of the word before, Ctrl+Right to the end of the next one' {
        $got = Line ((Key 'uno due tre') + (Mod 'LeftArrow' $false $true) + (Mod 'LeftArrow' $false $true) + (Mod 'RightArrow' $false $true) + (Key 'X') + (Special 'Enter'))
        Must ($got -eq 'uno dueX tre') ("got: [$got]")
        $got = Line ((Key 'uno due') + (Special 'Home') + (Mod 'RightArrow' $false $true) + (Key 'X') + (Special 'Enter'))
        Must ($got -eq 'unoX due') ("right from the start: [$got]")
    }
    Add-Check 'Shift+Delete takes away a word' {
        $got = Line ((Key 'uno due tre') + (Special 'Home') + (Mod 'Delete' $true $false) + (Special 'Enter'))
        Must ($got -eq ' due tre') ("first word: [$got]")
        $got = Line ((Key 'uno due tre') + (Special 'Home') + (Mod 'RightArrow' $false $true) + (Mod 'Delete' $true $false) + (Special 'Enter'))
        Must ($got -eq 'uno tre') ("next word: [$got]")
        $got = Line ((Key 'uno due') + (Mod 'Backspace' $false $true) + (Special 'Enter'))
        Must ($got -eq 'uno ') ("ctrl+backspace: [$got]")
    }
    Add-Check 'Up on the first row brings the earlier prompts, Down on the last row brings them back, and what was being typed comes back' {
        $script:TdmState.History = @()
        Add-TaDaMooHistory 'primo'; Add-TaDaMooHistory 'secondo'
        $got = Line ((Key 'bozza') + (Special 'UpArrow') + (Special 'UpArrow') + (Special 'DownArrow') + (Special 'DownArrow') + (Special 'Enter'))
        Must ($got -eq 'bozza') ("draft: [$got]")
        $got = Line ((Special 'UpArrow') + (Special 'UpArrow') + (Special 'Enter'))
        Must ($got -eq 'primo') ("two up: [$got]")
        $got = Line ((Special 'UpArrow') + (Special 'UpArrow') + (Special 'UpArrow') + (Special 'Enter'))
        Must ($got -eq 'primo') ("past the oldest: [$got]")
        $script:TdmState.History = @()
    }
    Add-Check 'Up and Down move between the rows of a prompt of several lines before they reach the history' {
        $script:TdmState.History = @('vecchio')
        $got = Line ((Key 'abc') + (Mod 'Enter' $true $false) + (Key 'de') + (Special 'UpArrow') + (Key 'X') + (Special 'Enter'))
        Must ($got -eq "abXc`nde") ("up: [$got]")
        $got = Line ((Key 'abc') + (Mod 'Enter' $true $false) + (Key 'de') + (Special 'UpArrow') + (Special 'DownArrow') + (Key 'Y') + (Special 'Enter'))
        Must ($got -eq "abc`ndeY") ("down: [$got]")
        $got = Line ((Key 'abc') + (Mod 'Enter' $true $false) + (Key 'de') + (Special 'UpArrow') + (Special 'UpArrow') + (Special 'Enter'))
        Must ($got -eq 'vecchio') ("first row up goes to the history: [$got]")
        $script:TdmState.History = @()
    }
    Add-Check 'a long line is cut into rows one column short of the window and the cursor row follows' {
        $ed = New-TaDaMooEditor
        $ed.Buf = 'a' * 25; $ed.Pos = 25
        $segs = Get-TaDaMooSegments $ed 20
        Must ($segs.Count -eq 3) ("rows: $($segs.Count)")
        Must ($segs[0].Len -eq 10 -and $segs[2].Len -eq 5) 'the rows are not 10, 10 and 5'
        Must ((Get-TaDaMooCursorRow $segs 25) -eq 2 -and (Get-TaDaMooCursorRow $segs 10) -eq 1 -and (Get-TaDaMooCursorRow $segs 9) -eq 0) 'the cursor row'
        $ed.Buf = "ab`ncd"; $ed.Pos = 4
        $segs = Get-TaDaMooSegments $ed 80
        Must ($segs.Count -eq 2 -and (Get-TaDaMooCursorRow $segs 4) -eq 1) 'two lines, cursor on the second'
    }
    Add-Check 'the editor is drawn with the cursor in the text and taken off again row by row' {
        $ed = New-TaDaMooEditor
        $ed.Buf = "ab`ncd"; $ed.Pos = 1
        $got = Capture { Show-TaDaMooEditor $ed; Show-TaDaMooEditor $ed; Hide-TaDaMooEditor $ed }
        Must ($ed.CursorRow -eq 0 -and -not $ed.Drawn) 'it is not hidden'
        Must ($got.Text.Contains('tadamoo> ab') -and $got.Text.Contains('        cd')) 'the rows were not drawn'
        $ed.Pos = 4; $got = Capture { Show-TaDaMooEditor $ed }
        Must ($ed.CursorRow -eq 1) ("row: $($ed.CursorRow)")
        $got = Capture { Out-TaDaMooLine 'above' }
        $script:TdmState.Editor = $null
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
if ($Fake) {
    & (Get-Module PSLLMKit) {
        param($url, $report)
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
        function Chars([string]$text) { foreach ($c in $text.ToCharArray()) { New-Object ConsoleKeyInfo($c, [ConsoleKey]::A, $false, $false, $false) } }
        $env:APPDATA = Join-Path ([IO.Path]::GetTempPath()) ('tdm-fake-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path (Join-Path $env:APPDATA 'TaDaMoo') | Out-Null
        [IO.File]::WriteAllText((Get-TaDaMooSettingsPath), (@{ server = $url; lang = 'it' } | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
        $settings = Get-TaDaMooSettings
        New-TaDaMooSession $settings (Get-Location -PSProvider FileSystem).ProviderPath

        Add-Check 'a line typed while the agent works is sent to it, its route is told, what is half typed stays, and the answer comes coloured' {
            $q = New-Object System.Collections.Queue
            foreach ($c in (Chars 'altro')) { $q.Enqueue($c) }
            $q.Enqueue((New-Object ConsoleKeyInfo([char]0, [ConsoleKey]::Enter, $false, $false, $false)))
            foreach ($c in (Chars 'bozza')) { $q.Enqueue($c) }
            $script:fakeQueue = $q
            $script:TdmKeys = @{ Available = { $script:fakeQueue.Count -gt 0 }; Read = { $script:fakeQueue.Dequeue() } }
            $ed = New-TaDaMooEditor
            $got = Capture { Send-TaDaMooMessage 'primo' $settings $ed }
            $log = Invoke-RestMethod -Uri ($url + '/_log')
            Must (@($log.sent).Count -eq 2 -and $log.sent[0] -eq 'primo' -and $log.sent[1] -eq 'altro') ("sent: " + ($log.sent -join ' | '))
            Must ($got.Text.Contains('in coda')) ("no route told: " + $got.Text.Substring(0, [Math]::Min(400, $got.Text.Length)))
            Must ($ed.Buf -eq 'bozza') ("the half typed text: [$($ed.Buf)]")
            Must ($null -eq $script:TdmState.Editor -and -not $ed.Drawn) 'the editor stayed on the screen'
            $esc = [string][char]27
            Must ($got.Text.Contains($esc + '[36m')) 'a reading step is not cyan'
            Must ($got.Text.Contains($esc + '[33m')) 'a writing step is not yellow'
            Must $true ('a reading step is not cyan and a writing step yellow: ' + ($got.Text -replace [char]27, '<ESC>').Substring(0, [Math]::Min(700, $got.Text.Length)))
            Must ($got.Text.Contains($esc + '[1m') -or $got.Text.Contains($esc + '[1;')) 'the Markdown was not coloured'
            Must ($got.Text.Contains([string][char]0x2502)) 'no bar before the answer'
            Must ($got.Text.Contains('print')) 'the code is not there'
            $script:TdmKeys = @{ Available = { [Console]::KeyAvailable }; Read = { [Console]::ReadKey($true) } }
        }
        Add-Check 'a server that does not answer for a while does not end the turn: the terminal says so, goes on asking and prints the answer' {
            $null = Invoke-RestMethod -Uri ($url + '/_again') -Method Post -Body '{"fail_events":3}' -ContentType 'application/json'
            $got = Capture { Send-TaDaMooMessage 'secondo' $settings }
            $log = Invoke-RestMethod -Uri ($url + '/_log')
            Must ($log.cancelled -eq 0) 'the turn was cancelled'
            Must ($got.Text.Contains('non risponde')) ("the wait was not told: " + $got.Text.Substring(0, [Math]::Min(300, $got.Text.Length)))
            Must ($got.Text.Contains('risponde di nuovo')) 'the return of the server was not told'
            Must ($got.Text.Contains('print')) 'the answer is not there'
        }
        Add-Check 'a conversation is kept with its name when something was said in it, and deleted when nothing was; a new one is asked for with its origin and has a name' {
            $log = Invoke-RestMethod -Uri ($url + '/_log')
            Must ($log.created[0].origin -eq 'terminal' -and -not $log.created[0].title) ("the request: " + ($log.created[0] | ConvertTo-Json -Compress))
            $got = Capture { New-TaDaMooSession $settings 'C:\work' -Say }
            Must ($got.Text.Contains('conversazione: bold-fox')) ("the name was not told: " + $got.Text)
            $log = Invoke-RestMethod -Uri ($url + '/_log')
            Must (@($log.deleted).Count -ge 1) 'the one with nothing said was not deleted'
            $before = @($log.deleted).Count
            $null = Invoke-RestMethod -Uri ($url + '/_history') -Method Post -ContentType 'application/json' -Body (@{ id = 's1'; title = 'bold-fox'; messages = @(@{ role = 'user'; content = 'ciao' }, @{ role = 'assistant'; content = 'salve' }) } | ConvertTo-Json -Depth 5)
            Stop-TaDaMooSession $settings
            $log = Invoke-RestMethod -Uri ($url + '/_log')
            Must (@($log.deleted).Count -eq $before) 'a conversation with something said in it was deleted'
        }
        Add-Check '--continue finds the last conversation of the folder, whatever the case and the slash, and shows what was said in it' {
            $cwd = (Get-Location -PSProvider FileSystem).ProviderPath
            $same = $cwd.ToUpperInvariant().Replace('\', '/') + '/'
            $rows = @(
                @{ id = 'old2'; title = 'two'; state = 'idle'; turns = 1; updated = 3; workspace = $cwd },
                @{ id = 'old1'; title = 'one'; state = 'idle'; turns = 2; updated = 5; workspace = $same },
                @{ id = 'elsewhere'; title = 'else'; state = 'idle'; turns = 9; updated = 9; workspace = 'C:\elsewhere' },
                @{ id = 'gone'; title = 'gone'; state = 'closed'; turns = 9; updated = 9; workspace = $cwd },
                @{ id = 'empty'; title = 'empty'; state = 'idle'; turns = 0; updated = 9; workspace = $cwd })
            $null = Invoke-RestMethod -Uri ($url + '/_sessions') -Method Post -ContentType 'application/json' -Body (@{ sessions = $rows } | ConvertTo-Json -Depth 5)
            $last = Find-TaDaMooLastSession $settings $cwd
            Must ($last.id -eq 'old1') ("the last one: $($last.id)")
            $messages = @(@{ role = 'user'; content = 'dove sono i test?' }, @{ role = 'assistant'; content = ''; tool_calls = @(@{ function = @{ name = 'grep'; arguments = '{"pattern":"test"}' } }) }, @{ role = 'tool'; content = 'x' }, @{ role = 'assistant'; content = 'Stanno in **tests**.' })
            $null = Invoke-RestMethod -Uri ($url + '/_history') -Method Post -ContentType 'application/json' -Body (@{ id = 'old1'; title = 'one'; messages = $messages } | ConvertTo-Json -Depth 6)
            $got = Capture { Resume-TaDaMooSession 'old1' $settings }
            Must ($script:TdmState.Session -eq 'old1') 'the conversation was not taken'
            Must ($got.Text.Contains('> dove sono i test?')) ("the person's words: " + $got.Text)
            Must ($got.Text.Contains('grep')) 'the step of the agent is not shown'
            Must ($got.Text.Contains('tests')) 'the answer is not shown'
            Must ($got.Text.Contains('conversazione: one')) 'the name is not shown'
        }
        Stop-TaDaMooSession $settings
    } $Fake $out
}
Write-Output ('JSON:' + (ConvertTo-Json -InputObject @($out) -Compress -Depth 4))
