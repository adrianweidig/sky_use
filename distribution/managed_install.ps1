#Requires -Version 7.0
# Managed Windows ARM64 install. Older workers keep their private runtime
# until they exit. New launchers, tools and registrations all use SkyUse.
param([switch]$WithFreefall, [switch]$LocalSpeech, [switch]$Shortcut, [switch]$Commands)
$ErrorActionPreference='Stop'
$sourceRoot=Split-Path -Parent $PSScriptRoot
$root=Join-Path $env:LOCALAPPDATA 'SkyUse'
$legacyRoot=Join-Path $env:LOCALAPPDATA 'SkydiveLocal'
$marker=Join-Path $root 'managed-install.json'
$legacyMarker=Join-Path $legacyRoot 'install.json'
if(Test-Path -LiteralPath "$root\install.json"){throw 'Vorhandene portable SkyUse-Installation bleibt erhalten.'}
if((Test-Path -LiteralPath $root) -and (Get-Item -LiteralPath $root).LinkType){throw 'Umgeleiteter Installationsordner bleibt erhalten.'}
$hermes=if($env:HERMES_HOME){$env:HERMES_HOME}else{Join-Path $env:LOCALAPPDATA 'hermes'}
$codex=if($env:CODEX_HOME){$env:CODEX_HOME}else{Join-Path $env:USERPROFILE '.codex'}
if(!(Test-Path -LiteralPath "$hermes\skills")){throw 'Für diese verwaltete Installation wird Hermes benötigt.'}
if($env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'Diese Ausgabe erfordert Windows ARM64.'}
$vh=(Get-ChildItem "$hermes\installs\*\environments\*\venv\Scripts\python.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName)
$wr=Join-Path (Split-Path (Split-Path (Split-Path $vh))) 'workspace'
if(!(Test-Path -LiteralPath "$wr\hermes_cli\config_store.py")){throw 'Hermes ConfigStore fehlt.'}
$null=Get-Command codex -ErrorAction Stop
$catalog=Join-Path $root 'catalog'
$marketName=(Get-Content -LiteralPath "$sourceRoot\catalog\.agents\plugins\marketplace.json" -Raw | ConvertFrom-Json).name
if($marketName -notmatch '^[a-z0-9][a-z0-9-]*$'){throw 'Ungültige Katalogkennung.'}
$market=(codex plugin marketplace list --json | ConvertFrom-Json).marketplaces | Where-Object name -eq $marketName
if($LASTEXITCODE -ne 0){throw 'Codex-Katalog nicht lesbar.'}
if($market -and $market.root -eq "$legacyRoot\catalog" -and (Test-Path -LiteralPath $legacyMarker)){
    # Keep the existing marketplace location. Re-registering the whole
    # marketplace could unload other entries or connected clients.
    $catalog="$legacyRoot\catalog"
}elseif($market -and $market.root -ne $catalog){throw "Der Katalog $marketName existiert bereits an einem anderen Ort."}
$files=@{}
foreach($item in Get-ChildItem -LiteralPath "$sourceRoot\scripts" -Filter 'skyuse_*.py' -File){
    $name="scripts\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
$package=Join-Path $sourceRoot 'vendor\freefall'
$index=Get-Content -LiteralPath "$package\skyuse-runtime.json" -Raw | ConvertFrom-Json -AsHashtable
foreach($key in $index.files.Keys){
    $source=(Resolve-Path -LiteralPath (Join-Path $package $key)).Path
    if(!$source.StartsWith("$package\",[StringComparison]::OrdinalIgnoreCase) -or
       (Get-FileHash -LiteralPath $source).Hash -ne $index.files[$key]){throw 'Unerwartete Freefall-Quelle.'}
    $name="vendor\freefall\"+$key.Replace('/','\')
    $files[(Join-Path $root $name)]=$name
}
foreach($name in 'vendor\freefall\skyuse-runtime.json','freefall.cmd','skyuse.cmd'){
    $files[(Join-Path $root $name)]=$name
}
foreach($name in 'scripts\stream-31.dll','scripts\features.dll','scripts\sky.py','scripts\engine.py','scripts\indicator.py','scripts\continuous.py','scripts\encoder.py','scripts\skytools.py','scripts\demo.py','skydivelocal.cmd'){
    $files[(Join-Path $root $name)]=$name
}
foreach($name in 'scripts\config.yaml','scripts\pipeline_entry.py','scripts\risk.py','scripts\skyuse.py','scripts\setup_model.py','requirements-pipeline.txt','LICENSE','COMMERCIAL.md','LICENSES.md'){
    $files[(Join-Path $root $name)]=$name
}
foreach($item in Get-ChildItem -LiteralPath "$sourceRoot\scripts\skydive_pipeline" -Filter '*.py' -File){
    $name="scripts\skydive_pipeline\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
foreach($name in 'skyportable','portable_input','portable_targets','portable_stream','desktop_x11','desktop_atspi','desktop_macos','desktop_portal'){
    $files[(Join-Path $root "scripts\$name.py")]="scripts\$name.py"
}
foreach($item in Get-ChildItem -LiteralPath "$sourceRoot\benchmarks" -Filter '*.py' -File){
    $name="benchmarks\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
foreach($item in Get-ChildItem -LiteralPath "$sourceRoot\benchmarks\fixtures" -File){
    $name="benchmarks\fixtures\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
foreach($item in Get-ChildItem -LiteralPath "$sourceRoot\catalog" -File -Recurse -Force){
    $name=[IO.Path]::GetRelativePath($sourceRoot, $item.FullName)
    $files[(Join-Path $catalog ([IO.Path]::GetRelativePath("$sourceRoot\catalog",$item.FullName)))]=$name
}
$homes=@($hermes)
# Preserve profiles that already contain the integration. Never enroll unrelated profiles.
$profiles=Join-Path $hermes 'profiles'
if((Test-Path -LiteralPath $profiles -PathType Container) -and !(Get-Item -LiteralPath $profiles).LinkType){
    foreach($profile in Get-ChildItem -LiteralPath $profiles -Directory){
        if($profile.LinkType){continue}
        $hp=$profile.FullName
        if((Test-Path -LiteralPath "$hp\config.yaml" -PathType Leaf) -and
           ((Test-Path -LiteralPath "$hp\plugins\skyuse\plugin.yaml" -PathType Leaf) -or
            (Test-Path -LiteralPath "$hp\plugins\skydivelocal\plugin.yaml" -PathType Leaf))){$homes+=$hp}
    }
}
foreach($hp in $homes){
    foreach($name in 'plugin.yaml','__init__.py'){
        $files["$hp\plugins\skyuse\$name"]="hermes\$name"
    }
}
$files["$codex\skills\skyuse\SKILL.md"]='SKILL.md'
$files["$codex\skills\skyuse\agents\openai.yaml"]='agents\openai.yaml'
$files["$hermes\skills\skyuse\SKILL.md"]='SKILL.md'
$files["$hermes\bin\skydivelocal.cmd"]='skydivelocal.cmd'
$files["$root\sky_use.cmd"]='sky_use.cmd'
$files["$hermes\bin\sky_use.cmd"]='sky_use.cmd'
$previous=@{}
if(Test-Path -LiteralPath $marker){
    $previous=Get-Content -LiteralPath $marker -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
}elseif(Test-Path -LiteralPath $legacyMarker){
    $previous=Get-Content -LiteralPath $legacyMarker -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $config=Join-Path $legacyRoot 'scripts\config.yaml'
    if((Test-Path -LiteralPath $config) -and (Get-FileHash -LiteralPath $config).Hash -ne $previous[$config]){
        throw 'Die bisherige Konfiguration wurde angepasst. Die alte Installation bleibt unverändert.'
    }
}
foreach($name in 'skyuse','freefall'){
    $dest=Join-Path $hermes "bin\$name.cmd"
    if(!$previous.ContainsKey($dest)){
        if(!$Commands){continue}
        if((Test-Path -LiteralPath $dest) -or (Get-Command $name -ErrorAction SilentlyContinue)){
            Write-Warning "Der vorhandene Befehl $name bleibt unverändert. Der lokale Starter liegt unter $root."
            continue
        }
    }
    $files[$dest]="bin\$name-managed.cmd"
}
$retired=@()
$renamed=@()
foreach($dest in $files.Keys){
    if($dest -notmatch '\\(plugins|skills)\\skyuse\\'){continue}
    $item=$dest -replace '\\(plugins|skills)\\skyuse\\','\$1\skydivelocal\'
    if(!$previous.ContainsKey($item) -or !(Test-Path -LiteralPath $item -PathType Leaf)){continue}
    if((Get-Item -LiteralPath $item).LinkType -or (Get-Item -LiteralPath (Split-Path -Parent $item)).LinkType -or
       (Get-FileHash -LiteralPath $item).Hash -ne $previous[$item]){
        throw "Geänderte bisherige Registrierung bleibt erhalten. $item"
    }
    $renamed+=$item
}
# Retire only unchanged executables owned by the previous installer.
foreach($relative in 'scripts\skydive_pipeline\service.py','benchmarks\run_spark_benchmark.py',
                      'benchmarks\fetch_spark_models.py','benchmarks\serve_spark.py'){
    $item=Join-Path $root $relative
    if(!$previous.ContainsKey($item) -or !(Test-Path -LiteralPath $item -PathType Leaf)){continue}
    if((Get-Item -LiteralPath $item).LinkType -or (Get-Item -LiteralPath (Split-Path -Parent $item)).LinkType -or
       (Get-Item -LiteralPath $root).LinkType -or (Get-FileHash -LiteralPath $item).Hash -ne $previous[$item]){
        throw "Geänderte bisherige Datei bleibt erhalten. $item"
    }
    $retired+=$item
}
$plan=& "$sourceRoot\distribution\managed_files.ps1" -SourceRoot $sourceRoot -Files $files -Previous $previous
$next=$plan.Hashes
$updates=$plan.Updates
foreach($guide in $plan.PreservedSkills){
    Write-Warning "Die lokal angepasste SkyUse-Anleitung bleibt erhalten. $guide"
}
$pipelinePython=Join-Path $root 'pipeline-venv\Scripts\python.exe'
$needPackages=!(Test-Path -LiteralPath $pipelinePython) -or ($updates -contains "$root\requirements-pipeline.txt")
if(!(Test-Path -LiteralPath $pipelinePython)){
    if(Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue){
        & py.exe -3.13 -I -m venv (Join-Path $root 'pipeline-venv')
    }else{
        & python.exe -I -m venv (Join-Path $root 'pipeline-venv')
    }
    if($LASTEXITCODE){throw 'Isolierte Pipeline-Umgebung konnte nicht erstellt werden.'}
}
if(!$needPackages){
    & $pipelinePython -I -B -c "from importlib.metadata import version;from pathlib import Path;import sys;sys.exit(any(version(p)!=v for p,v in (s.split('==') for s in Path(sys.argv[1]).read_text().splitlines() if s.strip())))" "$sourceRoot\requirements-pipeline.txt"
    $needPackages=$LASTEXITCODE -ne 0
}
if($needPackages){
    & $pipelinePython -I -B -m pip install --disable-pip-version-check --no-input --only-binary=:all: -r "$sourceRoot\requirements-pipeline.txt"
    if($LASTEXITCODE){throw 'Pipeline-Abhängigkeiten konnten nicht installiert werden.'}
}
function Install-SkyUseLibrary([string]$Source,[string]$Destination) {
    # A running client can have this exact managed DLL mapped. Windows permits
    # renaming a mapped image without unloading it from that client.
    if(!(Test-Path -LiteralPath $Destination)){
        [IO.File]::Copy($Source,$Destination)
        return
    }
    if((Get-Item -LiteralPath $Destination).LinkType -or
       (Get-FileHash -LiteralPath $Destination).Hash -ne $previous[$Destination]){
        throw "Geänderte Bibliothek bleibt erhalten. $Destination"
    }
    $staged="$Destination.$($next[$Destination]).next"
    if(!(Test-Path -LiteralPath $staged)){[IO.File]::Copy($Source,$staged)}
    if((Get-Item -LiteralPath $staged).LinkType -or (Get-FileHash -LiteralPath $staged).Hash -ne $next[$Destination]){
        throw "Zwischendatei weicht ab. $staged"
    }
    try { [IO.File]::Move($staged,$Destination,$true) }
    catch [IO.IOException],[UnauthorizedAccessException] {
        $inUse="$Destination.$($previous[$Destination]).in-use.disabled"
        [IO.File]::Move($Destination,$inUse)
        try { [IO.File]::Move($staged,$Destination) }
        catch { [IO.File]::Move($inUse,$Destination); throw }
        Write-Verbose "Bisherige Bibliothek bleibt für laufenden Client geladen. $inUse"
    }
}
foreach($dest in ($updates | Sort-Object -Property { [IO.Path]::GetExtension($_) -ne '.dll' })){
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
    $source=Join-Path $sourceRoot $files[$dest]
    if([IO.Path]::GetExtension($dest) -eq '.dll'){Install-SkyUseLibrary $source $dest}
    else {
        # Already running readers see a whole old file or a whole new file.
        $stage=$dest+'.'+[guid]::NewGuid().ToString('N')+'.next'
        [IO.File]::Copy($source,$stage)
        try {
            if((Get-FileHash -LiteralPath $stage).Hash -ne $next[$dest]){
                throw "Quelle während der Installation geändert. $source"
            }
            if((Test-Path -LiteralPath $dest) -and ((Get-Item -LiteralPath $dest).LinkType -or
               (Get-FileHash -LiteralPath $dest).Hash -ne $previous[$dest])){
                throw "Datei während der Installation geändert. $dest"
            }
            [IO.File]::Move($stage,$dest,$true)
        } finally {
            if([IO.File]::Exists($stage)){[IO.File]::Delete($stage)}
        }
    }
}
foreach($item in $retired){
    if((Get-Item -LiteralPath $item).LinkType -or (Get-FileHash -LiteralPath $item).Hash -ne $previous[$item]){
        throw "Datei während der Installation geändert. $item"
    }
    Remove-Item -LiteralPath $item -ErrorAction Stop
}
function Write-SkyUseReceipt([Collections.IDictionary]$Values){
    $receipt=$marker+'.'+[guid]::NewGuid().ToString('N')+'.next'
    $Values | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding utf8NoBOM
    [IO.File]::Move($receipt,$marker,$true)
}
$changed=($updates.Count -or $retired.Count -or $renamed.Count -or !(Test-Path -LiteralPath $marker))
if($changed){
    # Keep ownership of every pending old entry so an interrupted
    # registration is resumable without touching any modified files.
    $pending=$next.Clone()
    foreach($item in $renamed){$pending[$item]=$previous[$item]}
    Write-SkyUseReceipt $pending
}
$companion=Join-Path $root 'companion\current.json'
$existingCompanion=if(Test-Path -LiteralPath $companion){Get-Content -LiteralPath $companion -Raw | ConvertFrom-Json}
elseif(Test-Path -LiteralPath "$legacyRoot\companion\current.json"){Get-Content -LiteralPath "$legacyRoot\companion\current.json" -Raw | ConvertFrom-Json}
if($WithFreefall -or $LocalSpeech -or $existingCompanion.enabled){
    $extra=@()
    if($LocalSpeech -or $existingCompanion.local_stt){$extra+='--local-stt'}
    if(!(Test-Path -LiteralPath $companion) -or !$existingCompanion.enabled -or
       ($LocalSpeech -and !$existingCompanion.local_stt) -or
       $existingCompanion.snapshot -ne $next["$root\vendor\freefall\skyuse-runtime.json"] -or
       $existingCompanion.venv -notmatch '^[0-9a-f]{16}$' -or
       !(Test-Path -LiteralPath "$root\companion\$($existingCompanion.venv)\Scripts\python.exe")){
        & $pipelinePython -I -B -X utf8 "$root\scripts\skyuse_companion.py" companion install @extra
        if($LASTEXITCODE -ne 0){throw 'Freefall-Integration konnte nicht eingerichtet werden.'}
    }
}
if($Shortcut){
    & $pipelinePython -I -B -X utf8 "$root\scripts\skyuse_companion.py" shortcut install
    if($LASTEXITCODE -ne 0){throw 'Studio-Verknüpfung konnte nicht eingerichtet werden.'}
    if($LocalSpeech){
        & $pipelinePython -I -B -X utf8 "$root\scripts\skyuse_companion.py" shortcut install --voice
        if($LASTEXITCODE -ne 0){throw 'Voice-Verknüpfung konnte nicht eingerichtet werden.'}
    }
}
& $vh -B -X utf8 "$sourceRoot\enable_hermes.py" $wr @homes
if($LASTEXITCODE -ne 0){throw 'Hermes konnte nicht aktiviert werden.'}
if(!$market){
    codex plugin marketplace add $catalog
    if($LASTEXITCODE -ne 0){throw 'Lokaler Codex-Katalog konnte nicht registriert werden.'}
}
$id="skyuse@$marketName"
$expected=(Get-Content -LiteralPath "$catalog\plugins\skyuse\.codex-plugin\plugin.json" -Raw | ConvertFrom-Json).version
$allPlugins=(codex plugin list -m $marketName --json | ConvertFrom-Json).installed
$installed=$allPlugins | Where-Object pluginId -eq $id
if($LASTEXITCODE -ne 0){throw 'Codex-Pluginliste nicht lesbar.'}
if(!$installed -or $installed.version -ne $expected -or ($updates | Where-Object { $_.StartsWith($catalog) })){
    codex plugin add $id
    if($LASTEXITCODE -ne 0){throw 'SkyUse konnte nicht in Codex installiert werden.'}
    $active=(codex plugin list -m $marketName --json | ConvertFrom-Json).installed | Where-Object pluginId -eq $id
    if($LASTEXITCODE -ne 0 -or $active.version -ne $expected){throw 'Codex hat das Plugin noch nicht aktualisiert.'}
}
if(Select-String -Quiet -SimpleMatch -LiteralPath "$codex\config.toml" -Pattern '[plugins."skydivelocal@asus-local"]' -ErrorAction SilentlyContinue){
    # Windows refuses removal when a long-lived client uses the plugin
    # directory as its working directory. Retire only the exact old switch.
    # The per-version cache is owned by Codex and can remain open.
    & $pipelinePython -I -B -X utf8 "$sourceRoot\distribution\retire_codex.py" $codex
    if($LASTEXITCODE -ne 0){throw 'Vorherige Codex-Registrierung konnte nicht abgelöst werden.'}
}
foreach($item in $renamed){
    if((Get-Item -LiteralPath $item).LinkType -or (Get-FileHash -LiteralPath $item).Hash -ne $previous[$item]){
        throw "Datei während der Installation geändert. $item"
    }
    Remove-Item -LiteralPath $item -ErrorAction Stop
}
if($renamed.Count){Write-SkyUseReceipt $next}
[pscustomobject]@{Updated=$updates.Count;Retired=($retired.Count + $renamed.Count);Runtime=$root;Codex=$id;Hermes=$homes.Count}
