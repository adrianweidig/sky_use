#Requires -Version 7.0
param([switch]$MitEingabe)
$ErrorActionPreference='Stop'
$hermes=Join-Path $env:LOCALAPPDATA 'hermes'
$python=Get-ChildItem "$hermes\installs\*\environments\*\venv\Scripts\python.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
if(!$python){ throw "Keine lokale Hermes-Laufzeit gefunden." }
$options=@()
if ($MitEingabe) { $options+='--apply' }
& $python -I -B -X utf8 "$PSScriptRoot\test\plugins.py" @options
if($LASTEXITCODE -eq 2){ Write-Warning 'Eingabetest ausgesetzt.'; return }
if($LASTEXITCODE -ne 0){throw "Der Plugin-Test konnte nicht abgeschlossen werden."}
