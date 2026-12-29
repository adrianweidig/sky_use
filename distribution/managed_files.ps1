#Requires -Version 7.0
# Plan changes without writing to the installation. Keep receipts byte-exact.
param(
    [Parameter(Mandatory)][string]$SourceRoot,
    [Parameter(Mandatory)][System.Collections.IDictionary]$Files,
    [Parameter(Mandatory)][System.Collections.IDictionary]$Previous
)
$ErrorActionPreference='Stop'

function Test-SkyUseLauncherLineEndings([string]$Source, [string]$Installed) {
    # Map bytes one-to-one, without BOM detection, case folding or Unicode normalization.
    $encoding=[Text.Encoding]::GetEncoding(28591)
    $a=$encoding.GetString([IO.File]::ReadAllBytes($Source))
    $b=$encoding.GetString([IO.File]::ReadAllBytes($Installed))
    if($a.Contains("`r")){$dos=$a; $unix=$b}else{$dos=$b; $unix=$a}
    if($unix.Contains("`r") -or $unix.Contains([char]0) -or !$unix.Contains("`n")){return $false}
    return $unix.Replace("`n","`r`n").Equals($dos,[StringComparison]::Ordinal)
}

$next=@{}
$updates=@()
$preservedSkills=@()
foreach($dest in $Files.Keys){
    $source=Join-Path $SourceRoot $Files[$dest]
    $next[$dest]=(Get-FileHash -LiteralPath $source).Hash
    if(Test-Path -LiteralPath $dest){
        if((Get-Item -LiteralPath $dest).LinkType){throw "Verknüpfte Datei bleibt erhalten. $dest"}
        $current=(Get-FileHash -LiteralPath $dest).Hash
        if($current -eq $next[$dest]){continue}
        if($current -ne $Previous[$dest]){
            # Keep a local edit to an existing agent guide. Retain the last
            # installed digest so later updates cannot claim the user's text.
            if($Files[$dest] -ceq 'SKILL.md' -and $dest -match '[\\/]skills[\\/]skyuse[\\/]SKILL\.md\z' -and
               $Previous[$dest] -match '^[A-Fa-f0-9]{64}\z'){
                $next[$dest]=$Previous[$dest]
                $preservedSkills+=$dest
                continue
            }
            throw "Abweichende vorhandene Datei bleibt erhalten. $dest"
        }
        # cmd.exe resumes a running batch file at a byte offset. Even a newline-only
        # replacement can replay arguments as commands or return a spurious 9009.
        if([IO.Path]::GetExtension($dest) -eq '.cmd' -and
           [IO.Path]::GetExtension($source) -eq '.cmd' -and
           (Test-SkyUseLauncherLineEndings $source $dest)){
            $next[$dest]=$current
            continue
        }
    }
    $updates+=$dest
}
[pscustomobject]@{Hashes=$next; Updates=$updates; PreservedSkills=$preservedSkills}
