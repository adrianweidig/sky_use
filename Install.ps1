#Requires -Version 7.0
# Windows ARM64. Install the two local plugin adapters, skills and shared runtime on this ASUS.
param([switch]$WithFreefall, [switch]$LocalSpeech, [switch]$Shortcut, [switch]$Commands)
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'SkydiveLocal'
$hermes=Join-Path $env:LOCALAPPDATA 'hermes'
$codex=if($env:CODEX_HOME){$env:CODEX_HOME}else{Join-Path $env:USERPROFILE '.codex'}
$py=Join-Path $env:LOCALAPPDATA 'ASUS-Qwen4\venv\Scripts\python.exe'
if(!(Test-Path -LiteralPath $py) -or !(Test-Path -LiteralPath "$hermes\skills")){throw 'Lokale ASUS-Laufzeit oder Hermes fehlt.'}
if($env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'Diese Ausgabe erfordert Windows ARM64.'}
$vh=(Get-ChildItem "$hermes\installs\*\environments\*\venv\Scripts\python.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName)
$wr=Join-Path (Split-Path (Split-Path (Split-Path $vh))) 'workspace'
if(!(Test-Path -LiteralPath "$wr\hermes_cli\config_store.py")){throw 'Hermes ConfigStore fehlt.'}
$null=Get-Command codex -ErrorAction Stop
$catalog=Join-Path $root 'catalog'
$market=(codex plugin marketplace list --json | ConvertFrom-Json).marketplaces | Where-Object name -eq 'asus-local'
if($LASTEXITCODE -ne 0){throw 'Codex-Katalog nicht lesbar.'}
if($market -and $market.root -ne $catalog){throw 'asus-local existiert bereits an einem anderen Ort.'}
$files=@{}
foreach($item in Get-ChildItem -LiteralPath "$PSScriptRoot\scripts" -Filter 'skyuse_*.py' -File){
    $name="scripts\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
$package=Join-Path $PSScriptRoot 'vendor\freefall'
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
foreach($name in 'scripts\config.yaml','scripts\pipeline_entry.py','scripts\risk.py','scripts\skyuse.py','scripts\setup_model.py','requirements-pipeline.txt','LICENSES.md'){
    $files[(Join-Path $root $name)]=$name
}
foreach($item in Get-ChildItem -LiteralPath "$PSScriptRoot\scripts\skydive_pipeline" -Filter '*.py' -File){
    $name="scripts\skydive_pipeline\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
foreach($name in 'skyportable','portable_input','portable_targets','portable_stream','desktop_x11','desktop_atspi','desktop_macos','desktop_portal'){
    $files[(Join-Path $root "scripts\$name.py")]="scripts\$name.py"
}
foreach($item in Get-ChildItem -LiteralPath "$PSScriptRoot\benchmarks" -Filter '*.py' -File){
    $name="benchmarks\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
foreach($item in Get-ChildItem -LiteralPath "$PSScriptRoot\benchmarks\fixtures" -File){
    $name="benchmarks\fixtures\$($item.Name)"
    $files[(Join-Path $root $name)]=$name
}
foreach($item in Get-ChildItem -LiteralPath "$PSScriptRoot\catalog" -File -Recurse -Force){
    $name=[IO.Path]::GetRelativePath($PSScriptRoot, $item.FullName)
    $files[(Join-Path $root $name)]=$name
}
$homes=@($hermes)
foreach($profileName in 'complex','routine','standard','model-test'){
    $hp=Join-Path "$hermes\profiles" $profileName
    if(Test-Path -LiteralPath "$hp\config.yaml"){$homes+=$hp}
}
foreach($hp in $homes){
    foreach($name in 'plugin.yaml','__init__.py'){
        $files["$hp\plugins\skydivelocal\$name"]="hermes\$name"
    }
}
$files["$codex\skills\skydivelocal\SKILL.md"]='SKILL.md'
$files["$codex\skills\skydivelocal\agents\openai.yaml"]='agents\openai.yaml'
$files["$hermes\skills\skydivelocal\SKILL.md"]='SKILL.md'
$files["$hermes\bin\skydivelocal.cmd"]='skydivelocal.cmd'
$files["$root\sky_use.cmd"]='sky_use.cmd'
$files["$hermes\bin\sky_use.cmd"]='sky_use.cmd'
$marker=Join-Path $root 'install.json'
$previous=@{}
if(Test-Path -LiteralPath $marker){
    $previous=Get-Content -LiteralPath $marker -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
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
$next=@{}
$updates=@()
$retired=@()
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
foreach($dest in $files.Keys){
    $source=Join-Path $PSScriptRoot $files[$dest]
    $next[$dest]=(Get-FileHash -LiteralPath $source).Hash
    if(Test-Path -LiteralPath $dest){
        $current=(Get-FileHash -LiteralPath $dest).Hash
        if($current -eq $next[$dest]){continue}
        if($current -ne $previous[$dest]){throw "Abweichende vorhandene Datei bleibt erhalten. $dest"}
    }
    $updates+=$dest
}
$pipelinePython=Join-Path $root 'pipeline-venv\Scripts\python.exe'
if(!(Test-Path -LiteralPath $pipelinePython)){
    & $py -m venv (Join-Path $root 'pipeline-venv')
    if($LASTEXITCODE){throw 'Isolierte Pipeline-Umgebung konnte nicht erstellt werden.'}
}
& $pipelinePython -m pip install --disable-pip-version-check --no-input --only-binary=:all: -r "$PSScriptRoot\requirements-pipeline.txt"
if($LASTEXITCODE){throw 'Pipeline-Abhängigkeiten konnten nicht installiert werden.'}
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
    $source=Join-Path $PSScriptRoot $files[$dest]
    if([IO.Path]::GetExtension($dest) -eq '.dll'){Install-SkyUseLibrary $source $dest}
    else {Copy-Item -LiteralPath $source -Destination $dest -Force}
}
foreach($item in $retired){
    if((Get-Item -LiteralPath $item).LinkType -or (Get-FileHash -LiteralPath $item).Hash -ne $previous[$item]){
        throw "Datei während der Installation geändert. $item"
    }
    Remove-Item -LiteralPath $item -ErrorAction Stop
}
if($updates.Count -or $retired.Count -or !(Test-Path -LiteralPath $marker)){
    $next | ConvertTo-Json | Set-Content -LiteralPath $marker -Encoding utf8NoBOM
}
$companion=Join-Path $root 'companion\current.json'
if($WithFreefall -or $LocalSpeech -or ((Test-Path -LiteralPath $companion) -and (Get-Content -LiteralPath $companion -Raw | ConvertFrom-Json).enabled)){
    $extra=@()
    if($LocalSpeech){$extra+='--local-stt'}
    & $pipelinePython -I -B -X utf8 "$root\scripts\skyuse_companion.py" companion install @extra
    if($LASTEXITCODE -ne 0){throw 'Freefall-Integration konnte nicht eingerichtet werden.'}
}
if($Shortcut){
    & $pipelinePython -I -B -X utf8 "$root\scripts\skyuse_companion.py" shortcut install
    if($LASTEXITCODE -ne 0){throw 'Studio-Verknüpfung konnte nicht eingerichtet werden.'}
}
& $vh -B -X utf8 "$PSScriptRoot\enable_hermes.py" $wr @homes
if($LASTEXITCODE -ne 0){throw 'Hermes konnte nicht aktiviert werden.'}
if(!$market){
    codex plugin marketplace add $catalog
    if($LASTEXITCODE -ne 0){throw 'Lokaler Codex-Katalog konnte nicht registriert werden.'}
}
$id='skydivelocal@asus-local'
$expected=(Get-Content -LiteralPath "$catalog\plugins\skydivelocal\.codex-plugin\plugin.json" -Raw | ConvertFrom-Json).version
$installed=(codex plugin list -m asus-local --json | ConvertFrom-Json).installed | Where-Object pluginId -eq $id
if($LASTEXITCODE -ne 0){throw 'Codex-Pluginliste nicht lesbar.'}
if(!$installed -or $installed.version -ne $expected -or ($updates | Where-Object { $_.StartsWith($catalog) })){
    codex plugin add $id
    if($LASTEXITCODE -ne 0){throw 'SkydiveLocal konnte nicht in Codex installiert werden.'}
    $active=(codex plugin list -m asus-local --json | ConvertFrom-Json).installed | Where-Object pluginId -eq $id
    if($LASTEXITCODE -ne 0 -or $active.version -ne $expected){throw 'Codex hat das Plugin noch nicht aktualisiert.'}
}
[pscustomobject]@{Updated=$updates.Count;Retired=$retired.Count;Runtime=$root;Codex='skydivelocal@asus-local';Hermes=$homes.Count}
