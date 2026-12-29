#Requires -Version 7.3
# Build the neutral D3D11 test from this checkout in an isolated folder.
# No SDK download, installation, model, input session, capture or route change.
[CmdletBinding()]
param(
    [string]$CudlaDll,
    [string]$Python,
    [switch]$Dual,
    [switch]$Load,
    [switch]$BuildOnly
)
$ErrorActionPreference='Stop'
if([Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'Arm64' -or !$IsWindows){
    throw 'This fixture requires native Windows ARM64.'
}
if(!$BuildOnly){
    if(!$CudlaDll -or ![IO.Path]::IsPathFullyQualified($CudlaDll) -or $CudlaDll -notmatch '^[A-Za-z]:[\\/]'){
        throw 'Pass an absolute path to the trusted local NVIDIA cudla.dll.'
    }
    $item=Get-Item -LiteralPath $CudlaDll
    if($item.LinkType -or $item.PSIsContainer -or $item.Name -cne 'cudla.dll' -or $item.PSDrive.DisplayRoot){
        throw 'A local, regular cudla.dll is required.'
    }
    $sig=Get-AuthenticodeSignature -LiteralPath $item.FullName
    if($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '(^|, )CN=NVIDIA Corporation(,|$)'){
        throw 'Cannot confirm the NVIDIA signature.'
    }
    if(!$Python){$Python=(Get-Command python.exe -CommandType Application | Select-Object -First 1).Source}
    if(![IO.Path]::IsPathFullyQualified($Python) -or !(Test-Path -LiteralPath $Python -PathType Leaf)){
        throw 'A local Python interpreter is required.'
    }
}
$sdk='C:\Program Files (x86)\Windows Kits\10'
$ver=Get-ChildItem -LiteralPath "$sdk\Include" -Directory |
    Where-Object {Test-Path -LiteralPath "$sdk\bin\$($_.Name)\arm64\fxc.exe"} |
    Sort-Object {[version]$_.Name} -Descending | Select-Object -First 1 -ExpandProperty Name
$vc=Get-ChildItem 'C:\Program Files\Microsoft Visual Studio\*\*\VC\Tools\MSVC\*' -Directory |
    Where-Object {Test-Path -LiteralPath "$($_.FullName)\bin\Hostarm64\arm64\cl.exe"} |
    Sort-Object {[version]$_.Name} -Descending | Select-Object -First 1 -ExpandProperty FullName
if(!$vc -or !$ver){throw 'MSVC and the Windows SDK with an ARM64 shader compiler are required.'}
$cl="$vc\bin\Hostarm64\arm64\cl.exe"
$fx="$sdk\bin\$ver\arm64\fxc.exe"
$src=Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts'
$before=@($env:INCLUDE,$env:LIB)
$work=[IO.Directory]::CreateTempSubdirectory('skyuse-dla-')
$parent=(Get-Item -LiteralPath ([IO.Path]::GetTempPath())).FullName.TrimEnd('\')
if($work.Parent.FullName -ne $parent -or $work.LinkType){throw 'Unexpected temporary location.'}
Push-Location -LiteralPath $work.FullName
try{
    $env:INCLUDE="$($work.FullName);$vc\include;"+(('ucrt','um','shared','winrt','cppwinrt'|
        ForEach-Object {"$sdk\Include\$ver\$_"})-join ';')
    $env:LIB="$vc\lib\arm64;$sdk\Lib\$ver\um\arm64;$sdk\Lib\$ver\ucrt\arm64"
    function Invoke-SkyUseBridgeBuild([string]$Program,[string[]]$Params){
        & $Program @Params | ForEach-Object {Write-Verbose $_}
        if($LASTEXITCODE){throw "Compiler failed with status $LASTEXITCODE. Use -Verbose to display its output."}
    }
    Invoke-SkyUseBridgeBuild $fx @('/nologo','/T','cs_5_1','/E','main','/Fh','edge_mask_shader.h','/Vn','edge_mask_shader',"$src\edge_mask.hlsl")
    Invoke-SkyUseBridgeBuild $fx @('/nologo','/T','cs_5_0','/E','main','/Fh','downscale.h','/Vn','scaled_shader',"$src\downscale.hlsl")
    Invoke-SkyUseBridgeBuild $fx @('/nologo','/T','cs_5_0','/E','main','/D','SKYUSE_LAYOUT=1','/Fh','layout_scale.h','/Vn','layout_shader',"$src\downscale.hlsl")
    $flags=@('/nologo','/std:c++20','/utf-8','/permissive-','/bigobj','/O2','/EHsc','/MT','/W4','/guard:cf')
    $link=@('/DYNAMICBASE','/NXCOMPAT')
    Invoke-SkyUseBridgeBuild $cl ($flags+@("$PSScriptRoot\benchmark_dla_bridge.cpp",'/link','/OUT:benchmark_dla_bridge.exe')+$link)
    if($Load){
        Invoke-SkyUseBridgeBuild $cl ($flags+@('/LD',"$PSScriptRoot\layout_load.cpp",'/link','/OUT:layout_load.dll')+$link)
    }
    if($BuildOnly){
        Write-Output 'ARM64 bridge build verified. No hardware run requested.'
        return
    }
    $opts=@('--binary',"$($work.FullName)\benchmark_dla_bridge.exe",'--cudla',$item.FullName)
    if($Dual){$opts+='--dual'}
    if($Load){$opts+=@('--load',"$($work.FullName)\layout_load.dll")}
    & $Python -I -B -X utf8 "$PSScriptRoot\benchmark_dla_bridge.py" @opts
    if($LASTEXITCODE){throw "Bridge trial failed with status $LASTEXITCODE."}
}finally{
    Pop-Location
    $env:INCLUDE,$env:LIB=$before
    $dir=Get-Item -LiteralPath $work.FullName
    if($dir.LinkType -or $dir.Parent.FullName -ne $parent -or $dir.Name -notlike 'skyuse-dla-*'){
        throw 'Unexpected cleanup target.'
    }
    foreach($part in Get-ChildItem -LiteralPath $dir.FullName -Force){
        if($part.LinkType -or $part.PSIsContainer -or $part.DirectoryName -ne $dir.FullName -or
           $part.Name -notmatch '^(?:(?:benchmark_dla_bridge|layout_load)\.(?:exe|dll|lib|exp|obj)|(?:downscale|edge_mask_shader|layout_scale)\.h)$'){
            throw 'Unexpected output retained.'
        }
        Remove-Item -LiteralPath $part.FullName
    }
    [IO.Directory]::Delete($dir.FullName,$false)
}
