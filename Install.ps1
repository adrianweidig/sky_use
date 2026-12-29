#Requires -Version 7.0
# Use the common installer for new machines. Keep managed installations on
# their original update path, including the optional Hermes command shims.
param([switch]$WithFreefall, [switch]$LocalSpeech, [switch]$Shortcut, [switch]$Commands,
      [switch]$Managed)
$ErrorActionPreference='Stop'
if(!$PSBoundParameters.Count -and (Test-Path -LiteralPath "$PSScriptRoot\setup_studio.py")){
    & "$PSScriptRoot\setup.cmd"
    if($LASTEXITCODE){throw "SkyUse-Setup fehlgeschlagen ($LASTEXITCODE)."}
    return
}
if($Managed -or $Commands -or
   (Test-Path -LiteralPath "$env:LOCALAPPDATA\SkyUse\managed-install.json") -or
   (Test-Path -LiteralPath "$env:LOCALAPPDATA\SkydiveLocal\install.json")){
    $options=@{WithFreefall=$WithFreefall;LocalSpeech=$LocalSpeech;Shortcut=$Shortcut;Commands=$Commands}
    & "$PSScriptRoot\distribution\managed_install.ps1" @options
    return
}

$profileName=if($LocalSpeech){'voice'}else{'studio'}
$options=@('install','--profile',$profileName)
if($WithFreefall){$options+='--with-freefall'}
if($Shortcut){$options+='--shortcut'}
& "$PSScriptRoot\setup.cmd" @options
if($LASTEXITCODE){throw "SkyUse-Installation fehlgeschlagen ($LASTEXITCODE)."}
