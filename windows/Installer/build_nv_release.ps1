#requires -Version 7.4
# Run on a clean windows-2022 runner with checkout and setup-dotnet 10.0.x.
# Publishing credentials and the other platform's assets are not required.
param([switch]$SettingsOnly)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$version = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'version.txt') -Raw).Trim()
if ($version -cnotmatch '^(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){3}$' -or
    ($version.Split('.') | Where-Object { [int]$_ -gt 65535 }) -or $env:VERSION -cne $version) {
    throw "VERSION must match the four-part Windows NV-Hardened version ($version)."
}
if ($env:GITHUB_REF_TYPE -eq 'tag' -and $env:GITHUB_REF_NAME -cne "NV-Hardened-v$version") {
    throw 'Refusing to build another release channel or version.'
}
if (!$IsWindows -or ![Environment]::Is64BitProcess) { throw 'Run using 64-bit pwsh on Windows.' }

function Require-File([string]$Path) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf) -or (Get-Item -LiteralPath $Path).Length -eq 0) {
        throw "Missing or empty file: $Path"
    }
}

function Get-VerifiedFile([string]$Url, [string]$Destination, [string]$Sha256) {
    if ($Sha256 -notmatch '^[0-9a-f]{64}$') { throw "Missing SHA-256 for $Url" }
    & curl.exe --proto '=https' --proto-redir '=https' --fail --location --silent --show-error `
        --retry 3 --connect-timeout 30 --max-time 900 --output $Destination $Url
    if ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -ne $Sha256) {
        throw "SHA-256 mismatch for $Url"
    }
}

# Don't let x86 and x64 toolchains inherit each other's INCLUDE, LIB or PATH.
function Invoke-NativeBuild([string]$Vars, [scriptblock]$Build) {
    $before = [Environment]::GetEnvironmentVariables('Process')
    $varsFile = Join-Path $vs "VC\Auxiliary\Build\$Vars"
    Require-File $varsFile
    $lines = & $env:ComSpec /d /c "call `"$varsFile`" >nul && set"
    $changed = [Collections.Generic.List[string]]::new()
    try {
        foreach ($line in $lines) {
            $i = $line.IndexOf('=')
            if ($i -lt 1) { continue }
            $name = $line.Substring(0, $i)
            $value = $line.Substring($i + 1)
            if ($value -cne $before[$name]) {
                $changed.Add($name)
                [Environment]::SetEnvironmentVariable($name, $value, 'Process')
            }
        }
        & $Build
    } finally {
        foreach ($name in $changed) {
            [Environment]::SetEnvironmentVariable($name, $before[$name], 'Process')
        }
    }
}

function Build-Desktop([string]$BuildDir, [string]$Machine) {
    & cmake -G Ninja -S windows -B $BuildDir -DCMAKE_BUILD_TYPE=Release -DSUZU_WIN_ENABLE_TEST_FLAGS=OFF
    & cmake --build $BuildDir --parallel 4
    & ctest --test-dir $BuildDir --no-tests=error --output-on-failure --timeout 180
    foreach ($file in @('SuzuTIP.dll', 'SuzuTipCore.dll')) {
        $path = Join-Path $BuildDir "SuzuTIP\$file"
        Require-File $path
        $pe = (& dumpbin /headers /exports /dependents $path) -join "`n"
        if ($pe -notmatch $Machine) { throw "Unexpected architecture for $path" }
        if ($pe -match 'rime_llm|suzu_input_core|rime\.dll|Microsoft\.UI|VCRUNTIME140|MSVCP140') {
            throw "Unexpected engine, WinUI or dynamic CRT dependency in $path"
        }
        if ($file -eq 'SuzuTIP.dll') {
            foreach ($symbol in @('DllCanUnloadNow', 'DllGetClassObject', 'DllRegisterServer', 'DllUnregisterServer')) {
                if ($pe -notmatch $symbol) { throw "$path is missing COM export $symbol" }
            }
        }
    }
}

function Test-Settings([string]$ControlPath) {
    $results = Join-Path $root "$work/test-results"
    $report = Join-Path $results 'settings.trx'
    Push-Location windows
    try {
        & dotnet test SuzuSettings.Tests/SuzuSettings.Tests.csproj -c Release "-p:SuzuControlDll=$ControlPath" `
            --logger 'trx;LogFileName=settings.trx' --results-directory $results
    } finally {
        Pop-Location
        if (Test-Path -LiteralPath $report) {
            [xml]$trx = Get-Content -LiteralPath $report -Raw -Encoding UTF8
            $counts = $trx.TestRun.ResultSummary.Counters
            Write-Host "::notice title=Windows settings tests::$($counts.passed) passed, $($counts.failed) failed, $($counts.total) total"
            if ([int]$counts.executed -eq 0) { throw 'No Windows settings tests ran.' }
            foreach ($test in $trx.TestRun.Results.UnitTestResult) {
                if ($test.outcome -ne 'Failed') { continue }
                $message = "$($test.testName) $($test.Output.ErrorInfo.Message) $($test.Output.ErrorInfo.StackTrace)"
                $message = $message.Substring(0, [Math]::Min(1400, $message.Length))
                $message = $message.Replace('%', '%25').Replace("`r", '%0D').Replace("`n", '%0A')
                Write-Host "::error title=Windows settings test::$message"
            }
        }
    }
    Require-File $report
}

Push-Location $root
try {
    # Never reuse a release stage, an older .exe or objects from a test build.
    $work = 'tmp/nv-win-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    New-Item -ItemType Directory -Path $work -Force | Out-Null
    $core = "$work/core"
    $x64 = "$work/x64"
    $x86 = "$work/x86"
    $settings = "$work/settings"
    $stage = "$work/stage"
    $out = 'tmp/release-windows'
    $pf86 = [Environment]::GetFolderPath('ProgramFilesX86')
    $vswhere = "$pf86\Microsoft Visual Studio\Installer\vswhere.exe"
    Require-File $vswhere
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$vs) { throw 'MSVC x64 and x86 build tools are required.' }
    # Resolve windows/global.json even when the runner has a newer SDK as well.
    Push-Location windows
    try {
        if ((& dotnet --version) -notmatch '^10\.') { throw 'Install .NET SDK 10.0.x with actions/setup-dotnet.' }
    } finally { Pop-Location }
    if ($SettingsOnly) {
        Invoke-NativeBuild 'vcvars64.bat' {
            & cmake -G Ninja -S windows -B $x64 -DCMAKE_BUILD_TYPE=Release -DSUZU_WIN_ENABLE_TEST_FLAGS=OFF
            & cmake --build $x64 --target SuzuControl --parallel 4
        }
        Test-Settings (Resolve-Path "$x64/SuzuControl/SuzuControl.dll").Path
        return
    }
    $gitBash = "$env:ProgramFiles\Git\bin\bash.exe"
    Require-File $gitBash
    if (!(Get-Command makensis.exe -ErrorAction SilentlyContinue) -and !(Test-Path "$pf86\NSIS\makensis.exe")) {
        & choco install nsis -y --no-progress
    }

    Write-Host 'NV build step: Preparing pinned Vulkan headers and shader compiler'
    $vk = '1.4.363.0'
    $vkInstaller = Join-Path (Resolve-Path $work).Path 'VulkanSDK-Installer.exe'
    Get-VerifiedFile "https://sdk.lunarg.com/sdk/download/$vk/windows/vulkansdk-windows-X64-$vk.exe" `
        $vkInstaller '94a82d378f7a5e3e54c9db7d2fb7016af136e14ac0a18dbf0f2f67a36352d141'
    $setup = Start-Process -FilePath $vkInstaller -ArgumentList '--accept-licenses --default-answer --confirm-command install' -PassThru -Wait
    if ($setup.ExitCode -ne 0) { throw "Vulkan SDK installer returned $($setup.ExitCode)" }
    $env:VULKAN_SDK = "C:\VulkanSDK\$vk"
    Require-File "$env:VULKAN_SDK\Bin\glslc.exe"
    Require-File "$env:VULKAN_SDK\Include\vulkan\vulkan.h"

    Invoke-NativeBuild 'vcvars64.bat' {
        Write-Host 'NV build step: Building TinyASR from the pinned commit and local Suzu patch'
        # Normalize temporary copies in case the Windows checkout uses CRLF.
        foreach ($filename in @('build.sh', 'suzu.patch')) {
            $src = [IO.File]::ReadAllText((Resolve-Path "core/voice/tinyasr/$filename").Path)
            [IO.File]::WriteAllText((Join-Path $root "$work/$filename"), $src.Replace("`r`n", "`n"))
        }
        & $gitBash -c 'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=false; bash "$1/build.sh" "$1" x86_64-pc-windows-msvc' -- $work
        $lib = "$work/tinyasr/target/x86_64-pc-windows-msvc/release/tinyasr.lib"
        Require-File $lib
        $tiny = (Resolve-Path $lib).Path.Replace('\', '/')

        Write-Host 'NV build step: Building and testing input core, GPU backend and speech service'
        $previousPath = $env:PATH
        try {
            $env:PATH = "$env:ProgramFiles\LLVM\bin;$vs\VC\Tools\Llvm\x64\bin;$env:PATH"
            & clang-cl --version
            & cmake -G Ninja -S input-core -B $core -DCMAKE_BUILD_TYPE=Release `
                -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl `
                -DSUZU_INPUT_CORE_TESTS=ON -DSUZU_VULKAN=ON "-DSUZU_TINYASR_LIB=$tiny"
            & cmake --build $core --parallel 4
            & cmake --build $core --target suzu_voice_service --parallel 4
            & ctest --test-dir $core --no-tests=error --output-on-failure --timeout 180
            $exports = (& dumpbin /exports "$core/rime_llm.dll") -join "`n"
            if ($exports -notmatch 'suzu_core_handshake') { throw 'Input core ABI export missing.' }
            $imports = (& dumpbin /dependents "$core/rime_llm.dll") -join "`n"
            if ($imports -match 'vulkan-1\.dll') { throw 'The input core must load even without a Vulkan driver.' }
        } finally { $env:PATH = $previousPath }

        Build-Desktop $x64 '8664 machine \(x64\)'
    }
    Invoke-NativeBuild 'vcvarsamd64_x86.bat' { Build-Desktop $x86 '14C machine \(x86\)' }

    Write-Host 'NV build step: Testing Windows settings against the x64 control bridge'
    Test-Settings (Resolve-Path "$x64/SuzuControl/SuzuControl.dll").Path
    Push-Location windows
    try {
        Write-Host 'NV build step: Publishing the self-contained Windows settings app'
        & dotnet publish SuzuSettings/SuzuSettings.csproj -c Release -r win-x64 --self-contained true `
            -p:Platform=x64 -p:SuzuEnableTestCli=false -o (Join-Path $root $settings)
    } finally { Pop-Location }
    if ((Get-Item "$settings/SuzuSettings.dll").VersionInfo.FileVersion -cne $version) {
        throw "The WinUI version does not match $version."
    }

    Write-Host 'NV build step: Exporting pinned Rime configuration and verified resources'
    $ref = (Get-Content android/trime/rime-suzu.ref -Raw).Trim()
    if ($ref -cnotmatch '^[a-f0-9]{40}$') { throw 'Invalid rime-suzu.ref.' }
    $rime = "$work/rime-suzu"
    & git init --quiet $rime
    & git -C $rime fetch --no-tags --depth=1 https://github.com/1zumiii/rime-suzu.git $ref
    if ((& git -C $rime rev-parse FETCH_HEAD) -cne $ref) { throw 'Unexpected rime-suzu commit.' }
    $pack = (Get-Content dicts.json -Raw -Encoding UTF8 | ConvertFrom-Json).packs | Where-Object id -eq frost
    if ($pack.url -cnotmatch '^https://github\.com/1zumiii/rime-suzu/releases/download/dict-packs/frost-[a-f0-9]+\.zip$') {
        throw 'Unexpected Frost archive URL.'
    }
    Get-VerifiedFile $pack.url "$work/frost.zip" $pack.sha256
    Write-Host 'NV build step: Staging Windows runtime and resources'
    & "$PSScriptRoot/stage_artifacts.ps1" -X64BuildDir $x64 -X86BuildDir $x86 -SettingsOutDir $settings `
        -CoreDir $core -RimeSuzuRepo $rime -RimeSuzuRef $ref -DictPackArchive "$work/frost.zip" -StageDir $stage
    foreach ($file in @('rime_llm.dll', 'suzu-voice.exe', 'SuzuServer.exe', 'SuzuMcp.exe', 'vcruntime140.dll',
                        'settings/SuzuControl.dll', 'share/models.json', 'share/pleroma.json', 'share/dicts.json',
                        'share/rime_ice.schema.yaml', 'share/rime_ice.dict.yaml', 'share/dict_pack.lock',
                        'share/fonts/LXGWNeoXiHei.ttf', 'x86/current.txt', 'x64/current.txt')) {
        Require-File (Join-Path $stage $file)
    }
    if (!(Test-Path "$stage/share/cn_dicts" -PathType Container)) { throw 'Chinese dictionaries are missing.' }
    Write-Host 'NV build step: Checking the release server entry point'
    $server = Start-Process -FilePath "$stage/SuzuServer.exe" -ArgumentList '--stall-ping' -NoNewWindow -PassThru
    if (!$server.WaitForExit(10000)) { $server.Kill(); throw 'Release server accepted a test-only argument.' }
    if ($server.ExitCode -ne 2) { throw "Unexpected release server exit code $($server.ExitCode)" }

    Write-Host 'NV build step: Packaging the verified Windows stage'
    & "$PSScriptRoot/build_installer.ps1" -StageDir $stage -OutDir $out
    $name = "suzu-windows-v$version-x64.exe"
    $exe = Join-Path $out $name
    Require-File $exe
    Require-File "$exe.sha256"
    $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    if ((Get-Content "$exe.sha256" -Raw).Trim() -cne "$hash  $name") { throw 'Installer checksum mismatch.' }
    Write-Host "Verified $exe ($hash)"
} finally {
    Pop-Location
}
