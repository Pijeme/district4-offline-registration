$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$testRegistry='HKCU:\Software\IOWO Offline Installer Test'
$uninstallRegistry='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\IOWO Offline Installer Test'
if ((Test-Path -LiteralPath $testRegistry) -or (Test-Path -LiteralPath $uninstallRegistry)) {
    throw 'An earlier isolated installer test is present. Remove that test installation before continuing.'
}
# The compiler flag changes only the test product's name, shortcut names and registry keys.
# The payload, prerequisite detection, copy/upgrade and uninstall code are the real installer.
& (Join-Path $projectRoot 'Build-Installer.ps1') -TestInstaller
if (-not $?) { throw 'Isolated installer build failed.' }
$testRoot=Join-Path $projectRoot ('build\installer-validation-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testRoot -Force | Out-Null
$installDirectory=Join-Path $testRoot 'Application'
$temporaryData=Join-Path $testRoot 'IOWO District4 Offline'
New-Item -ItemType Directory -Path $temporaryData -Force | Out-Null
$dataMarker=Join-Path $temporaryData 'registration.db'
'Synthetic recovery marker; this is not a live database.' | Set-Content -LiteralPath $dataMarker -Encoding UTF8
$markerHash=(Get-FileHash -LiteralPath $dataMarker -Algorithm SHA256).Hash
$compiledTestInstaller=Join-Path $projectRoot 'build\installer-test-setup.exe'
# Run copies: NSIS/Windows can briefly hold the setup image after the parent
# exits. Keep the compiler's output path free for the update-only build below.
$testInstaller=Join-Path $testRoot 'full-setup.exe'
Copy-Item -LiteralPath $compiledTestInstaller -Destination $testInstaller
$appVersion=(Get-Content -LiteralPath (Join-Path $projectRoot 'build\installer-build.json') -Raw | ConvertFrom-Json).version
$appName="IOWO Offline Registration $appVersion.exe"
$installedApp=Join-Path $installDirectory $appName
$uninstaller=Join-Path $installDirectory 'Uninstall.exe'
$shortcutPaths=@(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'IOWO Installer Test.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'IOWO Installer Test.lnk')
)
$report=[ordered]@{ok=$false;version=$appVersion;temporary_directory=$testRoot;live_data_untouched=$true}
try {
    $installerProcess=Start-Process -FilePath $testInstaller -ArgumentList "/S /D=$installDirectory" -WindowStyle Hidden -Wait -PassThru
    if ($installerProcess.ExitCode -ne 0) { throw "Fresh install failed: $($installerProcess.ExitCode)" }
    $expectedHash=(Get-FileHash -LiteralPath (Join-Path $projectRoot "dist\$appName") -Algorithm SHA256).Hash
    if ((Get-FileHash -LiteralPath $installedApp -Algorithm SHA256).Hash -ne $expectedHash) { throw 'Installed app differs from the tested build.' }
    $report['fresh_install']=$true
    $shortcutShell=New-Object -ComObject WScript.Shell
    foreach ($shortcutPath in $shortcutPaths) {
        if ($shortcutShell.CreateShortcut($shortcutPath).TargetPath -ne $installedApp) { throw 'An isolated test shortcut is incorrect.' }
    }
    if ((Get-ItemProperty -LiteralPath $uninstallRegistry).DisplayVersion -ne $appVersion) { throw 'Windows Apps registration is missing.' }
    $report['shortcuts_and_uninstall_registration']=$true

    $keepFile=Join-Path $installDirectory 'unrelated-user-file.txt'
    'Keep this unrelated file during updates and removal.' | Set-Content -LiteralPath $keepFile -Encoding UTF8
    $installerProcess=Start-Process -FilePath $testInstaller -ArgumentList "/S /D=$installDirectory" -WindowStyle Hidden -Wait -PassThru
    if ($installerProcess.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $keepFile)) { throw 'Upgrade failed or removed an unrelated file.' }
    if ((Get-FileHash -LiteralPath $dataMarker -Algorithm SHA256).Hash -ne $markerHash) { throw 'Upgrade changed the synthetic data marker.' }
    $report['upgrade_preserves_data']=$true

    # Exercise the actual update-only NSIS branch against this isolated product.
    $compiler=Join-Path $projectRoot 'build\installer-tools\nsis-3.13\makensis.exe'
    & $compiler '/V2' "/DPROJECT_ROOT=$projectRoot" "/DAPP_VERSION=$appVersion" '/DTEST_INSTALLER' '/DUPDATE_ONLY' (Join-Path $projectRoot 'installer\IOWO-Offline.nsi')
    if ($LASTEXITCODE -ne 0) { throw 'Isolated update installer build failed.' }
    $updateInstaller=Join-Path $testRoot 'update-setup.exe'
    Copy-Item -LiteralPath $compiledTestInstaller -Destination $updateInstaller
    $updateProcess=Start-Process -FilePath $updateInstaller -ArgumentList "/S /D=$installDirectory" -WindowStyle Hidden -Wait -PassThru
    if ($updateProcess.ExitCode -ne 0 -or (Get-FileHash -LiteralPath $installedApp -Algorithm SHA256).Hash -ne $expectedHash) { throw 'The update-only package failed.' }
    if ((Get-FileHash -LiteralPath $dataMarker -Algorithm SHA256).Hash -ne $markerHash) { throw 'Update-only installation changed synthetic data.' }
    $report['update_package_preserves_data']=$true

    $appReport=Join-Path $testRoot 'installed-app-self-test.json'
    $appProcess=Start-Process -FilePath $installedApp -ArgumentList @('--self-test','--report',('"'+$appReport+'"')) -WindowStyle Hidden -Wait -PassThru
    if ($appProcess.ExitCode -ne 0 -or -not (Get-Content -LiteralPath $appReport -Raw | ConvertFrom-Json).ok) { throw 'The installed executable failed its temporary-data self-check.' }
    $report['installed_app_self_test']=$true

    $uninstallProcess=Start-Process -FilePath $uninstaller -ArgumentList '/S' -WindowStyle Hidden -Wait -PassThru
    if ($uninstallProcess.ExitCode -ne 0) { throw 'Isolated uninstall failed.' }
    if (Test-Path -LiteralPath $installedApp) { throw 'Uninstaller did not remove the executable.' }
    foreach ($shortcutPath in $shortcutPaths) {
        if (Test-Path -LiteralPath $shortcutPath) { throw 'Uninstaller left an isolated shortcut.' }
    }
    if ((Test-Path -LiteralPath $testRegistry) -or (Test-Path -LiteralPath $uninstallRegistry)) { throw 'Uninstaller left product registry keys.' }
    if (-not (Test-Path -LiteralPath $keepFile)) { throw 'Uninstaller removed an unrelated file.' }
    if ((Get-FileHash -LiteralPath $dataMarker -Algorithm SHA256).Hash -ne $markerHash) { throw 'Uninstaller changed the synthetic data marker.' }
    $report['uninstall_preserves_data_and_unrelated_files']=$true
    $report['ok']=$true
} catch {
    $report['error']=$_.Exception.Message
    throw
} finally {
    $report | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $projectRoot 'build\installer-validation.json') -Encoding UTF8
    if (Test-Path -LiteralPath $uninstaller) {
        Start-Process -FilePath $uninstaller -ArgumentList '/S' -WindowStyle Hidden -Wait | Out-Null
    }
}
Write-Host 'Isolated install, upgrade, installed-app self-check and uninstall passed.'
