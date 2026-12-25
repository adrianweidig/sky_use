# Windows synthetic wake check. Audio stays in RAM and the pipe to this Python instance.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Python,
    [ValidateSet('Microsoft Hedda Desktop','Microsoft Katja','Microsoft Stefan')]
    [string]$Voice = 'Microsoft Hedda Desktop',
    [ValidateSet('Jarvis','Orion','Aurora')][string]$Word = 'Jarvis',
    [switch]$Reference
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$engine = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
function Get-SyntheticProbe([string]$Utterance, [string]$Kind, [int]$Speed, [int]$Volume) {
    $buffer = [System.IO.MemoryStream]::new()
    try {
        $engine.Rate = $Speed
        $engine.Volume = $Volume
        $engine.SetOutputToAudioStream($buffer, $format)
        $engine.Speak($Utterance)
        $engine.SetOutputToNull()
        [string]::Join('|', $Kind, $Speed, [Convert]::ToBase64String($buffer.ToArray()))
    } finally { $buffer.Dispose() }
}
function Get-SyntheticRun {
    $i = 0
    foreach ($rate in @(0,-1,1,-2,2,1,-1,0,1,0)) {
        Get-SyntheticProbe "$Word." 'enroll' $rate (80 + $i)
        $i++
    }
    if ($Reference) {
        Get-SyntheticProbe "$Word." 'standalone' 0 84
        Get-SyntheticProbe 'Guten Morgen.' 'greeting' 0 84
        Get-SyntheticProbe ("$Word, " + [char]0xF6 + "ffne das Fenster.") 'combined' 0 84
        return
    }
    foreach ($rate in @(-3,0,2,1,-1,3,-2,0,1,-1)) {
        Get-SyntheticProbe "$Word." 'positive' $rate 93
    }
    foreach ($negative in @('Servus.','Jannis.','Jasmin.','Ja, Sir.',"$Word sag mal.","Hallo $Word.",
            'Jasper.','Haris.','Elvis.','Janis.','Jahr.','Ja.','Stopp.','Guten Morgen.',
            'Jalousie.','Marvin.','Geh weg.','Computer.','London.','Orient.',
            'Orgel.','Oh, Leon.','Ohren.','Rita.','Flora.','Laura.','Aurelia.','Anruf.',
            'Alles klar.','Fenster.','Abbrechen.','Neuer Entwurf.','Was machst du?','Siehst du das?',
            'Kannst du mir helfen?','Danke.')) {
        Get-SyntheticProbe $negative 'negative' 0 84
    }
}
try {
    $engine.SelectVoice($Voice)
    if ($engine.Voice.Name -ne $Voice) { throw 'Voice unavailable.' }
    Get-SyntheticRun | & $Python -I -B -X utf8 (Join-Path $PSScriptRoot 'keywords.py') $Voice $Word
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic check failed.' }
} finally { $engine.Dispose() }
