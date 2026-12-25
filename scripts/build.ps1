param([Parameter(Mandatory)][string]$BuildDirectory,
      [ValidateSet('arm64','x64','x86')][string]$Arch=$env:PROCESSOR_ARCHITECTURE.ToLowerInvariant().Replace('amd64','x64'),
      [switch]$FeaturesOnly,[switch]$StreamOnly,[switch]$UiaTestOnly,[string]$WebViewTestSdk,[switch]$CppReference,
      [switch]$OcrTestOnly,[switch]$InputTestOnly)
$ErrorActionPreference = 'Stop'
if (([int][bool]$StreamOnly+[int][bool]$FeaturesOnly+[int][bool]$UiaTestOnly+[int][bool]$WebViewTestSdk+[int][bool]$CppReference+[int][bool]$OcrTestOnly+[int][bool]$InputTestOnly) -gt 1){throw 'Nur ein Build-Ziel wählen.'}
if($WebViewTestSdk){$WebViewTestSdk=(Resolve-Path -LiteralPath $WebViewTestSdk).Path}
$hostArch=$env:PROCESSOR_ARCHITECTURE.ToLowerInvariant().Replace('amd64','x64')
$outDir=if($Arch -eq 'arm64'){$PSScriptRoot}else{(New-Item -ItemType Directory -Force -Path "$PSScriptRoot\$Arch").FullName}
$vc = Get-ChildItem 'C:\Program Files\Microsoft Visual Studio\*\*\VC\Tools\MSVC\*' -Directory |
    Where-Object {Test-Path -LiteralPath "$($_.FullName)\bin\Host$hostArch\$Arch\cl.exe"} |
    Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty FullName
$sdk = 'C:\Program Files (x86)\Windows Kits\10'
$v = Get-ChildItem "$sdk\Include" -Directory | Sort-Object {[version]$_.Name} -Descending |
    Select-Object -First 1 -ExpandProperty Name
if (!$vc -or !$v) {throw "MSVC für $Arch oder Windows SDK fehlt."}
$build = New-Item -ItemType Directory -Force -Path $BuildDirectory
Push-Location -LiteralPath $build.FullName
$old = @($env:PATH,$env:INCLUDE,$env:LIB)
try {
    $env:PATH = "$vc\bin\Host$hostArch\$Arch;$sdk\bin\$v\$hostArch;$env:PATH"
    $env:INCLUDE = "$vc\include;" + (('ucrt','um','shared','winrt','cppwinrt' | ForEach-Object {"$sdk\Include\$v\$_"}) -join ';')
    $env:LIB = "$vc\lib\$Arch;$sdk\Lib\$v\um\$Arch;$sdk\Lib\$v\ucrt\$Arch"
    $compiler="$vc\bin\Host$hostArch\$Arch\cl.exe"
    if ($InputTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\input_policy.cpp" /link /OUT:input_policy.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "MSVC exit $LASTEXITCODE"}
        & .\input_policy.exe
        if ($LASTEXITCODE) {throw "Input rules test exit $LASTEXITCODE"}
        Write-Output "Input and frame rules passed ($Arch)."
        return
    }
    if ($CppReference){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /O2 /EHsc /MT /LD /W4 /guard:cf "$PSScriptRoot\features.cpp" /link /OUT:features-cpp.dll /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Feature build exit $LASTEXITCODE"}
        return
    }
    if (!$StreamOnly -and !$UiaTestOnly -and !$OcrTestOnly -and !$WebViewTestSdk){
        $triple=@{arm64='aarch64'; x64='x86_64'; x86='i686'}[$Arch]+'-pc-windows-msvc'
        $target=Join-Path $build.FullName 'rust'
        & cargo build --manifest-path "$PSScriptRoot\..\native\Cargo.toml" --target-dir $target --offline --locked --release --target $triple
        if ($LASTEXITCODE){throw "Rust build exit $LASTEXITCODE"}
        $image=Join-Path $target "$triple\release\skyuse_vision.dll"
        $destination=Join-Path $outDir 'features.dll'
        if (!(Test-Path -LiteralPath $destination) -or (Get-FileHash $image).Hash -ne (Get-FileHash $destination).Hash){
            Copy-Item -LiteralPath $image -Destination $destination -Force
        }
    }
    if ($FeaturesOnly){return}
    & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T cs_5_0 /E main /Fh downscale.h /Vn scaled_shader (Join-Path $PSScriptRoot 'downscale.hlsl')
    if ($LASTEXITCODE) {throw "Shader exit $LASTEXITCODE"}
    $env:INCLUDE = "$($build.FullName);$env:INCLUDE"
    if ($OcrTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W3 /guard:cf /DUNICODE /D_UNICODE "$PSScriptRoot\..\test\ocr_panels.cpp" /link /OUT:ocr_panels.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "OCR fixture build exit $LASTEXITCODE"}
        return
    }
    if ($WebViewTestSdk){
        $loader=Join-Path $WebViewTestSdk 'WebView2Loader.dll'
        $signature=Get-AuthenticodeSignature -LiteralPath $loader
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Microsoft Corporation'){throw 'Microsoft-Signatur fehlt.'}
        $env:INCLUDE="$WebViewTestSdk;$env:INCLUDE"
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W3 /guard:cf /DUNICODE /D_UNICODE "$PSScriptRoot\..\test\webview2_benchmark.cpp" /link /OUT:webview2_benchmark.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "WebView2 compilation exit $LASTEXITCODE"}
        & .\webview2_benchmark.exe $loader
        if ($LASTEXITCODE) {throw "WebView2 test exit $LASTEXITCODE"}
        return
    }
    if ($UiaTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W3 /guard:cf /DUNICODE /D_UNICODE "$PSScriptRoot\..\test\uia_benchmark.cpp" /link /OUT:uia_benchmark.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "UIA test compilation exit $LASTEXITCODE"}
        & .\uia_benchmark.exe
        if ($LASTEXITCODE) {throw "UIA test exit $LASTEXITCODE"}
        & .\uia_benchmark.exe --slow
        if ($LASTEXITCODE) {throw "UIA timeout test exit $LASTEXITCODE"}
        return
    }
    # WinRT embeds the source spelling in some exception diagnostics. Pass the
    # basename only so a packaged DLL contains no local user or checkout path.
    $stream=Join-Path $build.FullName 'stream.dll'
    Push-Location -LiteralPath $PSScriptRoot
    try {
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /LD /W3 /guard:cf /DUNICODE /D_UNICODE "/Fo$($build.FullName)\stream.obj" stream.cpp /link "/OUT:$stream" "/IMPLIB:$($build.FullName)\stream.lib" /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "MSVC exit $LASTEXITCODE"}
    } finally { Pop-Location }
    $diagnostics=[Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($stream))
    if ($diagnostics.Contains($PSScriptRoot) -or $diagnostics -match '(?i)[a-z]:[\\/]users[\\/]'){
        throw "Lokaler Pfad im Build. Vor der Weitergabe entfernen."
    }
    Copy-Item -LiteralPath $stream -Destination (Join-Path $outDir 'stream-31.dll') -Force
} finally {
    $env:PATH,$env:INCLUDE,$env:LIB = $old
    Pop-Location
}
