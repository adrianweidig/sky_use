# Windows synthetic prompts. The speech engine writes PCM only to memory.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Python,
    [ValidateSet('Microsoft Hedda Desktop', 'Microsoft Stefan', 'Microsoft Katja')]
    [string]$Voice = 'Microsoft Hedda Desktop',
    [switch]$PreloadFirst
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$phrases = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'commands.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$options = @()
if ($PreloadFirst) {
    $phrases = ,$phrases[0]
    $options = @('--preload-first')
}
$engine = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$frames = [System.Collections.Generic.List[string]]::new()
try {
    $engine.SelectVoice($Voice)
    if ($engine.Voice.Name -ne $Voice) { throw 'Voice unavailable.' }
    $engine.Volume = 84
    $engine.Rate = 0
    foreach ($row in $phrases) {
        $buffer = [System.IO.MemoryStream]::new()
        try {
            $engine.SetOutputToAudioStream($buffer, $format)
            $engine.Speak($row[0])
            $engine.SetOutputToNull()
            $frames.Add([Convert]::ToBase64String($buffer.ToArray()))
        } finally { $buffer.Dispose() }
    }
} finally { $engine.Dispose() }
$frames | & $Python -I -B -X utf8 (Join-Path $PSScriptRoot 'commands.py') $Voice @options
if ($LASTEXITCODE) { throw 'Synthetic replay failed.' }
