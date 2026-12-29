# Windows Sandbox guest only. This test requests the complete online installation.
param([Parameter(Mandatory)][string]$Sha256)
$ErrorActionPreference='Stop'
if ($env:USERNAME -ne 'WDAGUtilityAccount' -or $env:USERPROFILE -notlike '*\WDAGUtilityAccount') {
    throw 'This test is only for a new Microsoft Windows Sandbox.'
}
$source='C:\SkyUse-Release\SkyUse-Setup-4.7.3.exe'
$out=Join-Path 'C:\SkyUse-Results' ('SkyUse-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.txt')
$work=Join-Path $env:TEMP ('skyuse-test-'+[guid]::NewGuid().ToString('N'))
function Write-TestLine([string]$Text) {
    Add-Content -LiteralPath $out -Value $Text -Encoding UTF8
}
try {
    Write-TestLine "SkyUse Windows Sandbox $env:PROCESSOR_ARCHITECTURE"
    Write-TestLine "Guest OS $([Environment]::OSVersion.Version) started test at $(Get-Date -Format o)"
    foreach ($path in @("$env:LOCALAPPDATA\SkyUse","$env:LOCALAPPDATA\pip\Cache","$env:USERPROFILE\.freefall\models")) {
        if (Test-Path -LiteralPath $path) {throw "Existing files in $path"}
    }
    $env:PIP_NO_CACHE_DIR='1'
    $null=New-Item -ItemType Directory -Path $work
    Set-Location -LiteralPath $work
    # Load a verified local copy. The read-only host share can be a remote
    # location for .NET Framework inside the guest.
    $exe=Join-Path $work 'SkyUse-Setup-4.7.3.exe'
    Copy-Item -LiteralPath $source -Destination $exe
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $Sha256) {throw 'Installer hash mismatch'}
    Write-TestLine "SHA256 $Sha256"
    $interpreters=Get-Command -Name python.exe,python3.exe,py.exe -CommandType Application -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike "$env:LOCALAPPDATA\Microsoft\WindowsApps\*" }
    if ($interpreters) {throw 'Existing Python executable or launcher in PATH'}
    Add-Type -AssemblyName System.Windows.Forms
    $setup=[Reflection.Assembly]::LoadFile($exe)
    $runtime=$setup.GetType('SkyUseRuntime',$true)
    $flags=[Reflection.BindingFlags]'Static,NonPublic'
    $arch=$runtime.GetMethod('Platform',$flags).Invoke($null,$null)
    $find=$runtime.GetMethod('Find',$flags)
    if ($find.Invoke($null,@($arch))) {throw 'A Python interpreter was already present.'}
    Write-TestLine 'No compatible Python or package cache present. Downloading the private Python runtime.'
    $type=$setup.GetType('SkyUseSetup',$true)
    $instance=[Reflection.BindingFlags]'Instance,NonPublic'
    $dialog=[Activator]::CreateInstance($type,$instance,$null,@($arch),$null)
    $download=$type.GetField('get',$instance).GetValue($dialog)
    $state=$type.GetField('state',$instance).GetValue($dialog)
    $timer=New-Object Windows.Forms.Timer
    $timer.Interval=500
    $timer.Add_Tick({if ($download.Enabled -and $dialog.DialogResult -ne 'OK') {$timer.Stop();$dialog.Close()}})
    $dialog.Add_Shown({$timer.Start();$download.PerformClick()})
    try {
        if ($dialog.ShowDialog() -ne 'OK') {throw $state.Text}
    } finally {$timer.Dispose();$dialog.Dispose()}
    $python=$find.Invoke($null,@($arch))
    if (!$python -or !$python.StartsWith("$env:LOCALAPPDATA\SkyUse\runtimes\")) {throw 'Private Python verification failed'}
    Write-TestLine "Downloaded private Python for $arch at $(Get-Date -Format o)"
    $stream=$setup.GetManifestResourceStream('setup.pyz')
    $file=[IO.File]::Open((Join-Path $work 'setup.pyz'),'CreateNew','Write','None')
    try {$stream.CopyTo($file)} finally {$file.Dispose();$stream.Dispose()}
    & $python -I -B -X utf8 -u (Join-Path $PSScriptRoot 'online_test.py') | ForEach-Object {Write-TestLine $_}
    if ($LASTEXITCODE) {throw "Failed at the last reported step (exit $LASTEXITCODE)"}
    Write-TestLine "Completed at $(Get-Date -Format o)"
    Write-TestLine 'PASS'
} catch {
    Write-TestLine ('FAIL at line '+$_.InvocationInfo.ScriptLineNumber+' '+$_.Exception.GetBaseException().Message)
    throw
}
