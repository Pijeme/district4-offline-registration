param([Parameter(Mandatory=$true)][string]$RequestFile,[switch]$TestMode)
$ErrorActionPreference='Stop'
$requestPath=[IO.Path]::GetFullPath($RequestFile)
if ($requestPath -ne (Join-Path $PSScriptRoot 'request.json')) { throw 'The update request must be beside its helper.' }
$request=Get-Content -LiteralPath $requestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$installDirectory=[IO.Path]::GetFullPath([string]$request.install_dir).TrimEnd('\')
$jobDirectory=[IO.Path]::GetFullPath($PSScriptRoot)
$updateRoot=Split-Path $jobDirectory -Parent
$currentVersion=[string]$request.current_version
$newVersion=[string]$request.version
foreach ($value in @($currentVersion,$newVersion)) {
    if ($value -notmatch '^\d{1,6}\.\d{1,6}\.\d{1,6}$') { throw 'Invalid update version.' }
}
if ([version]$newVersion -le [version]$currentVersion) { throw 'The update is not newer than the installed version.' }
if ((Split-Path $jobDirectory -Leaf) -notmatch '^handoff-[a-f0-9]{32}$') { throw 'Invalid update working directory.' }
$dataRoot=if ($env:IOWO_DATA_DIR) { [IO.Path]::GetFullPath($env:IOWO_DATA_DIR) } else { Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'IOWO District4 Offline' }
if (-not $TestMode -and $updateRoot -ne (Join-Path $dataRoot 'updates')) { throw 'The helper must be in the laptop update folder.' }
if ($TestMode -and -not $jobDirectory.StartsWith([IO.Path]::GetFullPath($env:TEMP).TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Test handoffs must use a temporary folder.' }
$product=if ($TestMode) {'IOWO Offline Update Test'} else {'IOWO Offline Registration'}
$productKey="HKCU:\Software\$product"
$uninstallKey="HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$product"
if ((Get-ItemProperty -LiteralPath $productKey).InstallDir -ne $installDirectory) { throw 'The installed application folder does not match the update request.' }
$currentExecutable=Join-Path $installDirectory "IOWO Offline Registration $currentVersion.exe"
if ([IO.Path]::GetFullPath([string]$request.current_exe) -ne $currentExecutable -or -not (Test-Path -LiteralPath $currentExecutable)) { throw 'The previous installed executable is unavailable.' }
$installer=[IO.Path]::GetFullPath([string]$request.installer)
$expectedInstaller=Join-Path (Join-Path $updateRoot "v$newVersion") 'IOWO-Offline-Registration-Update.exe'
if ($installer -ne $expectedInstaller -or $request.sha256 -notmatch '^[a-f0-9]{64}$') { throw 'Invalid verified installer path or checksum.' }
$newExecutable=Join-Path $installDirectory "IOWO Offline Registration $newVersion.exe"
$resultPath=Join-Path $updateRoot 'last-result.json'
$logPath=Join-Path $jobDirectory 'update.log'
$backupDirectory=Join-Path $jobDirectory 'program-backup'
$backupMade=$false
$installationStarted=$false

function Write-UpdateLog([string]$Message) {
    ([DateTime]::UtcNow.ToString('s')+' '+$Message) | Add-Content -LiteralPath $logPath -Encoding UTF8
}
function Assert-Installer {
    $file=Get-Item -LiteralPath $installer
    if ($file.Length -ne [long]$request.size -or (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant() -ne $request.sha256) { throw 'The installer changed after download verification.' }
}
function Registry-Snapshot([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    $key=Get-Item -LiteralPath $Path
    return @($key.GetValueNames() | ForEach-Object { [pscustomobject]@{name=$_;value=$key.GetValue($_);kind=$key.GetValueKind($_).ToString()} })
}
function Restore-Registry([string]$Path,$Values) {
    if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Force }
    if (@($Values).Count) {
        New-Item -Path $Path -Force | Out-Null
        foreach ($entry in $Values) { New-ItemProperty -LiteralPath $Path -Name $entry.name -Value $entry.value -PropertyType $entry.kind -Force | Out-Null }
    }
}
try {
    Write-UpdateLog "Preparing version $newVersion. Data backup: $($request.data_backup)"
    Assert-Installer
    # Wait for the original process to release SQLite and the application lock.
    $oldProcess=Get-Process -Id ([int]$request.pid) -ErrorAction SilentlyContinue
    if ($oldProcess -and -not $oldProcess.WaitForExit(90000)) { throw 'The app did not close in time. No installation was started.' }
    Assert-Installer
    New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
    $files=@("IOWO Offline Registration $currentVersion.exe",'README.md','Getting-started.txt','Uninstall.exe',"IOWO Offline Registration $newVersion.exe")
    $present=@{}
    foreach ($name in $files) {
        $source=Join-Path $installDirectory $name
        $present[$name]=Test-Path -LiteralPath $source
        if ($present[$name]) { Copy-Item -LiteralPath $source -Destination (Join-Path $backupDirectory $name) -Force }
    }
    $shortcutFolders=@([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))
    $shortcutPresent=@()
    for ($index=0;$index -lt $shortcutFolders.Count;$index++) {
        $shortcut=Join-Path $shortcutFolders[$index] "$product.lnk"
        $shortcutPresent+=Test-Path -LiteralPath $shortcut
        if ($shortcutPresent[$index]) { Copy-Item -LiteralPath $shortcut -Destination (Join-Path $backupDirectory "shortcut-$index.lnk") -Force }
    }
    $oldProduct=@(Registry-Snapshot $productKey)
    $oldUninstall=@(Registry-Snapshot $uninstallKey)
    $backupMade=$true
    Write-UpdateLog 'Starting the verified per-user update installer.'
    $installationStarted=$true
    $installProcess=Start-Process -FilePath $installer -ArgumentList "/S /D=$installDirectory" -WindowStyle Hidden -Wait -PassThru
    if ($installProcess.ExitCode -ne 0) { throw "Update installer returned $($installProcess.ExitCode)." }
    if (-not (Test-Path -LiteralPath $newExecutable)) { throw 'The installer did not provide the expected application version.' }
    $probe=Join-Path $jobDirectory 'installed-version.json'
    $probeProcess=Start-Process -FilePath $newExecutable -ArgumentList @('--version-report',('"'+$probe+'"')) -WindowStyle Hidden -Wait -PassThru
    if ($probeProcess.ExitCode -ne 0 -or (Get-Content -LiteralPath $probe -Raw | ConvertFrom-Json).version -ne $newVersion) { throw 'The installed application version does not match the verified release.' }
    @{ok=$true;version=$newVersion;message="Updated to $newVersion.";log=$logPath} | ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
    Write-UpdateLog 'Update verified. Restarting the application.'
    # This is the interactive application the user explicitly requested to restart.
    Start-Process -FilePath $newExecutable -WorkingDirectory $installDirectory | Out-Null
} catch {
    $failure=$_.Exception.Message
    Write-UpdateLog $failure
    if ($backupMade -and $installationStarted) {
        foreach ($name in $files) {
            $destination=Join-Path $installDirectory $name
            if ($present[$name]) { Copy-Item -LiteralPath (Join-Path $backupDirectory $name) -Destination $destination -Force }
            elseif (Test-Path -LiteralPath $destination) { Remove-Item -LiteralPath $destination -Force }
        }
        for ($index=0;$index -lt $shortcutFolders.Count;$index++) {
            $shortcut=Join-Path $shortcutFolders[$index] "$product.lnk"
            if ($shortcutPresent[$index]) { Copy-Item -LiteralPath (Join-Path $backupDirectory "shortcut-$index.lnk") -Destination $shortcut -Force }
            elseif (Test-Path -LiteralPath $shortcut) { Remove-Item -LiteralPath $shortcut -Force }
        }
        Restore-Registry $productKey $oldProduct
        Restore-Registry $uninstallKey $oldUninstall
        Write-UpdateLog 'Previous program files and shortcuts restored. Registration data was not reverted.'
    }
    @{ok=$false;version=$currentVersion;message=$failure;log=$logPath;data_backup=$request.data_backup} | ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
    if (Test-Path -LiteralPath $currentExecutable) { Start-Process -FilePath $currentExecutable -WorkingDirectory $installDirectory | Out-Null }
    exit 1
}
