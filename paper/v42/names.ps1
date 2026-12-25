# Windows synthetic prompts only. Write audio to a private pipe, never the sound card.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Python,
    [switch]$Stress,
    [string]$ModelFolder
)
$ErrorActionPreference = 'Stop'
if ($Stress -and $ModelFolder) { throw 'Use the graph check on the clean prompts only.' }
Add-Type -AssemblyName System.Speech
$engine = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
function Get-NameProbe([string]$Phrase, [string]$Kind, [int]$Rate, [int]$Volume) {
    $stream = [System.IO.MemoryStream]::new()
    try {
        $engine.Rate = $Rate
        $engine.Volume = $Volume
        $engine.SetOutputToAudioStream($stream, $format)
        $engine.Speak($Phrase)
        $engine.SetOutputToNull()
        [string]::Join('|', $voice, $Kind, $Rate, [Convert]::ToBase64String($stream.ToArray()))
    } finally { $stream.Dispose() }
}
function Get-NameTrial {
    $prompts = @('Jarvis.', 'Hey Jarvis.', 'Janis.', 'Jasper.', 'Haris.', 'Hallo.', 'Guten Morgen.',
                 'Ja, Sir.', 'Hey Janet.', 'Hey James.', 'Hey Alice.', 'Stop.')
    $rates = @(0,-1,1)
    if ($Stress) {
        $prompts += @('Jared.', 'Jarvey.', 'Service.', 'Travis.', 'Jarvik.', 'Jarvison.', 'Janice.',
                      'James.', 'Marvin.', 'Volvo.', 'London.', 'Rabbit.', 'Hase.', 'Hey Janis.')
        $rates = @(-4,-3,-2,0,2,3,4)
    }
    $voices = 'Microsoft Hedda Desktop', 'Microsoft Stefan', 'Microsoft Katja', 'Microsoft Zira Desktop'
    foreach ($voice in $voices) {
        $engine.SelectVoice($voice)
        if ($engine.Voice.Name -cne $voice) { throw 'Voice unavailable.' }
        if (-not $ModelFolder) {
            foreach ($target in $prompts[0..1]) {
                $i = 0
                foreach ($rate in @(0,-1,1,-2,2,1,-1,0,1,0)) {
                    Get-NameProbe $target 'enroll' $rate (80 + $i)
                    $i++
                }
            }
        }
        foreach ($rate in $rates) {
            foreach ($text in $prompts) { Get-NameProbe $text $text $rate 84 }
        }
    }
}
try {
    $options = @()
    if ($ModelFolder) { $options = @('--graphs', $ModelFolder) }
    if ($Stress) { $options = @('--stress') }
    Get-NameTrial | & $Python -I -B -X utf8 (Join-Path $PSScriptRoot 'names.py') @options
    if ($LASTEXITCODE -ne 0) { throw 'Name check failed.' }
} finally { $engine.Dispose() }
