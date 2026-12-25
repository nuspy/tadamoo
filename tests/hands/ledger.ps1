# A small Windows program to try the computer tools on: an expense ledger with a list of entries, a form in a window of its own (text fields, a list, boxes, radio
# buttons), a field that must be filled and a question before an entry is saved. Nothing here is real.
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\hands\ledger.ps1 -Data DIR      state.json holds the entries, events.jsonl what was done and when
param([Parameter(Mandatory)][string]$Data, [int]$More = 0)      # More: that many entries after the first three, for the tries with a long list
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
New-Item -ItemType Directory -Force $Data | Out-Null
$state = Join-Path $Data 'state.json'
$script:entries = [System.Collections.ArrayList]@(
    [ordered]@{ date = '2026-12-01'; payee = 'Rossi Impianti'; amount = '180,00'; category = 'Maintenance'; paid = $true; method = 'Transfer'; note = 'Boiler' },
    [ordered]@{ date = '2026-12-09'; payee = 'Rossi Impianti srl'; amount = '95,00'; category = 'Maintenance'; paid = $false; method = 'Card'; note = '' },
    [ordered]@{ date = '2026-12-15'; payee = 'Cartoleria Verdi'; amount = '32,40'; category = 'Office'; paid = $true; method = 'Cash'; note = 'Paper' })
$payees = 'Officina Neri', 'Bar Centrale', 'Tipografia Blu', 'Officina Neri srl', 'Fiorista Rosa', 'Vetreria Sole', 'Ferramenta Riva'
for ($i = 0; $i -lt $More; $i++) {
    $day = ([datetime]'2026-01-02').AddDays([math]::Floor($i * 1.3))
    [void]$script:entries.Add([ordered]@{ date = $day.ToString('yyyy-MM-dd'); payee = $payees[$i % 7]; amount = "$(20 + ($i * 37) % 400),$((($i * 13) % 100).ToString('00'))"; category = 'Office'; paid = (($i % 3) -ne 0); method = 'Card'; note = "n. $($i + 1)" })
}
function Save { ConvertTo-Json -InputObject @($script:entries) -Depth 4 | Set-Content -Encoding UTF8 $state }
function Event($what) { Add-Content -Encoding UTF8 (Join-Path $Data 'events.jsonl') (@{ t = [DateTimeOffset]::Now.ToUnixTimeMilliseconds() / 1000; what = $what } | ConvertTo-Json -Compress) }
Save

$form = New-Object System.Windows.Forms.Form -Property @{ Text = 'Expense ledger (test program)'; Width = 760; Height = 460; StartPosition = 'CenterScreen' }
$list = New-Object System.Windows.Forms.ListView -Property @{ View = 'Details'; FullRowSelect = $true; MultiSelect = $false; Left = 12; Top = 12; Width = 720; Height = 330; AccessibleName = 'Entries' }
foreach ($c in @('Date', 90), @('Payee', 190), @('Amount', 80), @('Category', 110), @('Paid', 60), @('Method', 80), @('Note', 100)) { [void]$list.Columns.Add($c[0], $c[1]) }
function Fill {
    $list.Items.Clear()
    foreach ($e in $script:entries) {
        $row = New-Object System.Windows.Forms.ListViewItem ($e.date)
        foreach ($v in $e.payee, $e.amount, $e.category, $(if ($e.paid) { 'yes' } else { 'no' }), $e.method, $e.note) { [void]$row.SubItems.Add([string]$v) }
        [void]$list.Items.Add($row)
    }
}
function Field($parent, $label, $top, $control) {
    $parent.Controls.Add((New-Object System.Windows.Forms.Label -Property @{ Text = $label; Left = 16; Top = $top + 4; Width = 110 }))
    $control.Left = 130; $control.Top = $top; $control.Width = 280; $control.AccessibleName = $label
    $parent.Controls.Add($control)
    return $control
}
function Edit($entry, $isNew) {
    $w = New-Object System.Windows.Forms.Form -Property @{ Text = $(if ($isNew) { 'New entry' } else { 'Edit entry' }); Width = 450; Height = 430; StartPosition = 'CenterParent'; FormBorderStyle = 'FixedDialog'; MaximizeBox = $false; MinimizeBox = $false }
    $date = Field $w 'Date' 16 (New-Object System.Windows.Forms.TextBox -Property @{ Text = $entry.date })
    $payee = Field $w 'Payee' 50 (New-Object System.Windows.Forms.TextBox -Property @{ Text = $entry.payee })
    $amount = Field $w 'Amount' 84 (New-Object System.Windows.Forms.TextBox -Property @{ Text = $entry.amount })
    $category = Field $w 'Category' 118 (New-Object System.Windows.Forms.ComboBox -Property @{ DropDownStyle = 'DropDownList' })
    foreach ($c in 'Maintenance', 'Office', 'Travel', 'Taxes', 'Utilities') { [void]$category.Items.Add($c) }
    $category.SelectedItem = $entry.category
    $paid = New-Object System.Windows.Forms.CheckBox -Property @{ Text = 'Already paid'; Left = 130; Top = 152; Width = 200; Checked = $entry.paid }
    $w.Controls.Add($paid)
    $radios = @{}
    $left = 130
    foreach ($m in 'Cash', 'Card', 'Transfer') { $radios[$m] = New-Object System.Windows.Forms.RadioButton -Property @{ Text = $m; Left = $left; Top = 184; Width = 85; Checked = ($entry.method -eq $m) }; $w.Controls.Add($radios[$m]); $left += 90 }
    $note = Field $w 'Note' 220 (New-Object System.Windows.Forms.TextBox -Property @{ Multiline = $true; Height = 60; Text = $entry.note })
    $bad = New-Object System.Windows.Forms.Label -Property @{ Left = 16; Top = 292; Width = 400; ForeColor = 'DarkRed' }
    $w.Controls.Add($bad)
    $ok = New-Object System.Windows.Forms.Button -Property @{ Text = 'Save entry'; Left = 220; Top = 330; Width = 95; Height = 34 }
    $no = New-Object System.Windows.Forms.Button -Property @{ Text = 'Cancel'; Left = 322; Top = 330; Width = 88; Height = 34 }
    $no.Add_Click({ $w.Close() }.GetNewClosure())
    $entries, $saveAll, $fillAll, $told = $script:entries, ${function:Save}, ${function:Fill}, ${function:Event}
    $ok.Add_Click({
            if (-not $payee.Text -or -not $amount.Text -or -not $category.SelectedItem) { $bad.Text = 'Payee, amount and category are needed.'; & $told 'refused'; return }
            if ([System.Windows.Forms.MessageBox]::Show($w, "Save the entry of $($payee.Text) for $($amount.Text)?", 'Confirm', 'YesNo') -ne 'Yes') { return }
            $entry.date = $date.Text; $entry.payee = $payee.Text; $entry.amount = $amount.Text; $entry.category = [string]$category.SelectedItem; $entry.paid = $paid.Checked; $entry.note = $note.Text
            foreach ($m in $radios.Keys) { if ($radios[$m].Checked) { $entry.method = $m } }
            if ($isNew) { [void]$entries.Add($entry) }
            & $saveAll; & $fillAll; & $told $(if ($isNew) { 'added' } else { 'changed' }); $w.Close()
        }.GetNewClosure())
    $w.Controls.Add($ok); $w.Controls.Add($no)
    [void]$w.ShowDialog($form)
}
$new = New-Object System.Windows.Forms.Button -Property @{ Text = 'New entry...'; Left = 12; Top = 356; Width = 120; Height = 36 }
$new.Add_Click({ Edit ([ordered]@{ date = (Get-Date -Format 'yyyy-MM-dd'); payee = ''; amount = ''; category = $null; paid = $false; method = 'Cash'; note = '' }) $true })
$change = New-Object System.Windows.Forms.Button -Property @{ Text = 'Edit entry...'; Left = 140; Top = 356; Width = 120; Height = 36 }
$change.Add_Click({ if ($list.SelectedIndices.Count) { Edit $script:entries[$list.SelectedIndices[0]] $false } else { [void][System.Windows.Forms.MessageBox]::Show($form, 'Choose an entry in the list first.', 'Edit entry') } })
$form.Controls.AddRange(@($list, $new, $change))
Fill
Event 'open'
[void]$form.ShowDialog()
