# The element under a point and the element that has the focus, by Windows UI Automation, one answer per line (JSON {q, e}) to each line asked on the input: "P x y ID" or "F ID".
# Stays running while the recorder does, so an answer takes a few milliseconds instead of a start of PowerShell. Nothing is changed in any window; the value of a password
# field is never read (only the fact that it is one).
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName WindowsBase
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$window = [System.Windows.Automation.ControlType]::Window
$text = [System.Windows.Automation.ControlType]::Text

function Short($s, $n) { if ($null -eq $s) { return '' }; $s = [string]$s; if ($s.Length -gt $n) { return $s.Substring(0, $n) }; return $s }

function Describe($el) {
    if ($null -eq $el) { return $null }
    $c = $el.Current
    $r = $c.BoundingRectangle
    $chain = New-Object System.Collections.ArrayList
    $p = $walker.GetParent($el)
    $win = ''
    $n = 0
    while ($null -ne $p -and $n -lt 9) {
        $pc = $p.Current
        [void]$chain.Add([ordered]@{ r = ($pc.ControlType.ProgrammaticName -replace '^ControlType\.', ''); n = (Short $pc.Name 80) })
        if ($pc.ControlType -eq $window) { $win = Short $pc.Name 120; break }
        $p = $walker.GetParent($p)
        $n++
    }
    $chain.Reverse()
    $label = ''
    try { $lb = $c.LabeledBy; if ($null -ne $lb) { $label = Short $lb.Current.Name 80 } } catch { $label = '' }
    $role = $c.ControlType.ProgrammaticName
    if ($label -eq '' -and ($c.ClassName -match 'EDIT|COMBO|Edit' -or $role -match 'Edit|ComboBox')) {      # a field is often labelled by the text that comes just before it among its siblings
        $s = $walker.GetPreviousSibling($el); $k = 0
        while ($null -ne $s -and $k -lt 3) {
            $sc = $s.Current
            if ($sc.ControlType -eq $text -or $sc.ClassName -match 'STATIC|Label') { if ($sc.Name) { $label = Short $sc.Name 80; break } }
            $s = $walker.GetPreviousSibling($s); $k++
        }
    }
    [ordered]@{
        label = $label; r = ($c.ControlType.ProgrammaticName -replace '^ControlType\.', ''); n = (Short $c.Name 120); id = (Short $c.AutomationId 80); cls = (Short $c.ClassName 60)
        pw = [bool]$c.IsPassword; hwnd = [int64]$c.NativeWindowHandle; pid = [int]$c.ProcessId; rect = @([int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height); win = $win; path = @($chain)
    }
}

while ($null -ne ($line = [Console]::In.ReadLine())) {
    $answer = $null
    $parts = $line.Trim() -split '\s+'
    $id = $parts[$parts.Length - 1]
    try {
        if ($parts[0] -eq 'P') {
            $el = [System.Windows.Automation.AutomationElement]::FromPoint((New-Object System.Windows.Point([double]$parts[1], [double]$parts[2])))
            $answer = Describe $el
        } elseif ($parts[0] -eq 'F') {
            $answer = Describe ([System.Windows.Automation.AutomationElement]::FocusedElement)
        } elseif ($parts[0] -eq 'U') {                  # the address of the page in a browser window: the value of its address bar
            $top = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][int64]$parts[1])
            $cond = New-Object System.Windows.Automation.OrCondition(
                (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'OmniboxViewViews')),
                (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, 'urlbar-input')))
            $bar = $top.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
            $url = ''
            if ($null -ne $bar) { try { $url = [string]$bar.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch { $url = '' } }
            try { [void]$top.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document))) } catch { }      # asking for the page makes the browser build its accessibility tree
            $answer = [ordered]@{ url = (Short $url 600); title = (Short $top.Current.Name 200) }
        } elseif ($parts[0] -eq 'Q') { break }
    } catch { $answer = $null }
    $out = [ordered]@{ q = $id; e = $answer }
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $out -Compress -Depth 7))
    [Console]::Out.Flush()
}
