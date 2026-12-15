# Install AssetMgr with its setup .exe, check the result, then uninstall it.
# Used by the GitHub Actions workflow. You can also run it on a Windows PC:
#   pwsh packaging/windows/test_installer.ps1 -Installer dist\AssetMgr-<version>-windows-x64-setup.exe
# It installs for the current user only, into a temporary folder.
param(
    [Parameter(Mandatory = $true)][string]$Installer,
    [string]$Database = "examples/sample.amdb"
)
$ErrorActionPreference = "Stop"
$AppId = "{6B0F3A52-7C1E-4E8A-9A43-0D5E2B7A9C11}_is1"   # AppId in AssetMgr.iss + "_is1"
$Dir = Join-Path $env:TEMP ("AssetMgr-install-test-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$Exe = Join-Path $Dir "AssetMgr.exe"
$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "AssetMgr.lnk"
$Desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "AssetMgr.lnk"
$Failures = 0

function Check([bool]$ok, [string]$what) {
    if ($ok) { Write-Host "  ok    $what" } else { Write-Host "  FAIL  $what"; $script:Failures++ }
}
function RegValue([string]$key, [string]$name = "(default)") {
    $item = Get-ItemProperty -Path $key -ErrorAction SilentlyContinue
    if ($null -eq $item) { return $null }
    return $item.$name
}
function WaitUntil([scriptblock]$cond, [int]$seconds = 60) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) { if (& $cond) { return $true }; Start-Sleep -Milliseconds 500 }
    return $false
}

Write-Host "== Install $Installer into $Dir"
$log = Join-Path $env:TEMP "assetmgr-setup.log"
$p = Start-Process -FilePath $Installer -Wait -PassThru -ArgumentList @(
    "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
    "/DIR=`"$Dir`"", "/TASKS=`"desktopicon,association`"", "/LOG=`"$log`"")
Check ($p.ExitCode -eq 0) "setup exit code is 0 (got $($p.ExitCode))"
Check (Test-Path $Exe) "AssetMgr.exe is installed"
Check (Test-Path $StartMenu) "Start menu shortcut"
Check (Test-Path $Desktop) "desktop shortcut"
Check ((RegValue "HKCU:\Software\Classes\.amdb") -eq "AssetMgr.Database") ".amdb is registered"
$cmd = RegValue "HKCU:\Software\Classes\AssetMgr.Database\shell\open\command"
Check ($null -ne $cmd -and $cmd.Contains($Exe) -and $cmd.Contains('"%1"')) "open command: $cmd"
$uninst = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppId"
Check ($null -ne (RegValue $uninst "UninstallString")) "uninstaller is registered (Settings -> Apps)"

Write-Host "== Start the installed app with $Database"
$out = Join-Path $env:TEMP "assetmgr-smoke.txt"
Remove-Item $out -ErrorAction SilentlyContinue
$env:ASSETMGR_SMOKE_TEST = "1"
$env:ASSETMGR_SMOKE_TEST_OUT = $out
$env:QT_QPA_PLATFORM = "offscreen"
$p = Start-Process -FilePath $Exe -ArgumentList "`"$(Resolve-Path $Database)`"" -Wait -PassThru
$msg = if (Test-Path $out) { (Get-Content $out -Raw).Trim() } else { "(no output)" }
Check ($p.ExitCode -eq 0 -and $msg -match "smoke test OK: [1-9]\d* items") "app opens the database: $msg"

Write-Host "== Uninstall"
$uninstaller = Join-Path $Dir "unins000.exe"
Start-Process -FilePath $uninstaller -Wait -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
# The uninstaller starts a copy of itself and returns at once: wait for it.
Check (WaitUntil { -not (Test-Path $Exe) }) "AssetMgr.exe is removed"
Check (WaitUntil { -not (Test-Path $StartMenu) -and -not (Test-Path $Desktop) }) "shortcuts are removed"
Check (WaitUntil { $null -eq (RegValue "HKCU:\Software\Classes\AssetMgr.Database\shell\open\command") }) "file type is removed"
Check (WaitUntil { $null -eq (RegValue $uninst "UninstallString") }) "uninstaller entry is removed"

if ($Failures -gt 0) {
    Write-Host "== $Failures check(s) failed. Setup log:"
    if (Test-Path $log) { Get-Content $log -Tail 40 }
    exit 1
}
Write-Host "== All installer checks passed"
