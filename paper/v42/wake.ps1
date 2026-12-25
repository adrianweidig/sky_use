# PowerShell on Windows with a local System.Speech voice. Writes JSON only.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][ValidateSet("parakeet:v3", "canary:180m-flash", "whisper:small", "whisper:turbo")][string]$Recognizer,
    [ValidateSet("Microsoft Hedda Desktop", "Microsoft Stefan", "Microsoft Katja")][string]$Voice = "Microsoft Hedda Desktop"
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$engine = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$frames = [System.Collections.Generic.List[string]]::new()
try {
    $engine.SelectVoice($Voice)
    if ($engine.Voice.Name -ne $Voice) { throw 'Voice unavailable.' }
    $engine.Volume = 84
    $third = "Jarvis, " + [char]0xF6 + "ffne das Fenster."
    foreach ($sample in @('Jarvis.', 'Guten Morgen.', $third)) {
        $buffer = [System.IO.MemoryStream]::new()
        try {
            $engine.SetOutputToAudioStream($buffer, $format)
            $engine.Speak($sample)
            $engine.SetOutputToNull()
            $frames.Add([Convert]::ToBase64String($buffer.ToArray()))
        } finally {
            $buffer.Dispose()
        }
    }
} finally {
    $engine.Dispose()
}
$frames | & $Python -I -B -X utf8 (Join-Path $PSScriptRoot 'wake.py') $Recognizer
if ($LASTEXITCODE -ne 0) { throw 'Synthetic check failed.' }
