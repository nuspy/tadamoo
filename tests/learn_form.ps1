# A small form for the tests of Learn a Skill: a code field, a password field and an Add button, at a known place on the screen. It writes where each control is (screen
# coordinates) to the file given, then waits for the window to close. With -Log, each press of Add appends the code and the password to that file and empties the code field.
param([Parameter(Mandatory = $true)][string]$Out, [string]$Log = '')
Add-Type -Namespace Native -Name Dpi -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
[void][Native.Dpi]::SetProcessDPIAware()          # real pixels, as the recorder and the test see the screen
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$f = New-Object System.Windows.Forms.Form
$f.Text = 'Prova Learn'
$f.StartPosition = 'Manual'
$f.Location = New-Object System.Drawing.Point(300, 200)
$f.Size = New-Object System.Drawing.Size(420, 260)
$f.TopMost = $true
function Add-Field($name, $y, $password) {
    $l = New-Object System.Windows.Forms.Label; $l.Text = $name; $l.Location = New-Object System.Drawing.Point(20, $y); $l.AutoSize = $true; $f.Controls.Add($l)
    $t = New-Object System.Windows.Forms.TextBox; $t.Name = $name; $t.AccessibleName = $name; $t.Location = New-Object System.Drawing.Point(120, $y); $t.Width = 220
    if ($password) { $t.UseSystemPasswordChar = $true }
    $f.Controls.Add($t); return $t
}
$code = Add-Field 'Codice' 30 $false
$pass = Add-Field 'Password' 70 $true
$add = New-Object System.Windows.Forms.Button; $add.Text = 'Aggiungi'; $add.Name = 'Aggiungi'; $add.AccessibleName = 'Aggiungi'
$add.Location = New-Object System.Drawing.Point(120, 120); $add.Width = 120; $f.Controls.Add($add)
$add.Add_Click({
    if ($Log) { [System.IO.File]::AppendAllText($Log, ($code.Text + '|' + $pass.Text + [Environment]::NewLine)) }
    $code.Text = ''
    $code.Focus() | Out-Null
})
function Center($c) { $r = $c.RectangleToScreen($c.ClientRectangle); @([int]($r.X + $r.Width / 2), [int]($r.Y + $r.Height / 2)) }
$f.Add_Shown({
    $f.Activate()
    $code.Focus() | Out-Null
    $o = [ordered]@{ ready = $true; codice = (Center $code); password = (Center $pass); aggiungi = (Center $add) }
    [System.IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $o -Compress))
})
[void]$f.ShowDialog()
