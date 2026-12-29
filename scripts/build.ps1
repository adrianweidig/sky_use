param([Parameter(Mandatory)][string]$BuildDirectory,
      [ValidateSet('arm64','x64','x86')][string]$Arch=$env:PROCESSOR_ARCHITECTURE.ToLowerInvariant().Replace('amd64','x64'),
      [switch]$FeaturesOnly,[switch]$StreamOnly,[switch]$UiaTestOnly,[string]$WebViewTestSdk,[switch]$CppReference,
      [switch]$OcrTestOnly,[switch]$InputTestOnly,[switch]$GraphicsTestOnly,[switch]$LabProbeOnly,
      [switch]$VideoTestOnly,[switch]$CodecTestOnly,[switch]$ChannelTestOnly,
      [switch]$MotionTestOnly,[switch]$DisplayTestOnly,[switch]$CursorTestOnly,[switch]$LayoutTestOnly,[switch]$StageOnly)
$ErrorActionPreference = 'Stop'
$targets = @($StreamOnly,$FeaturesOnly,$UiaTestOnly,$WebViewTestSdk,$CppReference,$OcrTestOnly,
             $InputTestOnly,$GraphicsTestOnly,$LabProbeOnly,$VideoTestOnly,$CodecTestOnly,$ChannelTestOnly,$MotionTestOnly,$DisplayTestOnly,$CursorTestOnly,$LayoutTestOnly)
if (@($targets | Where-Object { [bool]$_ }).Count -gt 1){throw 'Nur ein Build-Ziel wählen.'}
if ($StageOnly -and !$StreamOnly){throw 'StageOnly erfordert StreamOnly.'}
# The three fixtures that include stream.cpp depend on all of its shaders,
# even when the particular test will consume only artificial CPU images.
$usesStream = $StreamOnly -or $OcrTestOnly -or $UiaTestOnly -or $WebViewTestSdk -or !@($targets | Where-Object { [bool]$_ }).Count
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
    if ($CodecTestOnly -or $ChannelTestOnly){
        $runner=if ($ChannelTestOnly) {'video_channel'} else {'video_encoder'}
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\$runner.cpp" /link "/OUT:$runner.exe" /DELAYLOAD:MFPlat.DLL /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Encoder build exit $LASTEXITCODE"}
        & ".\$runner.exe"
        if ($LASTEXITCODE) {throw "Encoder test exit $LASTEXITCODE"}
        return
    }
    if ($VideoTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\video_surface.cpp" /link /OUT:video_surface.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Video build exit $LASTEXITCODE"}
        & .\video_surface.exe
        if ($LASTEXITCODE) {throw "Video test exit $LASTEXITCODE"}
        return
    }
    if ($LabProbeOnly){
        if ($Arch -eq 'x86'){throw "Windows Sandbox needs a 64-bit build."}
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W3 /guard:cf /DUNICODE /D_UNICODE "$PSScriptRoot\..\test\sandbox_probe.cpp" /link /SUBSYSTEM:WINDOWS /OUT:SkyUse-Fenstertest.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Guest probe build exit $LASTEXITCODE"}
        return
    }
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
    if ($usesStream -or $CursorTestOnly){
        foreach($shader in 'vertex','pixel'){
            $profile=if($shader -eq 'vertex'){'vs_5_0'}else{'ps_5_0'}
            & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T $profile /E $shader /Fh "cursor_$shader.h" /Vn "cursor_$shader" (Join-Path $PSScriptRoot 'cursor_effects.hlsl')
            if ($LASTEXITCODE) {throw "Cursor $shader shader exit $LASTEXITCODE"}
        }
    }
    if ($CursorTestOnly){
        $env:INCLUDE = "$($build.FullName);$env:INCLUDE"
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\cursor_effects.cpp" /link /OUT:cursor_effects.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Cursor fixture build exit $LASTEXITCODE"}
        & .\cursor_effects.exe
        if ($LASTEXITCODE) {throw "Cursor fixture exit $LASTEXITCODE"}
        return
    }
    if ($usesStream -or $DisplayTestOnly){
        & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T cs_5_0 /E main /Fh display_scale_shader.h /Vn display_scale_shader (Join-Path $PSScriptRoot 'display_scale.hlsl')
        if ($LASTEXITCODE) {throw "Display shader exit $LASTEXITCODE"}
    }
    if ($DisplayTestOnly){
        $env:INCLUDE = "$($build.FullName);$env:INCLUDE"
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\display_surface.cpp" /link /OUT:display_surface.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Display fixture build exit $LASTEXITCODE"}
        & .\display_surface.exe
        if ($LASTEXITCODE) {throw "Display shader test exit $LASTEXITCODE"}
        return
    }
    if (!$StreamOnly -and !$GraphicsTestOnly -and !$UiaTestOnly -and !$OcrTestOnly -and !$WebViewTestSdk -and !$MotionTestOnly -and !$LayoutTestOnly){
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
    if ($usesStream -or $LayoutTestOnly){
        & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T cs_5_1 /E main /Fh edge_mask_shader.h /Vn edge_mask_shader (Join-Path $PSScriptRoot 'edge_mask.hlsl')
        if ($LASTEXITCODE) {throw "Edge compute shader exit $LASTEXITCODE"}
        & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T cs_5_0 /E main /D SKYUSE_LAYOUT=1 /Fh layout_scale.h /Vn layout_shader (Join-Path $PSScriptRoot 'downscale.hlsl')
        if ($LASTEXITCODE) {throw "Layout shader exit $LASTEXITCODE"}
    }
    & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T cs_5_0 /E main /Fh downscale.h /Vn scaled_shader (Join-Path $PSScriptRoot 'downscale.hlsl')
    if ($LASTEXITCODE) {throw "Shader exit $LASTEXITCODE"}
    $env:INCLUDE = "$($build.FullName);$env:INCLUDE"
    if ($LayoutTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\layout_scale.cpp" /link /OUT:layout_scale.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Layout fixture build exit $LASTEXITCODE"}
        & .\layout_scale.exe
        if ($LASTEXITCODE) {throw "Layout fixture exit $LASTEXITCODE"}
        return
    }
    if ($usesStream -or $MotionTestOnly){
        & "$sdk\bin\$v\$hostArch\fxc.exe" /nologo /T cs_5_0 /E main /Fh motion_grid_shader.h /Vn motion_grid_shader (Join-Path $PSScriptRoot 'motion_grid.hlsl')
        if ($LASTEXITCODE) {throw "Motion shader exit $LASTEXITCODE"}
    }
    if ($MotionTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\motion_grid.cpp" /link /OUT:motion_grid.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "Motion grid build exit $LASTEXITCODE"}
        & .\motion_grid.exe
        if ($LASTEXITCODE) {throw "Motion grid test exit $LASTEXITCODE"}
        return
    }
    if ($GraphicsTestOnly){
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /O2 /EHsc /MT /W4 /guard:cf "$PSScriptRoot\..\test\warp_device.cpp" /link /OUT:warp_device.exe /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "WARP build exit $LASTEXITCODE"}
        & .\warp_device.exe
        if ($LASTEXITCODE) {throw "WARP test exit $LASTEXITCODE"}
        return
    }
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
        & $compiler /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /LD /W3 /guard:cf /DUNICODE /D_UNICODE "/Fo$($build.FullName)\stream.obj" stream.cpp /link "/OUT:$stream" "/IMPLIB:$($build.FullName)\stream.lib" /DELAYLOAD:MFPlat.DLL /DYNAMICBASE /NXCOMPAT
        if ($LASTEXITCODE) {throw "MSVC exit $LASTEXITCODE"}
    } finally { Pop-Location }
    $diagnostics=[Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($stream))
    if ($diagnostics.Contains($PSScriptRoot) -or $diagnostics -match '(?i)[a-z]:[\\/]users[\\/]'){
        throw "Lokaler Pfad im Build. Vor der Weitergabe entfernen."
    }
    if (!$StageOnly){Copy-Item -LiteralPath $stream -Destination (Join-Path $outDir 'stream-31.dll') -Force}
} finally {
    $env:PATH,$env:INCLUDE,$env:LIB = $old
    Pop-Location
}
