# 用 NSIS 编译 Suzu 安装程序（suzu.nsi）。版本号取 version.txt。
param(
  [Parameter(Mandatory = $true)][string]$StageDir,
  [Parameter(Mandatory = $true)][string]$OutDir,
  [string]$Makensis = "",
  [switch]$Dev  # 本机试装用：不压缩，几秒打完，文件名带 -dev。发布不要加
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$version = (Get-Content (Join-Path $here "version.txt") -Raw).Trim()
if ($version -notmatch '^(?:(?:0|[1-9][0-9]*)\.){3}[1-9][0-9]*$') { throw "version.txt 应为 X.Y.Z.N：$version" }
foreach ($part in $version.Split('.')) {
  if ([int]$part -gt 65535) { throw "安装包版本号每段不能超过 65535：$version" }
}

if (-not $Makensis) {
  $cmd = Get-Command makensis.exe -ErrorAction SilentlyContinue
  $candidates = @(
    $(if ($cmd) { $cmd.Source }),
    "${env:ProgramFiles(x86)}\NSIS\makensis.exe",
    "$env:ProgramFiles\NSIS\makensis.exe"
  ) | Where-Object { $_ -and (Test-Path $_) }
  if (-not $candidates) { throw "找不到 makensis.exe，请安装 NSIS 3 或用 -Makensis 指定" }
  $Makensis = @($candidates)[0]
}

$stage = (Resolve-Path $StageDir).ProviderPath
foreach ($f in @("SuzuServer.exe", "SuzuSetup.exe", "SuzuMcp.exe", "SuzuControl.dll", "x64\SuzuTIP.dll", "x64\current.txt", "x86\SuzuTIP.dll", "x86\current.txt", "settings\SuzuSettings.exe", "share")) {
  if (-not (Test-Path (Join-Path $stage $f))) { throw "stage 缺少 $f" }
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$out = Join-Path (Resolve-Path $OutDir).ProviderPath "suzu-windows-v$version-x64$(if ($Dev) { '-dev' }).exe"
$extra = @(if ($Dev) { "/DDEV" })
& $Makensis /V2 @extra /INPUTCHARSET UTF8 "/DVERSION=$version" "/DSTAGE=$stage" "/DOUTFILE=$out" (Join-Path $here "suzu.nsi")
if ($LASTEXITCODE -ne 0) { throw "makensis 失败（$LASTEXITCODE）" }
$hash = (Get-FileHash $out -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$out.sha256", "$hash  $(Split-Path $out -Leaf)`n")
Write-Host ("Installer: {0} ({1:N1} MB) sha256={2}" -f $out, ((Get-Item $out).Length / 1MB), $hash)
