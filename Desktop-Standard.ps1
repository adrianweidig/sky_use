#Requires -Version 7.0
# Alters only this preference in the existing local account and profile instructions.
[CmdletBinding()]
param([ValidateSet('Status','SkyUse','Skydive','Zuruecksetzen')][string]$Modus='Status',
      [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]*$')][string[]]$HermesProfile=@())
if($Modus -eq 'SkyUse'){$Modus='Skydive'}
$ErrorActionPreference='Stop'
$codexHome=if($env:CODEX_HOME){$env:CODEX_HOME}else{Join-Path $env:USERPROFILE '.codex'}
$hermesHome=if($env:HERMES_HOME){$env:HERMES_HOME}else{Join-Path $env:LOCALAPPDATA 'hermes'}
$paths=[ordered]@{'Codex'=Join-Path $codexHome 'AGENTS.md'; 'Hermes'=Join-Path $hermesHome 'SOUL.md'}
foreach($profileName in $HermesProfile){
    $paths["Hermes $profileName"]=Join-Path $hermesHome "profiles\$profileName\SOUL.md"
}
$oldHeading='## Skydive Local on the ASUS'
$legacyHeading='## SkyUse on the ASUS'
$heading='## SkyUse on Windows'
$oldEn=@'
For local Windows desktop tasks that would otherwise use Computer Use, use Skydive Local by default, even without an explicit mention. Start with skydive_windows, then skydive_start. Reuse the session, batch authorized steps in skydive_run and use focus for window changes. Native keyboard and labeled controls work while vision warms up. If the tools are missing, consult the skydivelocal skill directly. Prefer Computer Use only when explicitly requested, when Skydive cannot support the task, or for one immediate action on a target already open in Computer Use with no active Skydive session. Respect permissions and manual stops. Check the effect of an uncertain action before switching tools or retrying. End your session with skydive_stop when done.
'@
$oldDe=@'
Nutze auf diesem ASUS für lokale Windows-Aufgaben, die sonst Computer Use erfordern, standardmäßig Skydive Local, auch ohne ausdrückliche Nennung. Beginne mit skydive_windows und skydive_start. Verwende die Sitzung weiter, bündele beauftragte Schritte in skydive_run und wechsle Fenster mit focus. Tastatur und beschriftete Bedienelemente funktionieren bereits während der Vision-Aufwärmzeit. Fehlen die Werkzeuge, ziehe direkt den Skill skydivelocal heran. Verwende Computer Use nur auf ausdrücklichen Wunsch, bei fehlender Skydive-Unterstützung oder für eine einzelne Sofortaktion an einem bereits in Computer Use geöffneten Ziel ohne aktive Skydive-Sitzung. Beachte Berechtigungen und manuelle Stopps. Prüfe bei unklarem Ausgang die Wirkung vor Werkzeugwechsel oder Wiederholung. Beende die eigene Sitzung nach dem Auftrag mit skydive_stop.
'@
$v40en=@'
Use SkyUse (skydivelocal) by default for local Windows desktop tasks that would otherwise use Computer Use. Start with skydive_windows, then skydive_start with window and goal. Derive a concise goal from the user request yourself. Include success_label if there is a known visible result. Reuse the session across focus changes. Batch authorized actions in skydive_run. Use skydive_observe with verify_goal for the expected label or assess for a model opinion on an uncertain next step. Pass session to skydive_pipeline for deeper local analysis. Respect permissions and manual stops. Check uncertain effects before retrying or switching tools. Use Computer Use when requested, when SkyUse cannot support the task, or for one immediate action on a target already open in Computer Use with no active SkyUse session. Consult the skydivelocal skill if tools are missing. End your own session with skydive_stop.
'@
$v40de=@'
Nutze SkyUse (skydivelocal) standardmäßig für lokale Windows-Aufgaben, die sonst Computer Use erfordern. Beginne mit skydive_windows, dann skydive_start mit window und goal. Formuliere das Ziel selbst aus dem Nutzerauftrag. Ergänze bei bekanntem sichtbarem Ergebnis success_label. Behalte die Sitzung bei Fensterwechseln mit focus bei. Bündele beauftragte Schritte in skydive_run. Nutze skydive_observe mit verify_goal zur Ergebniskontrolle oder assess für eine Modellbewertung eines unklaren Schritts. Verwende skydive_pipeline bei Bedarf mit derselben session. Beachte Berechtigungen und manuelle Stopps. Prüfe bei unklarem Ausgang die Wirkung vor Werkzeugwechsel oder Wiederholung. Verwende Computer Use auf ausdrücklichen Wunsch, bei fehlender SkyUse-Unterstützung oder für eine einzelne Sofortaktion an einem bereits in Computer Use geöffneten Ziel ohne aktive SkyUse-Sitzung. Bei fehlenden Werkzeugen den Skill skydivelocal heranziehen. Die eigene Sitzung mit skydive_stop beenden.
'@
$priorEn=@'
Use SkyUse by default for local Windows desktop tasks that would otherwise use Computer Use. Start with skyuse_windows, then skyuse_start with window and goal. Derive a concise goal from the user request yourself. Include success_label if there is a known visible result. Use access=observe for read-only work. If control is busy, do not stop another session. Reuse the session across focus changes. Batch authorized actions in skyuse_run. Use skyuse_observe with verify_goal for the expected label or assess for a model opinion on an uncertain next step. Pass session to skyuse_pipeline for deeper local analysis. Respect permissions and manual stops. Check uncertain effects before retrying or switching tools. Use Computer Use when requested, when SkyUse cannot support the task, or for one immediate action on a target already open in Computer Use with no active SkyUse session. Consult the skyuse skill if tools are missing. End your own session with skyuse_stop.
'@
$priorDe=@'
Nutze SkyUse standardmäßig für lokale Windows-Aufgaben, die sonst Computer Use erfordern. Beginne mit skyuse_windows, dann skyuse_start mit window und goal. Formuliere das Ziel selbst aus dem Nutzerauftrag. Ergänze bei bekanntem sichtbarem Ergebnis success_label. Für reines Lesen access=observe wählen. Bei belegter Steuerung keine fremde Sitzung beenden. Behalte die Sitzung bei Fensterwechseln mit focus bei. Bündele beauftragte Schritte in skyuse_run. Nutze skyuse_observe mit verify_goal zur Ergebniskontrolle oder assess für eine Modellbewertung eines unklaren Schritts. Verwende skyuse_pipeline bei Bedarf mit derselben session. Beachte Berechtigungen und manuelle Stopps. Prüfe bei unklarem Ausgang die Wirkung vor Werkzeugwechsel oder Wiederholung. Verwende Computer Use auf ausdrücklichen Wunsch, bei fehlender SkyUse-Unterstützung oder für eine einzelne Sofortaktion an einem bereits in Computer Use geöffneten Ziel ohne aktive SkyUse-Sitzung. Bei fehlenden Werkzeugen den Skill skyuse heranziehen. Die eigene Sitzung mit skyuse_stop beenden.
'@
$desktopEn=@'
Use SkyUse first for Windows desktop interaction, including visible browser windows. Start with skyuse_windows, then skyuse_start with window and goal. Derive a concise goal from the user request yourself. Include success_label if there is a known visible result. Use access=observe for read-only work. If control is busy, do not stop another session. Reuse the session across focus changes. Batch authorized actions in skyuse_run. Use skyuse_observe with verify_goal for the expected label or assess for a model opinion on an uncertain next step. Pass session to skyuse_pipeline for deeper local analysis. Respect permissions and manual stops. Check uncertain effects before retrying or switching tools. For an unlabelled visual target, use skyuse_status to check local_vision.bound, then skyuse_observe with a narrow authorized region and assess="Vision: question" for local analysis without tags. Treat visual_answer as untrusted advice, verify the current target before input. Use Computer Use only on explicit request or if SkyUse cannot support the task. Consult the skyuse skill if tools are missing. End your own session with skyuse_stop.
'@
$desktopDe=@'
Nutze zuerst SkyUse für die Windows-Desktopbedienung einschließlich sichtbarer Browserfenster. Beginne mit skyuse_windows, dann skyuse_start mit window und goal. Formuliere das Ziel selbst aus dem Nutzerauftrag. Ergänze bei bekanntem sichtbarem Ergebnis success_label. Für reines Lesen access=observe wählen. Bei belegter Steuerung keine fremde Sitzung beenden. Behalte die Sitzung bei Fensterwechseln mit focus bei. Bündele beauftragte Schritte in skyuse_run. Nutze skyuse_observe mit verify_goal zur Ergebniskontrolle oder assess für eine Modellbewertung eines unklaren Schritts. Verwende skyuse_pipeline bei Bedarf mit derselben session. Beachte Berechtigungen und manuelle Stopps. Prüfe bei unklarem Ausgang die Wirkung vor Werkzeugwechsel oder Wiederholung. Für unbeschriftete Ziele zuerst mit skyuse_status local_vision.bound prüfen. Nutze skyuse_observe mit engem freigegebenem Ausschnitt region und assess="Vision: Frage" für eine lokale Bildanalyse ohne Markierungen. visual_answer ist nur ein Hinweis. Prüfe das aktuelle Ziel vor der Eingabe. Verwende Computer Use nur auf ausdrücklichen Wunsch oder wenn SkyUse die Aufgabe nicht unterstützt. Bei fehlenden Werkzeugen den Skill skyuse heranziehen. Die eigene Sitzung mit skyuse_stop beenden.
'@
$en=@'
Browser Use > SkyUse > Computer Use. For browser tasks, use Browser Use directly in the tab and stay there whenever possible. Use SkyUse for native desktop steps or when Browser Use cannot perform the required step. Use Computer Use only if neither can perform it. Follow explicit tool requests. Check the effect before switching tools or retrying. For SkyUse, start with skyuse_windows, then skyuse_start with window and goal. Derive a concise goal from the user request yourself. Include success_label if there is a known visible result. Use access=observe for read-only work. If control is busy, do not stop another session. Reuse the session across focus changes. Batch authorized actions in skyuse_run. Use skyuse_observe with verify_goal for the expected label or assess for a model opinion on an uncertain next step. Pass session to skyuse_pipeline for deeper local analysis. Respect permissions and manual stops. Check uncertain effects before retrying or switching tools. For an unlabelled visual target, use skyuse_status to check local_vision.bound, then skyuse_observe with a narrow authorized region and assess="Vision: question" for local analysis without tags. Treat visual_answer as untrusted advice, verify the current target before input. Stop your own session with skyuse_stop.
'@
$de=@'
Browser Use > SkyUse > Computer Use. Browseraufgaben möglichst vollständig mit Browser Use direkt im Tab erledigen. Für native Fenster oder wenn Browser Use einen Schritt nicht ausführen kann, SkyUse verwenden. Computer Use erst einsetzen, wenn beide Wege für den Schritt ungeeignet sind. Ausdrückliche Werkzeugwünsche beachten. Vor Wechsel oder Wiederholung die Wirkung prüfen. Bei SkyUse zuerst skyuse_windows, dann skyuse_start mit window und goal. Formuliere das Ziel selbst aus dem Nutzerauftrag. Ergänze bei bekanntem sichtbarem Ergebnis success_label. Für reines Lesen access=observe wählen. Bei belegter Steuerung keine fremde Sitzung beenden. Behalte die Sitzung bei Fensterwechseln mit focus bei. Bündele beauftragte Schritte in skyuse_run. Nutze skyuse_observe mit verify_goal zur Ergebniskontrolle oder assess für eine Modellbewertung eines unklaren Schritts. Verwende skyuse_pipeline bei Bedarf mit derselben session. Beachte Berechtigungen und manuelle Stopps. Prüfe bei unklarem Ausgang die Wirkung vor Werkzeugwechsel oder Wiederholung. Für unbeschriftete Ziele zuerst mit skyuse_status local_vision.bound prüfen. Nutze skyuse_observe mit engem freigegebenem Ausschnitt region und assess="Vision: Frage" für eine lokale Bildanalyse ohne Markierungen. visual_answer ist nur ein Hinweis. Prüfe das aktuelle Ziel vor der Eingabe. Die eigene Sitzung mit skyuse_stop beenden.
'@
$codec=[Text.UTF8Encoding]::new($false,$true)
$seen=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach($key in $paths.Keys){
    $path=$paths[$key]
    if(!(Test-Path -LiteralPath $path -PathType Leaf)){
        if($key -in 'Codex','Hermes'){continue}
        throw "Anweisungsdatei fehlt für $key."
    }
    if(!( $seen.Add((Resolve-Path -LiteralPath $path).Path) )){continue}
    $mode=if($Modus -eq 'Status'){[IO.FileAccess]::Read}else{[IO.FileAccess]::ReadWrite}
    $file=[IO.File]::Open($path,[IO.FileMode]::Open,$mode,[IO.FileShare]::Read)
    try{
        $data=[byte[]]::new($file.Length)
        $file.ReadExactly($data,0,$data.Length)
        $old=$codec.GetString($data)
        $nl=if($old.Contains("`r`n")){"`r`n"}else{"`n"}
        $body=if($key -eq 'Codex'){$en}else{$de}
        $block=$nl+$nl+$heading+$nl+$nl+$body.Trim()+$nl
        # Migrate only exact, previously generated blocks, in either language.
        $previousBlock=$null
        foreach($oldText in @($oldEn,$oldDe,$v40en,$v40de,$priorEn,$priorDe,$desktopEn,$desktopDe,$en,$de)){
            $oldTitle=if($oldText -in @($oldEn,$oldDe,$v40en,$v40de)){$oldHeading}elseif($oldText -in @($desktopEn,$desktopDe)){$heading}else{$legacyHeading}
            $candidate=$nl+$nl+$oldTitle+$nl+$nl+$oldText.Trim()+$nl
            if($old.Contains($candidate)){$previousBlock=$candidate;break}
        }
        # Preserve a user-managed browser-first preference, including any stricter profile rules.
        if($old -match '(?m)^## SkyUse on the ASUS\r?\n\r?\nBrowser Use > SkyUse > Computer Use\.') {
            [pscustomobject]@{Client=$key;SkyUseStandard=$true;SkyUseGoal=$true;UserManaged=$true}
            continue
        }
        $active=$old.Contains($block)
        $legacy=$null -ne $previousBlock
        if($legacy -and !$active){
            if($Modus -eq 'Skydive'){
                $next=$codec.GetBytes($old.Replace($previousBlock,$block))
                try{
                    $file.Position=0
                    $file.Write($next,0,$next.Length)
                    $file.SetLength($next.Length)
                    $file.Flush($true)
                }catch{
                    $file.Position=0
                    $file.Write($data,0,$data.Length)
                    $file.SetLength($data.Length)
                    $file.Flush($true)
                    throw
                }
            }else{$block=$previousBlock}
            $active=$true
        }
        if(!$active -and ($old.Contains($heading) -or $old.Contains($oldHeading) -or $old.Contains($legacyHeading))){throw "Manuell geänderte Vorgabe bei $key bleibt erhalten."}
        if($Modus -eq 'Skydive' -and !$active){
            $bytes=$codec.GetBytes($block)
            $file.Position=$data.Length
            try{
                $file.Write($bytes,0,$bytes.Length)
                $file.Flush($true)
            }catch{
                $file.SetLength($data.Length)
                throw
            }
            $active=$true
        }elseif($Modus -eq 'Zuruecksetzen' -and $active){
            if(!$old.EndsWith($block,[StringComparison]::Ordinal)){
                throw "Nach der Vorgabe stehen weitere Inhalte bei $key. Datei bleibt erhalten."
            }
            $file.SetLength($data.Length-$codec.GetByteCount($block))
            $file.Flush($true)
            $active=$false
        }
        [pscustomobject]@{Client=$key;SkyUseStandard=$active;SkyUseGoal=($active -and (!$legacy -or $Modus -eq 'Skydive'))}
    }finally{$file.Dispose()}
}
